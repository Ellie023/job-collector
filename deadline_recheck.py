"""Deadline audit: conservative official evidence, source isolation, sparse verified writes."""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import uuid
import secrets
import urllib.error
import urllib.parse as u
import urllib.request as req
import time
from collections import Counter
from pathlib import Path
from collector import (Parser, DB, COVER, HISTORY, HEAD, KST, HTML, ROOT, Sheet, TECH, format_deadline,
                       FRONT, norm, structured, db_error)
import eligibility
import job_identity
from deadline_sources import LISTINGS, ListingError

EPOCH = dt.datetime(1899, 12, 30)
TASK = "IT 채용 마감 재점검"
PLATFORMS = [
    ("사람인", "https://www.saramin.co.kr/zf_user/search/recruit?searchword=%EA%B0%9C%EB%B0%9C+%EC%8B%A0%EC%9E%85", r"/(?:job-search/view|zf_user/jobs/relay/view|zf_user/jobs/view)"),
    ("잡코리아", "https://www.jobkorea.co.kr/recruit/joblist", r"/Recruit/GI_Read/\d+"),
    ("자소설닷컴", "https://jasoseol.com/recruit", r"/(?:recruit|recruitment)/\d+"),
    ("원티드", "https://www.wanted.co.kr/wdlist", r"/wd/\d+"),
    ("슈퍼루키", "https://www.superookie.com/jobs", r"/jobs/[\w-]+"),
    ("링커리어", "https://linkareer.com/list/recruit", r"/activity/\d+"),
    ("캐치", "https://www.catch.co.kr/NCS/RecruitSearch", r"/NCS/RecruitInfoDetails/\d+"),
    ("점핏", "https://jumpit.saramin.co.kr/positions", r"/position/\d+"),
    ("잡알리오", "https://job.alio.go.kr/recruit.do", r"/(?:recruitview|recruitView)\.do"),
]
MORNING = {"핵심 기업 채용 수집", "플랫폼 및 공공 IT 채용 수집", "신입·인턴 IT 공고 브리핑", "요일별 심층 탐색"}
CLOSED = {"마감", "마감됨", "접수 종료", "채용 종료", "closed", "expired"}
OPEN = {"접수중", "접수 중", "모집중", "모집 중", "open", "accepting applications"}
JUNIOR = re.compile(r"신입|경력\s*무관|인턴|\b(?:intern(?:ship)?|new grad(?:uate)?|entry.level)\b", re.I)
EXCLUDE = re.compile(r"어시스턴트|계약직|\b(?:assistant|contractor|contract)\b|(?:석사|박사)\s*(?:필수|이상)|경력\s*\d+\s*년\s*이상", re.I)

MAX_PAGE = 7_000_000
MAX_JSON = 20_000_000

class AuditError(ValueError):
    """Expected verification failure. Messages are fixed text, safe for public logs."""

def reason(exc):
    # Never print URLs, employers or response bodies: Actions logs are public.
    if isinstance(exc,urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    if isinstance(exc,(AuditError,ListingError)):
        return str(exc)
    if isinstance(exc,urllib.error.URLError):
        return "연결 실패"
    return type(exc).__name__

def close(a,b):
    """Compare Sheets values; date serials may lose float precision (30 s tolerance)."""
    numeric=all(isinstance(v,(int,float)) and not isinstance(v,bool) for v in (a,b))
    return abs(a-b)<30/86400 if numeric else a==b

def pad(row):
    return (list(row) + [""] * 19)[:19]

def host(url):
    return (u.urlsplit(url).hostname or "").lower()

def identity(url):
    p = u.urlsplit(url)
    query = sorted((k,v) for k,v in u.parse_qsl(p.query, keep_blank_values=True)
                   if not k.lower().startswith("utm_"))
    return (host(url), u.unquote(p.path).rstrip("/"), tuple(query))

def safe_url(url):
    p = u.urlsplit(url)
    return p.scheme == "https" and bool(p.hostname) and not p.username and not p.password and p.port in (None, 443)

def authorized(url, allowed):
    return safe_url(url) and host(url) in allowed

class AuditHTML(HTML):
    """Retain visible headings and title metadata for strict detail identity."""
    def __init__(self):
        super().__init__()
        self.headings=[]
        self.meta={}
        self._heading=None
        self._title=None
        self.document_title=""
    def handle_starttag(self,tag,attrs):
        super().handle_starttag(tag,attrs)
        if self.skip:
            return
        a=dict(attrs)
        if tag=="title": self._title=[]
        if tag in ("h1","h2","h3"):
            self._heading=(tag,[])
        if tag=="meta":
            key=a.get("property") or a.get("name") or a.get("itemprop")
            if key and a.get("content"):
                self.meta.setdefault(key,a["content"])
    def handle_data(self,data):
        super().handle_data(data)
        if not self.skip and self._title is not None: self._title.append(data)
        if not self.skip and self._heading:
            self._heading[1].append(data)
    def handle_endtag(self,tag):
        if tag=="title" and self._title is not None:
            self.document_title=self.document_title or norm(" ".join(self._title)); self._title=None
        if self._heading and self._heading[0]==tag:
            self.headings.append(norm(" ".join(self._heading[1])))
            self._heading=None
        super().handle_endtag(tag)

class Redirect(req.HTTPRedirectHandler):
    def __init__(self, allowed):
        self.allowed = allowed
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        if not authorized(newurl, self.allowed):
            raise AuditError("허용되지 않은 리디렉션")
        return super().redirect_request(request, fp, code, msg, headers, newurl)

def open_url(opener, request, timeout):
    """One retry for a dropped connection. An HTTP answer (403, 404 ...) is final."""
    try:
        return opener.open(request, timeout=timeout)
    except urllib.error.HTTPError:
        raise
    except (urllib.error.URLError, ConnectionError, TimeoutError):
        time.sleep(2)
        return opener.open(request, timeout=timeout)

def fetch_page(url, allowed):
    if not authorized(url, allowed):
        raise AuditError("허용되지 않은 호스트")
    opener = req.build_opener(Redirect(allowed))
    p = u.urlsplit(url)
    url = u.urlunsplit((p.scheme,p.netloc,u.quote(p.path,safe="/%:@!$&'()*+,;=-._~"),u.quote(p.query,safe="=&%:+;/?@,-._~"),""))
    request = req.Request(url, headers={"User-Agent":"CareerMonitor/1.0", "Accept":"text/html"})
    with open_url(opener,request,12) as response:
        final = response.geturl()
        if not authorized(final, allowed):
            raise AuditError("허용되지 않은 최종 주소")
        data = response.read(MAX_PAGE+1)
        if len(data) > MAX_PAGE:
            raise AuditError("페이지 크기 초과")
        page = AuditHTML()
        page.feed(data.decode(response.headers.get_content_charset() or "utf-8", errors="replace"))
        return final, page

def fetch_json(url, allowed, headers=None, body=None):
    if not authorized(url, allowed):
        raise AuditError("허용되지 않은 호스트")
    data = json.dumps(body).encode() if body is not None else None
    request = req.Request(url, data=data, headers={"User-Agent":"CareerMonitor/1.0", "Accept":"application/json", **({"Content-Type":"application/json"} if data else {}), **(headers or {})})
    with open_url(req.build_opener(Redirect(allowed)),request,20) as response:
        data = response.read(MAX_JSON+1)
    if len(data) > MAX_JSON:
        raise AuditError("응답 크기 초과")
    try:
        return json.loads(data)
    except ValueError:
        raise AuditError("JSON 아님") from None

class Listings:
    """Each public JSON listing is loaded at most once per run, failures included."""
    def __init__(self, get=fetch_json):
        self.get=get
        self.cache={}
    def load(self,name):
        if name not in self.cache:
            adapter,api_hosts,_,_=LISTINGS[name]
            try:
                self.cache[name]=(*adapter(lambda url,**kw:self.get(url,api_hosts,**kw),name),None)
            except Exception as exc:
                self.cache[name]=([],False,"목록 API "+reason(exc))
        return self.cache[name]

class BrowserFallback:
    """Only render public, successfully fetched pages; never bypass HTTP denial."""
    def __init__(self, enabled=False):
        self.enabled=enabled
        self.runtime=None
        self.browser=None
        self.attempts=0
        self.success=0
    def render(self,url,allowed):
        if not self.enabled or not authorized(url,allowed):
            raise AuditError("렌더링 비활성")
        self.attempts+=1
        if self.browser is None:
            from playwright.sync_api import sync_playwright
            self.runtime=sync_playwright().start()
            self.browser=self.runtime.chromium.launch(headless=True)
        context=self.browser.new_context(locale="ko-KR",timezone_id="Asia/Seoul")
        page=context.new_page()
        def route_request(route):
            request=route.request
            if request.is_navigation_request() and request.frame==page.main_frame and not authorized(request.url,allowed):
                route.abort()
            else:
                route.continue_()
        page.route("**/*",route_request)
        try:
            response=page.goto(url,wait_until="domcontentloaded",timeout=15000)
            if response is None or response.status>=400:
                raise AuditError("렌더링 HTTP 거부")
            page.wait_for_timeout(1500)
            if not authorized(page.url,allowed):
                raise AuditError("렌더링 중 외부 이동")
            rendered=page.content()
            if len(rendered)>MAX_PAGE:
                raise AuditError("렌더링 크기 초과")
            parsed=AuditHTML()
            parsed.feed(rendered)
            parsed.rendered=True
            self.success+=1
            return page.url,parsed
        finally:
            context.close()
    def close(self):
        if self.browser:
            self.browser.close()
        if self.runtime:
            self.runtime.stop()

def parse_deadline(raw):
    """Return (KST serial, exact aware instant or None, evidence label)."""
    if not isinstance(raw, str):
        return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
            day = dt.date.fromisoformat(raw)
            return (day-EPOCH.date()).days, None, "시각 미공개"
        value = dt.datetime.fromisoformat(raw.replace("Z","+00:00"))
        if value.tzinfo is None:
            return None  # Never treat unknown timezone as KST.
        kst = value.astimezone(KST)
        # Sheets rounds 23:59:59.999 up to the next day; closing still compares the exact instant.
        shown = kst.replace(tzinfo=None, second=0, microsecond=0)
        return (shown-EPOCH).total_seconds()/86400, kst, "시간대 확인"
    except (ValueError, OverflowError):
        return None

def date_in_window(raw, today):
    if isinstance(raw, (int,float)) and not isinstance(raw,bool):
        try:
            day = (EPOCH + dt.timedelta(days=raw)).date()
        except (ValueError, OverflowError):
            return False
    else:
        parsed = parse_deadline(raw)
        if not parsed:
            # A datetime lacking TZ is useful for deciding what to revisit, not for closure.
            try:
                y,m,d = re.match(r"\s*(20\d{2})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})",str(raw)).groups()
                day = dt.date(int(y),int(m),int(d))
            except (AttributeError, ValueError):
                return False
        else:
            day = (EPOCH + dt.timedelta(days=parsed[0])).date()
    return today <= day <= today + dt.timedelta(days=2)

def exact_job(page, url, title=None):
    jobs = list(structured(page.jsonld))
    if len(jobs) != 1:
        return None
    job = jobs[0]
    name = job.get("title")
    if not isinstance(name,str) or not name.strip():
        return None
    if title and norm(title).casefold() != norm(name).casefold():
        return None
    declared = job.get("url")
    if declared and (not isinstance(declared,str) or identity(u.urljoin(url,declared)) != identity(url)):
        return None
    if not title and not declared and not any(norm(h).casefold() == norm(name).casefold() for h in page.h1):
        return None
    return job

def heading_matches(page,title):
    return any(normalized_title(h)==normalized_title(str(title))
               for h in [*page.h1,*getattr(page,"headings",[])])

CORP=re.compile(r"\(\s*[주유재사]\s*\)|㈜|㈔|주식회사|유한회사")

def company_names(company):
    """Spellings of one employer: '(주)A', 'A 주식회사', '에이(A)' -> A, 에이, ..."""
    text=norm(CORP.sub(" ",str(company or "")))
    names={text,norm(re.sub(r"\([^)]*\)"," ",text)),*map(norm,re.findall(r"\(([^)]*)\)",text))}
    return {n.casefold() for n in names if len(n)>=2}

def company_matches(page,company):
    body=norm(CORP.sub(" "," ".join(page.body))).casefold()
    return any(re.search(r"(?<!\w)"+re.escape(n)+r"(?!\w)",body) for n in company_names(company))

DATE=r"(20\d{2})\s*[.년\-/]\s*(\d{1,2})\s*[.월\-/]\s*(\d{1,2})\s*일?\.?\s*(?:\([월화수목금토일]\))?"
CLOCK=r"(?:\s*(\d{1,2})\s*(?::|시(?!작))\s*(\d{2})?)?"
LABEL=re.compile(r"(?:마감일시|접수\s*마감일?|마감일|지원\s*마감|Application deadline|Closing date)\s*[:：]?\s*~?\s*"+DATE+CLOCK,re.I)
PERIOD=re.compile(r"(?:접수|모집|지원|공고)\s*기간\s*[:：]?\s*"+DATE+CLOCK+r"\s*[~∼–-]\s*"+DATE+CLOCK,re.I)

def labeled_date(page,kst=False):
    """Read labelled full-year dates; do not invent missing year, time, or timezone.

    A clock time is returned only with kst=True (Korean job boards); otherwise the
    timezone is unknown and only the date is used."""
    body=norm(" ".join(page.body))
    found=[m.groups() for m in LABEL.finditer(body)]+[m.groups()[5:] for m in PERIOD.finditer(body)]
    if not found:
        found=[m.groups() for m in LABEL.finditer(getattr(page,"meta",{}).get("description",""))]
    days,clocks=set(),set()
    try:
        for y,m,d,hh,mm in found:
            day=dt.date(int(y),int(m),int(d))
            days.add(day)
            if hh is not None:
                clocks.add((int(hh),int(mm or 0)))
        if len(days)!=1:
            return None
        day=days.pop()
        if not kst or len(clocks)!=1:
            return day.isoformat()
        hh,mm=clocks.pop()
        if (hh,mm)==(24,0):
            day,hh=day+dt.timedelta(days=1),0
        return dt.datetime.combine(day,dt.time(hh,mm),KST).isoformat()
    except ValueError:
        return None

def official_detail(page,url,row,src):
    """Exact configured official posting, not a generic recruiting page."""
    job=exact_job(page,url,str(row[3]))
    aliases={norm(v).casefold() for v in [src["company"],*src.get("aliases",[])]}
    if job:
        org=job.get("hiringOrganization",{})
        if isinstance(org,dict) and org.get("name") and norm(org["name"]).casefold() not in aliases:
            return None
        if not job.get("validThrough") and heading_matches(page,row[3]):
            job=dict(job)
            date=labeled_date(page)
            if date: job["validThrough"]=date
        return job
    # Only explicit status labels on an exact title and employer's detail page.
    if not heading_matches(page,row[3]) or not any(company_matches(page,a) for a in [src["company"],*src.get("aliases",[])]):
        return None
    date=labeled_date(page)
    body=norm(" ".join(page.body))
    statuses=re.findall(r"(?:접수\s*상태|채용\s*상태)\s*[:：]?\s*(접수\s*중|모집\s*중|접수\s*종료|채용\s*종료|마감됨)",body)
    unique={re.sub(r"\s+","",v) for v in statuses}
    state=None
    if len(unique)==1:
        state="open" if unique.pop() in {"접수중","모집중"} else "closed"
    if date or state:
        return {"title":str(row[3]),"validThrough":date,"jobStatus":state}
    return None

def evidence(job, current, official):
    raw = job.get("validThrough")
    parsed = parse_deadline(raw)
    status = str(job.get("jobStatus","")).strip().casefold()
    explicit_closed = status in CLOSED
    explicit_open = status in OPEN
    expired = bool(parsed and parsed[1] and parsed[1] <= current)
    state = None
    if official and not (expired and explicit_open):
        if explicit_closed or expired:
            state = "마감됨"
        elif explicit_open:
            state = "접수 중"
    note = parsed[2] if parsed else "마감 시각/시간대 미확인"
    if expired and explicit_open:
        note += "; 접수 상태와 마감 시각 충돌"
    return parsed, state, note

def proposed(row, job, current):
    parsed, state, note = evidence(job,current,True)
    patch = {}
    # A date-only source does not disprove an existing exact time on that date.
    same_day_only = (parsed and parsed[1] is None and isinstance(row[8],(int,float))
                     and int(row[8]) == int(parsed[0]))
    if parsed and not same_day_only and not close(row[8],parsed[0]) and "충돌" not in note:
        patch["I"] = parsed[0]
    if state and state != row[9]:
        patch["J"] = state
    if not parsed and not state:
        return {}
    patch["H"] = current.strftime("%Y-%m-%d %H:%M:%S")
    patch["R"] = job.get("_basis","공식 상세 공고 확인")+"; " + note + ("; 접수 상태 미확인" if not state else "")
    if "I" in patch or "J" in patch:
        diff = ", ".join(f"{col}: {row[ord(col)-65]} → {patch[col]}" for col in ("I","J") if col in patch)
        patch["S"] = (str(row[18] or "") + "\n" + patch["H"] + " 공식 재점검 " + diff + (" | "+job["_source"] if job.get("_source") else "")).strip()
    return patch

def formula_row(sheet, number, tab=DB):
    return pad(sheet.api.values().get(spreadsheetId=sheet.id,
        range=f"'{tab}'!A{number}:S{number}",valueRenderOption="FORMULA").execute(num_retries=2).get("values",[[]])[0])

def verified_patch(sheet, number, snapshot, patch, tab=DB):
    if not set(patch) <= {"H","I","J","R","S"}:
        raise ValueError("protected column")
    old = pad(sheet.read(tab,f"A{number}:S{number}")[0])
    if old != snapshot or not old[0]:
        raise RuntimeError("DB row changed; retry next run")
    formulas = formula_row(sheet,number,tab)
    if any(isinstance(formulas[ord(c)-65],str) and formulas[ord(c)-65].startswith("=") for c in patch):
        raise RuntimeError("target contains formula; no write")
    sheet.api.values().batchUpdate(spreadsheetId=sheet.id,body={"valueInputOption":"RAW",
        "data":[{"range":f"'{tab}'!{c}{number}","values":[[v]]} for c,v in patch.items()]}).execute(num_retries=0)
    back = pad(sheet.read(tab,f"A{number}:S{number}")[0])
    after = formula_row(sheet,number,tab)
    if any(not close(back[ord(c)-65],v) for c,v in patch.items()):
        raise RuntimeError("patch readback mismatch")
    if any(formulas[i]!=after[i] for i in range(19) if chr(i+65) not in patch):
        raise RuntimeError("protected cell changed during write")
    if "I" in patch: format_deadline(sheet,tab,number,back)
    return True

def morning_done(history, day):
    latest = {}
    for row in history:
        if len(row)>=4 and str(row[0]).startswith(day.isoformat()) and row[1] in MORNING:
            key = row[2]
            if key not in latest or str(row[0]) >= str(latest[key][0]):
                latest[key] = row
    return {name for name,r in latest.items() if r[3] in {"검색 성공","정상 검색","검색 완료"}}

def brave_links(key, url, day):
    q = f'site:{host(url)} ("{day:%Y.%m.%d}" OR "{day:%Y-%m-%d}" OR "{day.month}월 {day.day}일") (신입 OR 인턴) (개발 OR IT OR 엔지니어)'
    request = req.Request("https://api.search.brave.com/res/v1/web/search?"+u.urlencode({"q":q,"count":10,"country":"KR","search_lang":"ko"}),
                              headers={"X-Subscription-Token":key,"Accept":"application/json"})
    with req.urlopen(request,timeout=12) as response:
        data = json.load(response)
    return [(r.get("url",""),r.get("title","")) for r in data.get("web",{}).get("results",[])]

AUX_HOSTS = {
    "사람인":{"www.saramin.co.kr","m.saramin.co.kr","saramin.co.kr"},
    "잡코리아":{"www.jobkorea.co.kr","jobkorea.co.kr","m.jobkorea.co.kr"},
    "원티드":{"www.wanted.co.kr","wanted.co.kr"},
}
AUX_DETAILS = {
    "사람인":r"/(?:job-search/view|zf_user/jobs/relay/view|zf_user/jobs/view)\?[^#]*rec_idx=\d+",
    "잡코리아":r"/Recruit/GI_Read/\d+",
    "원티드":r"/wd/\d+",
}

def platform_identity(name,url):
    p=u.urlsplit(url)
    if name=="사람인":
        values=u.parse_qs(p.query).get("rec_idx",[])
        if len(values)==1 and values[0].isdigit() and re.search(AUX_DETAILS[name],url,re.I):
            return name,values[0]
    if name in {"잡코리아","원티드"}:
        match=re.search(AUX_DETAILS[name],p.path,re.I)
        if match:
            return name,match.group(0).rsplit("/",1)[-1]
    return identity(url)

def auxiliary_urls(row):
    out={}
    for url in re.findall(r"https://[^\s;|<>]+",str(row[18] or "")):
        url=url.rstrip(".,)")
        for name,base,pattern in PLATFORMS:
            allowed={host(base),*AUX_HOSTS.get(name,set())}
            if authorized(url,allowed) and re.search(AUX_DETAILS.get(name,pattern),url,re.I):
                out.setdefault(platform_identity(name,url),(name,url,allowed))
    return list(out.values())

def detail_url(name,url):
    """Saramin's desktop page loads the posting separately; its mobile page is complete."""
    key=platform_identity(name,url)
    return f"https://m.saramin.co.kr/job-search/view?rec_idx={key[1]}" if key[0]=="사람인" else url

def normalized_title(value):
    # Only common job-board display suffixes and whitespace, not arbitrary fuzzy matches.
    value=re.sub(r"\s*(?:모집|채용 공고|채용)\s*$","",norm(value))
    value=re.sub(r"\s*\((?:SW|소프트웨어)\)","",value,flags=re.I)
    return re.sub(r"\s+","",value).casefold()

CHANNEL=re.compile(r"(?:접수|지원)\s*방법\s*[:：]?\s*(.{1,60}?)(?=접수\s*양식|지원\s*양식|담당자|전형\s*절차|$)")

def platform_only(page):
    """True when the posting accepts applications only through the board itself.

    Then no separate official posting exists and the board posting is the real channel.
    Any other route (homepage, e-mail, visit ...) or an unreadable method gives False."""
    routes=[m[1] for m in CHANNEL.finditer(norm(" ".join(page.body)))]
    return (any(re.search(r"사람인\s*입사지원|잡코리아\s*즉시지원",r) for r in routes)
            and not any(re.search(r"홈페이지|이메일|e-?mail|우편|방문|전화|팩스|URL",r,re.I) for r in routes))

def posting_closed(page):
    body=norm(" ".join(page.body))
    return any(text in body for text in ("본 채용정보는 마감되었습니다","해당 공고는 마감된 공고입니다"))

def due_kind(kind):
    """(recheck?, type unconfirmed?). '정규직/계약직 병기' is still a regular-hire candidate."""
    kind=str(kind)
    if "어시스턴트" in kind:
        return False,False
    if re.search(r"정규직|인턴|신입",kind):
        return True,False
    unclear=not kind.strip() or ("미확인" in kind and "계약직" not in kind)
    return unclear,unclear

def auxiliary_deadline(page,url,row):
    """Deadline on a board posting whose ID is already recorded in the row's history.

    The ID and the employer must match. The title may have been reworded in the DB, so
    a difference is reported instead of discarding the date. This is history-only
    evidence: it never changes the official date or reception state."""
    job=exact_job(page,url)
    org=job.get("hiringOrganization",{}) if job else {}
    name=org.get("name","") if isinstance(org,dict) else ""
    if not (company_names(name)&company_names(row[1])) and not company_matches(page,row[1]):
        raise AuditError("기업명 불일치")
    same_title=heading_matches(page,row[3]) or bool(job and normalized_title(job.get("title"))==normalized_title(str(row[3])))
    if host(url).endswith("jasoseol.com") and getattr(page,"rendered",False):
        printed=labeled_date(page)  # Our browser runs in KST and may have converted the clock already.
    elif host(url).endswith("jasoseol.com"):
        printed=job_identity.jasoseol_deadline(" ".join(page.body)) or job_identity.jasoseol_clock(labeled_date(page,kst=True))
    else:
        printed=labeled_date(page,kst=True)
    parsed=(parse_deadline(job.get("validThrough")) if job else None) or parse_deadline(printed)
    closed=posting_closed(page)
    # Closed postings often drop their date; the closing notice alone is still evidence.
    if not parsed and not closed:
        raise AuditError("마감일 표기 없음")
    return parsed,same_title,platform_only(page),closed

# Explicitly bounded detail adapters. Title format is platform-specific; all
# required employment/location labels must be present before a new row is proposed.
BOARD_TITLE = {
    "잡코리아":r"^(.+?)\s*채용\s*[-–]\s*(.+?)\s*\|\s*잡코리아$",
    "원티드":r"^\[([^\]]+)\]\s*(.+?)\s*채용 공고\s*\|\s*원티드$",
    "사람인":r"^\[([^\]]+)\]\s*(.+?)(?:\s*\(D-\d+\))?\s*[-–]\s*사람인$",
}

def board_detail(page,source,url):
    title_pattern=BOARD_TITLE.get(source)
    if not title_pattern:
        return None  # JSON-LD remains supported on the other boards.
    title_values=[getattr(page,"document_title",""),getattr(page,"meta",{}).get("og:title","")]
    matches=[re.fullmatch(title_pattern,t) for t in title_values if t]
    matches=[m for m in matches if m]
    if not matches:
        return None
    company,title=map(norm,matches[0].groups())
    if not heading_matches(page,title) or not company_matches(page,company):
        return None
    date=labeled_date(page)
    if not date:
        return None
    text=norm(" ".join(page.body))
    career=re.search(r"(?:경력|지원자격)\s*[:：]?\s*(신입(?:\s*이상)?|경력\s*무관|경력무관)",text)
    kind=re.search(r"(?:고용형태|근무형태)\s*[:：]?\s*(정규직|채용연계형 인턴|전환형 인턴|체험형 인턴|인턴)",text)
    place=re.search(r"(?:근무지주소|근무지역|근무지|지역)\s*[:：]?\s*(서울|경기|인천)(?:특별시|광역시|도)?\s*([가-힣]{1,8}(?:구|시|군))?",text)
    if not career or not kind or not place:
        return None
    return {"title":title,"url":url,"validThrough":date,"identifier":{"value":str(platform_identity(source,url)[-1])},
            "hiringOrganization":{"name":company},"employmentType":kind.group(1),
            "description":career.group(1)+"; "+kind.group(1)+"; "+norm(" ".join(place.groups(default=""))),"labelOnly":True,
            "jobLocation":{"address":{"addressCountry":"KR","addressRegion":place.group(1),"addressLocality":place.group(2) or ""}}}

def title_key(value):
    return normalized_title(re.sub(r"^\s*\[[^\]]*\]","",str(value or "")))

def known(rows,new,today=None):
    """'duplicate', 'review' (repost or another team) or ''."""
    return job_identity.verdict(map(pad,rows),new,today=today)

def listed(job_list,row,hosts):
    """The row's posting in an official listing, by its stored number or URL.

    Only a row that never recorded an official number may match by a unique exact title:
    otherwise a repost would overwrite the deadline of the posting it replaced."""
    url=str(row[4] or "")
    official=authorized(url,hosts)
    if official:
        for job in job_list:
            if re.search(r"(?<![A-Za-z0-9])"+re.escape(job["_id"])+r"(?![A-Za-z0-9])",url):
                return job
    number=str(row[2] or "").strip()
    if number.lower() in {"미확인","미공개","없음","-"} or number in {n for _,n in job_identity.board_ids(row[18])}:
        number=""  # A job board's own number says nothing about the official listing.
    if number:
        return next((j for j in job_list if j["_id"]==number),None)
    parts=u.urlsplit(url)
    if official and re.search(r"\d",parts.path+"?"+parts.query):
        return None
    title=title_key(row[3])
    matches=[j for j in job_list if title and title_key(j["title"])==title]
    return matches[0] if len(matches)==1 else None

def revisit_auxiliary(row,fetch=fetch_page,browser=None,listings=None):
    """Return (attempts, [(platform, deadline, same title, sole channel, closed)], [failure reason])."""
    confirmed=[]
    failures=[]
    links=auxiliary_urls(row)
    for name,url,allowed in links:
        try:
            if name=="점핏" and listings:
                jobs,complete,error=listings.load(name)
                number=url.rstrip("/").rsplit("/",1)[-1].split("?")[0]
                job=next((j for j in jobs if j["_id"]==number),None)
                parsed=parse_deadline(job["validThrough"]) if job else None
                if not parsed:
                    raise AuditError(error or "목록에 없음 또는 상시")
                confirmed.append((name,parsed,normalized_title(job["title"])==normalized_title(str(row[3])),False,False))
                continue
            final,page=fetch(detail_url(name,url),allowed)
            if not authorized(final,allowed) or platform_identity(name,final)!=platform_identity(name,url):
                raise AuditError("공고 번호 불일치")
            try:
                evidence=auxiliary_deadline(page,final,row)
            except AuditError:
                if not (browser and browser.enabled):
                    raise
                final,page=browser.render(final,allowed)
                if platform_identity(name,final)!=platform_identity(name,url):
                    raise AuditError("렌더링 후 공고 번호 불일치")
                evidence=auxiliary_deadline(page,final,row)
            confirmed.append((name,*evidence))
        except Exception as exc:
            # The official API can still confirm the posting when its page is unreachable.
            if name=="사람인" and listings and not isinstance(exc,AuditError):
                number=platform_identity(name,url)[1]
                job=next((j for j in listings.load(name)[0] if j["_id"]==number),None)
                parsed=parse_deadline(job["validThrough"]) if job else None
                if parsed and company_names(job["hiringOrganization"]["name"])&company_names(row[1]):
                    confirmed.append((name,parsed,normalized_title(job["title"])==normalized_title(str(row[3])),False,job["jobStatus"]=="closed"))
                    continue
            failures.append(name+": "+reason(exc))
    return len(links),confirmed,failures

def source_search(src, current, platform=False, key="", limit=8, fetch=fetch_page, browser=None, listings=None):
    name, url, pattern = src["company"], src["url"], src["detail"]
    api_error=None
    if listings and name in LISTINGS:
        jobs,complete,api_error=listings.load(name)
        if not api_error:
            results=[(j["url"],j) for j in jobs if j["_entry"] is not False and date_in_window(j["validThrough"],current.date())]
            return results, {"source":name,"status":"검색 성공" if complete else "부분 확인","links":len(jobs),"checked":len(jobs),
                             "dated":len(results),"reason":("공식 API: IT 직군 오늘~모레 마감 " if name=="사람인" else "공개 목록 API ")+("전 건 수신" if complete else "일부 페이지 누락")}
    hosts = {host(url), *src.get("hosts",[])}
    if platform:
        hosts |= AUX_HOSTS.get(name,set())
    links = {}
    errors = [api_error] if api_error else []
    try:
        final,page = fetch(url,hosts)
        raw = [(u.urljoin(final,h),t) for h,t in page.links]
        if browser and browser.enabled and not any(re.search(pattern,l,re.I) for l,t in raw):
            try:
                final,page=browser.render(final,hosts)
                raw += [(u.urljoin(final,h),t) for h,t in page.links]
            except Exception as exc:
                errors.append("목록 렌더링 "+reason(exc))
    except Exception as exc:
        raw = []
        errors.append("목록 "+reason(exc))
    if platform and key:
        for offset in range(3):
            try:
                raw += brave_links(key,url,current.date()+dt.timedelta(days=offset))
            except Exception as exc:
                errors.append("날짜검색 "+reason(exc))
    elif platform:
        errors.append("날짜별 검색 API 미설정; 목록/상세 날짜 확인만")
    for link,title in raw:
        try:
            if platform and authorized(link,hosts):
                link=detail_url(name,link)
            if authorized(link,hosts) and identity(link)!=identity(url) and re.search(pattern,link,re.I):
                links.setdefault(identity(link),(link,title))
        except ValueError:
            continue
    # Explicitly report bounded/partial searching. No 'zero openings' inference.
    results = []
    ordered = sorted(links.values(), key=lambda pair: not bool(JUNIOR.search(pair[1])))
    for link,title in ordered[:limit]:
        try:
            final,page = fetch(link,hosts)
            same_link=(platform_identity(name,final)==platform_identity(name,link)) if platform else identity(final)==identity(link)
            job=exact_job(page,final) if same_link else None
            if same_link and platform and not job: job=board_detail(page,name,final)
            if same_link and browser and browser.enabled and not job:
                final,page=browser.render(final,hosts)
                same_link=(platform_identity(name,final)==platform_identity(name,link)) if platform else identity(final)==identity(link)
                job=exact_job(page,final) if same_link else None
                if same_link and platform and not job: job=board_detail(page,name,final)
            if job and not job.get("validThrough"):
                date=labeled_date(page)
                if date:
                    job=dict(job,validThrough=date)
            if not job:
                errors.append("상세 구조/동일성 미확인")
                continue
            if date_in_window(job.get("validThrough"),current.date()):
                results.append((link,dict(job,_size=eligibility.company_size(norm(" ".join(page.body)))) if platform else job))
        except Exception as exc:
            errors.append("상세 "+reason(exc))
    return results, {"source":name,"status":"부분 확인" if links or (raw and not errors) else "접근 실패" if not raw and errors else "부분 확인",
                     "links":len(links),"checked":min(len(links),limit),"dated":len(results),
                     "reason":"; ".join(dict.fromkeys(errors)) or "제한 목록/상세 샘플; 전수 아님"}

def region_doubt(places, company, job):
    return eligibility.region_check("; ".join(places),company,job.get("_size",""))

def candidate(src, link, job, current, platform):
    if job.get("_entry") is False:
        return None
    title = norm(job.get("title"))
    jd = norm(re.sub(r"<[^>]+>"," ",str(job.get("description") or "")))
    scope = title+" "+jd
    if not TECH.search(title) or not JUNIOR.search(scope) or EXCLUDE.search(scope):
        return None
    if FRONT.search(title) and not re.search(r"백엔드|backend|풀스택|full.?stack",title,re.I):
        return None
    if eligibility.check(title,job.get("description"))[0]=="제외":
        return None
    declared_kind = eligibility.employment_kind(job.get("employmentType"), title, job.get("description"))
    kind = "인턴" if re.search(r"인턴|\bintern(?:ship)?\b",title+" "+str(job.get("employmentType","")),re.I) else "정규직" if declared_kind!="계약직" and ("정규직" in scope or declared_kind=="정규직") else None
    if not kind:
        return None
    company = job.get("hiringOrganization",{})
    company = company.get("name","") if isinstance(company,dict) else ""
    if not company:
        return None
    # Shared official portals must prove employer identity via independently configured aliases.
    if not platform and norm(company).casefold() != norm(src["company"]).casefold():
        return None
    locations = eligibility.job_places(job)
    if not locations or (platform and region_doubt(locations,company,job)[0]=="제외"):
        return None
    parsed,state,note=evidence(job,current,not platform)
    if not parsed or state=="마감됨":
        return None
    identifier=job.get("identifier",{})
    number=str(identifier.get("value","")) if isinstance(identifier,dict) else str(identifier)
    uid=company+"-"+hashlib.sha256(str(identity(link)).encode()).hexdigest()[:16]
    timestamp=current.strftime("%Y-%m-%d %H:%M:%S")
    return [uid,company,number,title,"" if platform else link,current.date().isoformat(),
        "" if platform else str(job.get("datePosted") or ""),timestamp,parsed[0],state or "미확인",kind,
        "신입/인턴 문구 확인; 졸업·필수 자격 추가 검토","; ".join(locations),jd[:1000],"중","미확인","미확인",
        ("보조 출처; 공식 검증 필요" if platform else job.get("_basis","공식 구조화 상세")+"; 자격 추가 검토")+"; "+note,
        TASK+" | "+src["company"]+" | "+link]

LISTING_BASIS="공식 채용 목록 API 확인"

def official_evidence(row,src,name,listings,browser):
    """Official posting for a DB row, or AuditError with a log-safe reason."""
    if not src:
        raise AuditError("공식 출처 미등록 기업")
    allowed={host(src["url"]),*src.get("hosts",[])}
    url=str(row[4] or "")
    note=None
    if name in LISTINGS:
        jobs,complete,error=listings.load(name)
        job=listed(jobs,row,allowed|LISTINGS[name][1]|LISTINGS[name][2])
        if job:
            return dict(job,_basis=LISTING_BASIS,_source=job["url"])
        note=error or ("공식 공개 목록에 없음(마감 단정 안 함)" if complete else "공식 목록 일부만 확인")
    if not url.startswith("https://"):
        raise AuditError(note or "공식 URL 없음")
    if not authorized(url,allowed) or not re.search(src["detail"],url,re.I):
        raise AuditError(note or "공식 상세 URL 형식 아님")
    final,page=fetch_page(url,allowed)
    job=official_detail(page,final,row,src) if identity(final)==identity(url) else None
    if not job and browser and browser.enabled:
        final,page=browser.render(final,allowed)
        job=official_detail(page,final,row,src) if identity(final)==identity(url) else None
    if not job:
        raise AuditError(note or "공식 상세 동일성 미확인")
    return job

def verdict(stats):
    """0 full; 2 partial; 3 write or source run error, or nothing could be checked."""
    if stats["complete"]:
        return 0
    states=[s["status"] for s in stats.get("sources",[])]
    if "실행 오류" in states or states and all(s=="접근 실패" for s in states):
        return 3
    checked=stats["official_verified"]+stats["auxiliary_verified"]
    return 3 if stats["write_errors"] or (stats["due"] and not checked) else 2

def run(sheet,current,write=False,limit=8,browser=None,listings=None):
    listings=listings or Listings()
    rows=sheet.read(DB,"A:S")
    if not rows or rows[0]!=HEAD:
        raise RuntimeError("header mismatch")
    history=sheet.read(HISTORY,"A:I")
    sheet.read(COVER,"A:H")  # Existing coverage is read only; no morning overwrite.
    done=morning_done(history,current.date())
    core=json.loads((ROOT/"sources.json").read_text())
    extra=json.loads((ROOT/"deadline_official_sources.json").read_text())
    registry={}
    for s in core+extra:
        listing=LISTINGS.get(s["company"])
        for alias in [s["company"],*s.get("aliases",[]),*(listing[3] if listing else [])]:
            for key in company_names(alias):
                registry.setdefault(key,s)
    stats_official_registry=len(core)+len(extra)
    stats={"db_rows":len(rows)-1,"official_registry":stats_official_registry,"due":0,"due_type_unconfirmed":0,"official_verified":0,"auxiliary_attempts":0,"auxiliary_verified":0,"auxiliary_date_differences":0,"auxiliary_title_differences":0,"platform_is_channel":0,"platform_closed":0,"patches":0,"patches_verified":0,"unverified":0,"official_failures":Counter(),"auxiliary_failures":Counter(),"new_candidates":0,"review_only":0,"saved":0,"duplicates":0,"repost_review":0,"eligibility_review":0,"write_errors":0,"sources":[]}
    for number,raw in enumerate(rows[1:],2):
        row=pad(raw)
        wanted,unclear=due_kind(row[10])
        # A row already closed needs no further deadline check.
        if not wanted or not row[0] or str(row[9]).strip() in CLOSED or not date_in_window(row[8],current.date()):
            continue
        stats["due_type_unconfirmed"]+=unclear
        stats["due"]+=1
        src=next((registry[k] for k in sorted(company_names(row[1])) if k in registry),None)
        try:
            job=official_evidence(row,src,src["company"] if src else None,listings,browser)
            patch=proposed(row,job,current)
            if not patch:
                raise AuditError("공식 공고에 마감·상태 표기 없음")
            stats["official_verified"]+=1
            stats["patches"]+=bool("I" in patch or "J" in patch)
            if write:
                try:
                    verified_patch(sheet,number,row,patch)
                    stats["patches_verified"]+=1
                except Exception:
                    stats["write_errors"]+=1
        except Exception as exc:
            attempted,confirmed,failures=revisit_auxiliary(row,browser=browser,listings=listings)
            # The board is the employer's only application channel: nothing official is missing.
            sole=any(c[3] for c in confirmed)
            closed=any(c[4] for c in confirmed)
            stats["platform_is_channel"]+=sole
            stats["platform_closed"]+=closed
            stats["unverified"]+=not sole
            if not sole:
                stats["official_failures"][reason(exc)]+=1
            stats["auxiliary_failures"].update(failures or ([] if confirmed else ["저장된 플랫폼 상세 링크 없음"]))
            stats["auxiliary_title_differences"]+=any(not c[2] for c in confirmed)
            stats["auxiliary_attempts"]+=attempted
            stats["auxiliary_verified"]+=bool(confirmed)
            # Auxiliary evidence never overwrites official date or reception state.
            old_day=int(row[8]) if isinstance(row[8],(int,float)) else None
            differences=[(source,parsed) for source,parsed,*_ in confirmed if parsed and old_day is not None and int(parsed[0])!=old_day]
            stats["auxiliary_date_differences"]+=bool(differences)
            if write and confirmed:
                try:
                    values=", ".join(f"{name}: {(EPOCH+dt.timedelta(days=parsed[0])).date().isoformat() if parsed else '날짜 표기 없음'}{'' if same_title else ' (제목 표기 다름)'}{' (플랫폼이 유일 접수처)' if only else ''}{' (공고 마감됨)' if shut else ''}" for name,parsed,same_title,only,shut in confirmed)
                    sheet.append_verified(HISTORY,"A:I",[current.strftime("%Y-%m-%d %H:%M:%S"),TASK,"보조 출처 재점검",
                        "부분 확인","공식 날짜/접수 상태 미확인","미확인",1,len(confirmed),
                        f"{row[0]} | {values}; 공식 검증 전 DB 상태 유지"])
                except Exception:
                    stats["write_errors"]+=1
    sources=[(dict(company=n,url=url,detail=p),True) for n,url,p in PLATFORMS]
    sources.extend((s,False) for s in core if s["company"] not in done)
    due_companies={pad(raw)[1] for raw in rows[1:] if date_in_window(pad(raw)[8],current.date())}
    sources.extend((s,False) for s in extra if any(a in due_companies for a in [s["company"],*s.get("aliases",[])]) and s["company"] not in done)
    for src,platform in sources:
        saved=0
        try:
            found, report=source_search(src,current,platform,os.getenv("BRAVE_SEARCH_API_KEY",""),limit,browser=browser,listings=listings)
            report["label_only_review"]=sum(bool(j.get("labelOnly")) for _,j in found)
            for link,job in found:
                if job.get("labelOnly"):
                    stats["review_only"]+=1
                    continue  # qualifications/JD not complete enough to save
                row=candidate(src,link,job,current,platform)
                doubt=eligibility.check(job.get("title"),job.get("description"))[1] if row else ""
                if row and platform:
                    doubt=doubt or region_doubt([row[12]],row[1],job)[1]
                if doubt:
                    if known(rows[1:],row,current.date())=="duplicate":
                        stats["duplicates"]+=1
                        continue
                    stats["eligibility_review"]+=1
                    if write:
                        try:
                            sheet.note_review(row,doubt)
                        except Exception:
                            stats["write_errors"]+=1
                    continue
                if not row:
                    stats["review_only"]+=1
                    continue
                stats["new_candidates"]+=1
                if not write:
                    kind=known(rows[1:],row,current.date())
                    stats["duplicates"]+=kind=="duplicate"
                    stats["repost_review"]+=kind=="review"
                    continue
                try:
                    latest=sheet.read(DB,"A:S")
                    kind=known(latest[1:],row,current.date())
                    stats["duplicates"]+=kind=="duplicate"
                    stats["repost_review"]+=kind=="review"
                    # save() repeats the check and records a repost for review.
                    if kind!="duplicate" and sheet.save(row):
                        saved+=1
                        stats["saved"]+=1
                except Exception:
                    stats["write_errors"]+=1
            report["saved"]=saved
        except Exception as exc:
            report={"source":src["company"],"status":"실행 오류","reason":reason(exc),"dated":0,"saved":saved}
        stats["sources"].append(report)
        if write:
            try:
                sheet.append_verified(HISTORY,"A:I",[current.strftime("%Y-%m-%d %H:%M:%S"),TASK,src["company"],
                    report["status"],report["reason"],"0" if report["status"]=="검색 성공" else "미확인",report["dated"],report.get("checked",0),f"신규 저장·재조회 {saved}건"])
            except Exception:
                stats["write_errors"]+=1
    stats["morning_skipped"]=len([s for s in core if s["company"] in done])
    stats["browser_attempts"]=browser.attempts if browser else 0
    stats["browser_success"]=browser.success if browser else 0
    stats["complete"]=not stats["unverified"] and not stats["write_errors"] and all(s["status"]=="검색 성공" for s in stats["sources"])
    return stats

def integration_test(sheet):
    """Write synthetic data only into a newly created private temporary worksheet."""
    name="_deadline_test_"+uuid.uuid4().hex
    sid=secrets.randbelow(1_900_000_000)+100_000_000
    def tabs():
        return sheet.api.get(spreadsheetId=sheet.id,fields="sheets(properties(sheetId,title))").execute(num_retries=2).get("sheets",[])
    try:
        sheet.api.batchUpdate(spreadsheetId=sheet.id,body={"requests":[{"addSheet":{"properties":{"sheetId":sid,"title":name,"gridProperties":{"rowCount":10,"columnCount":19}}}}]}).execute(num_retries=0)
        row=["test-"+uuid.uuid4().hex,"TEST","1","TEST","https://example.org/job/1","2026-12-01","2026-12-02","2026-12-23",46379,"접수 중","정규직","TEST","TEST","TEST","중","지원완료","미확인","TEST","test only"]
        sheet.append_verified(name,"A:S",row)
        sheet.api.values().update(spreadsheetId=sheet.id,range=f"'{name}'!N1",valueInputOption="USER_ENTERED",body={"values":[["=1+1"]]}).execute(num_retries=0)
        snap=pad(sheet.read(name,"A1:S1")[0])
        verified_patch(sheet,1,snap,{"I":46380+10/24,"J":"마감됨","R":"공식 테스트 근거"},tab=name)
        if formula_row(sheet,1,name)[13]!="=1+1":
            raise RuntimeError("test formula preservation failed")
        try:
            verified_patch(sheet,1,pad(sheet.read(name,"A1:S1")[0]),{"P":"미지원"},tab=name)
        except ValueError:
            pass
        else:
            raise RuntimeError("protected column accepted")
        print("isolated integration test: append, reread, sparse patch, protected status and formula passed",flush=True)
    finally:
        # Only delete the exact id AND random title created by this run.
        if any(t.get("properties",{}).get("sheetId")==sid and t.get("properties",{}).get("title")==name for t in tabs()):
            sheet.api.batchUpdate(spreadsheetId=sheet.id,body={"requests":[{"deleteSheet":{"sheetId":sid}}]}).execute(num_retries=0)
        if any(t.get("properties",{}).get("sheetId")==sid and t.get("properties",{}).get("title")==name for t in tabs()):
            raise RuntimeError("temporary sheet cleanup failed")
        print("isolated integration test: temporary sheet removed",flush=True)

def main():
    ap=Parser()
    ap.add_argument("--write",action="store_true",help="Explicitly enable sparse verified updates and candidate append")
    ap.add_argument("--limit",type=int,default=8)
    ap.add_argument("--browser",action="store_true")
    ap.add_argument("--integration-test",action="store_true")
    args=ap.parse_args()
    if not 1<=args.limit<=50:
        ap.error("limit must be 1–50")
    browser=BrowserFallback(args.browser)
    try:
        sheet=Sheet(); sheet.keep_seconds=0 # Deadlines change in place here, so always read the current rows.
        if args.integration_test:
            integration_test(sheet)
            return 0
        stats=run(sheet,dt.datetime.now(KST),args.write,args.limit,browser)
        print(json.dumps(stats,ensure_ascii=False,indent=2))
        return verdict(stats)
    except Exception as exc:
        print("재점검 실패: "+db_error(exc),file=sys.stderr)
        return 3
    finally:
        browser.close()
if __name__=="__main__":
    sys.exit(main())
