"""Conservative public career-page collector. No credentials in code."""
import argparse
import datetime as dt
import difflib
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.parse
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo
import eligibility
import job_fit
import job_identity
import samsung_board
import sheets_quota
import daily_boards
from deadline_sources import LISTINGS, ListingError

ROOT = Path(__file__).parent
KST = ZoneInfo("Asia/Seoul")
DB = "전체 채용 공고 DB"
COVER = "검색 커버리지"
HISTORY = "검색 실패 이력"
REVIEW_TASK = "공고 검토 대기"
HEAD = ["공고 ID","기업","공고번호","직무","공식 URL","최초 발견일","공식 게시일","마지막 검증 KST","마감 일시 KST","접수 상태","고용형태","지원자격","근무지","JD","적합도","지원 상태","장애인 전형·우대","검증 상태","출처·변경 이력"]
TECH = re.compile(r"백엔드|서버|클라우드|인프라|개발|엔지니어|시스템|네트워크|보안|데이터|자동화|테스트|아키텍|컴퓨팅|소프트웨어|임베디드|\b(?:AI|ML|SW|QA|SRE|DevOps|backend|software|engineer|developer|cloud|platform|technical|security|network|data|infrastructure|architect)\b", re.I)
JUNIOR = re.compile(r"신입|인턴|경력\s*무관|초급|어시스턴트|주니어|\b(?:intern(?:ship)?|entry.level|junior|new.grad|graduate|assistant|associate)\b",re.I)
GENERAL = re.compile(r"어시스턴트|계약직|사무보조|운영지원|\b(?:assistant|contract)\b",re.I)
FRONT = re.compile(r"프론트엔드|front[ -]?end",re.I)
CLOSED = re.compile(r"채용이 종료|마감된 공고|접수가 종료|no longer accepting|position is closed",re.I)
BUSINESS = re.compile(r"마케팅|마케터|영업|세일즈|사업\s*(?:기획|개발|전략|제휴)|\b(?:marketing|marketer|sales|business development)\b",re.I)
# Business phrases that contain a word which would otherwise read as technical work.
BUSINESS_PHRASE = re.compile(r"(?:사업|비즈니스|영업|마케팅|세일즈|시장|고객|판로|교육)\s*(?:개발|운영)|business development",re.I)
HANDS_ON = re.compile(r"개발|엔지니어|운영|백엔드|서버|아키텍|기술\s*지원|데이터\s*(?:분석|사이언)|\b(?:engineer(?:ing)?|developer|backend|SRE|DevOps|architect|data (?:analyst|scientist))\b",re.I)
def business_only(title):
    """'금융 클라우드 사업기획·마케팅' names a technology but is not technical work."""
    return bool(BUSINESS.search(title)) and not HANDS_ON.search(BUSINESS_PHRASE.sub(" ",title))
# Technical titles that TECH does not name: IDC/IT assistants, app testing, model research, open recruitment.
IT_WORK = re.compile(r"(?<![A-Za-z])(?:IT|IDC|MLOps|LLM|NLP|R&D)(?![A-Za-z])|\b[Tt]est(?:ing)?\b|전산|데이터\s*센터|기술\s*(?:연구|지원)|연구\s*개발|정보(?:보호|통신|시스템)|머신\s*러닝|딥\s*러닝|공채|공개\s*채용|전\s*직군")
CLOUD_COMPANY = re.compile(r"(?:NAVER|네이버|NHN|KT|메가존)\s*(?:CLOUD|클라우드)",re.I)
def without_employer_tag(text,company):
    """Drop '[메기존클라우드]' as well as '[메가존클라우드]': a misspelt employer tag is still the employer.
    '[클라우드] 운영' stays, because that tag describes the job."""
    names=[re.sub(r"\W","",n).casefold() for n in (company,*(LISTINGS[company][3] if company in LISTINGS else ())) if n]
    def tag(m):
        x=re.sub(r"\W","",m[1]).casefold()
        ours=any(abs(len(x)-len(n))<=1 and difflib.SequenceMatcher(None,x,n).ratio()>=.8 for n in names)
        return " " if ours else m[0]
    return re.sub(r"\[([^\]]*)\]",tag,text or "")
def technical(text,company=""):
    """The employer's own name ('메가존클라우드') is not evidence of technical work."""
    text=CLOUD_COMPANY.sub(" ",without_employer_tag(text,company))
    return bool(TECH.search(text) or IT_WORK.search(text))
def now(): return dt.datetime.now(KST)
def stamp(): return now().strftime("%Y-%m-%d %H:%M:%S")
def norm(s): return re.sub(r"\s+"," ",s or "").strip()
def canonical(url):
    p=urllib.parse.urlsplit(url)
    q=[(k,v) for k,v in urllib.parse.parse_qsl(p.query) if k.lower() not in {"lang","type","ref","source"} and not k.lower().startswith("utm_")]
    return urllib.parse.urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path.rstrip("/"),urllib.parse.urlencode(sorted(q)),""))
def deadline_serial(value):
    if not value: return "미공개", "마감 미공개"
    if str(value)=="수시": return "수시", "공식 상시/채용시 마감"
    try:
        s=str(value)
        d=dt.datetime.fromisoformat(s.replace("Z","+00:00"))
        d=d.astimezone(KST).replace(tzinfo=None) if d.tzinfo else d
        d=d.replace(second=0,microsecond=0) # Sheets rounds 23:59:59.999 up to 00:00 of the next day.
        return (d-dt.datetime(1899,12,30)).total_seconds()/86400, "마감 시각 미공개" if len(s)==10 else "마감 시각 표기 확인"
    except ValueError: return "미공개", "원문 마감 파싱 실패"

class Parser(argparse.ArgumentParser):
    """Usage errors exit 3: argparse's default 2 means partial coverage here."""
    def error(self,message):
        self.print_usage(sys.stderr); self.exit(3,f"{self.prog}: error: {message}\n")

class HTML(HTMLParser):
    def __init__(self):
        super().__init__(); self.links=[]; self.body=[]; self.skip=0; self.anchor=None; self.h=None; self.h1=[]; self.jsonld=[]; self.ld=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in ("script","style"):
            self.skip+=1
            if tag=="script" and a.get("type")=="application/ld+json": self.ld=[]
        if self.skip: return
        if tag=="a": self.anchor=[a.get("href",""),[]]
        if tag=="h1": self.h=[]
    def handle_endtag(self,tag):
        if tag in ("script","style") and self.skip:
            self.skip-=1
            if self.ld is not None:
                try: self.jsonld.append(json.loads("".join(self.ld)))
                except ValueError: pass
                self.ld=None
            return
        if self.skip: return
        if tag=="a" and self.anchor:
            self.links.append((self.anchor[0],norm(" ".join(self.anchor[1])))); self.anchor=None
        if tag=="h1" and self.h is not None:
            self.h1.append(norm(" ".join(self.h))); self.h=None
    def handle_data(self,data):
        if self.ld is not None: self.ld.append(data)
        if self.skip: return
        self.body.append(data)
        if self.anchor: self.anchor[1].append(data)
        if self.h is not None: self.h.append(data)

def structured(items):
    for x in items:
        if isinstance(x,list): yield from structured(x)
        elif isinstance(x,dict):
            if x.get("@type")=="JobPosting" or "JobPosting" in (x.get("@type") or []): yield x
            if "@graph" in x: yield from structured(x["@graph"])

def ascii_url(url):
    p=urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((p.scheme,p.netloc,urllib.parse.quote(p.path,safe="/%:@!$&'()*+,;=-._~"),urllib.parse.quote(p.query,safe="=&%:+;/?@,-._~"),""))

def fetch(url, timeout=15, parser=HTML):
    url=ascii_url(url)
    req=urllib.request.Request(url,headers={"User-Agent":"CareerMonitor/1.0 (public job links; low frequency)","Accept":"text/html"})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        h=parser(); h.feed(r.read(7_000_000).decode(r.headers.get_content_charset() or "utf-8",errors="replace")); return h

# 당근 stays on its HTML list: that works, and the API's other host would hide existing DB rows from the duplicate check.
API_SOURCES={"네이버","네이버클라우드","카카오","라인플러스","쿠팡","우아한형제들","토스","메가존클라우드","베스핀글로벌","스마일샤크","NHN Cloud"}
IT_ONLY={"카카오","우아한형제들"} # Their listing query already asks for technology roles only.

def fetch_json(url, hosts, timeout=20, headers=None, body=None):
    """GET, or a read-only POST search when body is given."""
    data=json.dumps(body).encode() if body is not None else None
    req=urllib.request.Request(url,data=data,headers={"User-Agent":"CareerMonitor/1.0 (public job links; low frequency)","Accept":"application/json",**({"Content-Type":"application/json"} if data else {}),**(headers or {})})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        if urllib.parse.urlsplit(r.geturl()).hostname not in hosts: raise ListingError("허용되지 않은 최종 주소")
        data=r.read(30_000_001)
    if len(data)>30_000_000: raise ListingError("응답 크기 초과")
    return json.loads(data)

def listing_request(url,hosts,**kw):
    """Retry a timed-out listing read once. Never retry HTTP denials or writes."""
    try: return fetch_json(url,hosts,**kw)
    except (TimeoutError,urllib.error.URLError) as exc:
        if not isinstance(getattr(exc,"reason",exc),TimeoutError): raise
        time.sleep(1)
        return fetch_json(url,hosts,**kw)

def load_listing(company):
    """(jobs, complete, error) from the employer's own public JSON listing."""
    adapter,hosts,_,_=LISTINGS[company]
    try: return (*adapter(lambda url,**kw: listing_request(url,hosts,**kw),company),"")
    except ListingError as e: return [],False,"목록 API "+str(e)
    except urllib.error.HTTPError as e: return [],False,f"목록 API HTTP {e.code}"
    except Exception as e: return [],False,"목록 API "+type(e).__name__

# A page footer or a list of other jobs is long enough to pass for a posting; its section headings are not there.
JOB_SECTION=re.compile(r"(?:담당|주요|수행)\s*업무|업무\s*(?:내용|소개)|하는\s*일|합류하(?:면|게)|(?:지원|필수|응모)\s*(?:자격|요건|조건)|자격\s*(?:요건|조건|사항)|우대\s*(?:사항|조건|요건)|이런\s*(?:분|업무|일)|responsibilit|qualification|requirements|what you(?:'ll| will) do|who you are",re.I)
RELATED_JOBS=re.compile(r"목록에서\s*더\s*보기|다른\s*(?:채용\s*)?공고\s*(?:보기|더)|이런 (?:채용|공고)은 어떠세요|related jobs|similar jobs",re.I)
def job_text(page,title):
    """The posting's own text from its title onward; "" when the page does not show it."""
    description=next(structured(page.jsonld),{}).get("description")
    if description: return str(description)
    for i,x in enumerate(page.body):
        if norm(title) not in norm(x): continue
        text=RELATED_JOBS.split("\n".join(page.body[i:]),maxsplit=1)[0]
        if len(norm(text))>=300 and JOB_SECTION.search(text): return text
        return "" # Later mentions of the title are menus or lists of other jobs.
    return ""

def render(url):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        exe=os.getenv("CHROMIUM_PATH")
        with p.chromium.launch(headless=True,**({"executable_path":exe} if exe else {})) as b:
            page=b.new_page(); response=page.goto(url,wait_until="domcontentloaded",timeout=25000)
            if response and response.status>=400: raise RuntimeError("browser HTTP "+str(response.status))
            page.wait_for_timeout(2000)
            h=HTML(); h.feed(page.content()); return h

def listed_page(src,job,browser,second=False):
    """(detail page carrying the listing's facts, whether the posting text itself was read).
    second: the title says nothing about new graduates. When the listing's own text already shows
    that the posting will not be saved, its page is not opened: that is most of a large board."""
    if src.get("daily"):
        text=daily_boards.description(job,browser,fetch,render)
        page=HTML()
        page.body=[job["hiringOrganization"]["name"],job["title"],text]
        facts={k:v for k,v in job.items() if not k.startswith("_")}
        page.jsonld=[{**facts,"@type":"JobPosting","description":text}]
        return page,bool(text)
    listed=job.get("_text") or ""
    enough=second and len(norm(listed))>=100 and (
        eligibility.check(job["title"],listed)[0]=="제외" or not open_to_new(listed,job.get("_career","")))
    page=HTML() if enough else fetch(job["url"])
    text=listed if len(norm(listed))>=100 else job_text(page,job["title"])
    if not text and browser:
        page=render(job["url"]); text=job_text(page,job["title"])
    facts={k:v for k,v in job.items() if not k.startswith("_")}
    page.jsonld=[{**facts,"@type":"JobPosting","description":text or facts["description"]}]
    # The adapter already filtered by affiliate; classify() looks for the name in the text.
    page.body.insert(0," ".join([src["company"],*LISTINGS[src["company"]][3]]))
    return page,bool(text)

def allowed(src,url):
    host=urllib.parse.urlsplit(url).hostname
    return host in {urllib.parse.urlsplit(src["url"]).hostname,*src.get("hosts",[])}
def links(src,raw):
    out={}
    for href,title in raw:
        url=urllib.parse.urljoin(src["url"],href)
        if allowed(src,url) and re.search(src["detail"],url,re.I) and title:
            k=canonical(url)
            if k!=canonical(src["url"]) and len(title)<1200: out.setdefault(k,(url,title))
    return list(out.values())

def screen(title):
    if FRONT.search(title) and not re.search("full.?stack|풀스택|백엔드|backend",title,re.I): return False
    # Technical titles without junior evidence are kept for human review, not bulk written.
    return bool((TECH.search(title) and JUNIOR.search(title)) or (GENERAL.search(title) and JUNIOR.search(title)))

SENIOR = re.compile(r"시니어|수석|책임급|팀장|파트장|실장|리더|\b(?:senior|sr|staff|principal|lead|leader|head|director|manager)\b",re.I)
# "경력 5년 이하" and "경력 0~8년" do not refuse a new graduate.
CAREER_ONLY = re.compile(r"경력(?!\s*(?:무관|0|\d+\s*년?\s*(?:이하|미만)))")
ENTRY_LINE = re.compile(r"^\W*신입\W*$|신입\s*(?:정규직|지원|환영|채용|사원\s*(?:모집|채용))",re.I)
NEWCOMER_TASK = re.compile(r"신입\s*(?:사원|직원|입사자|개발자|구성원)?\s*(?:교육|온보딩|멘토|입사자)")
def worth_reading(title,company,label=""):
    """A technical title that does not say whether new graduates may apply, e.g. 'ML Backend Engineer'."""
    text=without_employer_tag(title,company)
    if screen(title) or SENIOR.search(text) or CAREER_ONLY.search(label or text): return False
    if FRONT.search(text) and not re.search("full.?stack|풀스택|백엔드|backend",text,re.I): return False
    return technical(title,company) and not business_only(text) and bool(job_fit.judge(text,company)[0])
def open_to_new(text,career=""):
    """True only when the listing's career field or the posting itself says new graduates may apply."""
    if career in {"신입","경력무관","신입·경력","인턴"}: return True
    return any((eligibility.OPEN_TO_NEW.search(x) or ENTRY_LINE.search(x)) and not NEWCOMER_TASK.search(x)
               for x in eligibility.segments(text))
def fitness(title,company,label="",body=""):
    """상 or 중 by the rule the other collectors use; 하 is non-technical work, never stored."""
    if not technical(title+" "+label,company): return "하"
    # That rule only grades here. What core stores is still decided by technical() and business_only().
    return job_fit.judge(without_employer_tag(title,company),company,body)[0] or "중"

def classify(src,url,label,page,screened=False):
    """screened: the caller already found in the posting that new graduates may apply, or will decide."""
    body=norm(" ".join(page.body))
    job=next(structured(page.jsonld),{})
    title=norm(job.get("title") or next((x for x in page.h1 if x),label))
    if not title or CLOSED.search(body) or not (screened or screen(title+" "+label)): return None
    # Explicit shared portal affiliation checks, conservative.
    identity=title+" "+label+" "+body[:2500]
    for company, pattern in {"네이버":r"\[?NAVER\]?(?!\s*CLOUD|\s*LABS|\s*WEBTOON)|\[네이버\]","네이버클라우드":r"NAVER\s*CLOUD|네이버클라우드","NHN Cloud":r"NHN\s*Cloud","KT Cloud":r"kt\s*cloud","삼성SDS":r"삼성SDS","LG CNS":r"LG\s*CNS","메가존클라우드":r"메가존클라우드"}.items():
        if src["company"]==company and not re.search(pattern,identity,re.I): return None
    if src["company"]=="네이버" and re.search(r"NAVER (?:CLOUD|LABS|WEBTOON)|네이버(?:클라우드|랩스|웹툰)",title,re.I): return None
    if src["company"]=="메가존클라우드" and re.search(r"관계사|쿠버릭스",title): return None
    if re.search(r"석사|박사|master.s degree|phd|doctoral",title,re.I) and not re.search(r"(?:석사|박사)\s*우대",title): return None
    if re.search(r"(?:석사|박사)\s*(?:필수|이상)",label): return None
    if re.search(r"경력\s*\d+\s*년\s*이상",label) and not JUNIOR.search(title): return None
    # No unsupported assumptions about location, deadline or actual apply button.
    declared_kind=eligibility.employment_kind(job.get("employmentType"),title,label,job.get("description"))
    kind="인턴" if re.search(r"인턴|\bintern",title+" "+label,re.I) or declared_kind=="인턴" else "계약직" if "계약직" in title+" "+label or declared_kind=="계약직" else "정규직" if "정규직" in label or declared_kind=="정규직" else "고용형태 미확인"
    roll="수시" if re.search(r"상시 모집|상시채용|채용\s*시\s*(?:까지|마감)|채용시까지",label+" "+body[:1200]) else None
    deadline, note=deadline_serial(job.get("validThrough") or roll)
    if isinstance(deadline,(float,int)) and deadline < deadline_serial(now().date().isoformat())[0]: return None
    posting=job.get("datePosted") or ""
    if deadline=="미공개":
        m=re.search(r"(?:20\d{2}[.년/-]\s*)?\d{1,2}[.월/-]\s*\d{1,2}(?:일)?(?:\s*\([월화수목금토일]\))?(?:\s*(?:오후|오전)?\s*\d{1,2}(?:시\s*\d{1,2}분|:\d{2}))?\s*마감",body)
        if m: note+="; 원문: "+m.group(0)
    uid=src["company"]+"-"+hashlib.sha256(canonical(url).encode()).hexdigest()[:16]
    identifier=job.get("identifier",{})
    number=str(identifier.get("value","")) if isinstance(identifier,dict) else str(identifier or "")
    if not number:
        parts=urllib.parse.urlsplit(url)
        key={"www.samsungcareers.com":"no","careers.gabia.com":"seq"}.get(parts.hostname,"annoId")
        query=urllib.parse.parse_qs(parts.query)
        number=query.get(key,[""])[0] or parts.path.rstrip("/").split("/")[-1]
    locations=job.get("jobLocation") or []
    if isinstance(locations,dict): locations=[locations]
    locs=[]
    for loc in locations if isinstance(locations,list) else []:
        address=(loc or {}).get("address",{}) if isinstance(loc,dict) else {}
        if not isinstance(address,dict): continue
        country=address.get("addressCountry","")
        if isinstance(country,dict): country=country.get("name","")
        if country and str(country).upper() not in {"KR","KOR","KOREA","SOUTH KOREA","REPUBLIC OF KOREA","대한민국","한국"}: continue
        locality=norm(" ".join(str(address.get(k,"") or "") for k in ("addressRegion","addressLocality")))
        if locality: locs.append(locality)
    if locations and not locs and all(isinstance(l,dict) and isinstance(l.get("address"),dict) and l["address"].get("addressCountry") for l in locations):
        countries=[l["address"]["addressCountry"] for l in locations]
        if all(isinstance(c,str) and c.upper() not in {"KR","KOR","KOREA","SOUTH KOREA","REPUBLIC OF KOREA","대한민국","한국"} for c in countries): return None
    # exact short source excerpt for later JD review; avoid boilerplate guesses.
    jd=norm(re.sub("<[^>]+>"," ",str(job.get("description") or ""))) or body[:650]
    aff=fitness(title,src["company"],label,jd)
    status="미확인"
    return [uid,src["company"],number,title,url,now().date().isoformat(),str(posting),stamp(),deadline,status,kind,"목록/직무명 기반 후보; 신입 허용·졸업·상세 자격 검토", "; ".join(locs) or "미확인",jd[:1000],aff,"미확인","우대 문구 확인" if re.search(r"장애인.{0,25}우대",body) else "미확인","공식 상세 본문 확인; 잠정 적합도; 실제 접수/지역/자격 미확인; "+note,"Python 수집 후보; "+src["url"]+" | "+url]

def same(a,b): return job_identity.classify(a,b)=="duplicate"

def db_error(exc):
    # Public Actions logs must not expose request URL, spreadsheet ID or response body.
    status=getattr(exc,"code",None) if isinstance(exc,urllib.error.HTTPError) else getattr(getattr(exc,"resp",None),"status",None)
    return type(exc).__name__ + (f" HTTP {status}" if isinstance(status,int) else "")

def format_deadline(sheet,tab,number,row):
    """Show the deadline serial in column I as a date. Best effort: the value is already saved."""
    end=row[8] if len(row)>8 else None
    if isinstance(end,bool) or not isinstance(end,(int,float)): return False
    # A whole-day serial is a date without a time, unless the source stated midnight.
    dated=float(end).is_integer() and "마감 시각 표기 확인" not in str(row[17] if len(row)>17 else "")
    fmt={"type":"DATE","pattern":"yyyy-mm-dd"} if dated else {"type":"DATE_TIME","pattern":"yyyy-mm-dd hh:mm"}
    try:
        if tab not in sheet.tab_ids: # Tab IDs never change: one read per run, not one per posting.
            tabs=sheet.api.get(spreadsheetId=sheet.id,fields="sheets(properties(sheetId,title))").execute(num_retries=2)["sheets"]
            sheet.tab_ids={t["properties"]["title"]:t["properties"]["sheetId"] for t in tabs}
        sid=sheet.tab_ids[tab]
        sheet.api.batchUpdate(spreadsheetId=sheet.id,body={"requests":[{"repeatCell":{
            "range":{"sheetId":sid,"startRowIndex":number-1,"endRowIndex":number,"startColumnIndex":8,"endColumnIndex":9},
            "cell":{"userEnteredFormat":{"numberFormat":fmt}},"fields":"userEnteredFormat.numberFormat"}}]}).execute(num_retries=2)
    except Exception as exc:
        # Raising here would report a saved row as a failed write.
        print("deadline format skipped: "+db_error(exc),file=sys.stderr)
        return False
    return True

WHOLE={DB:"A:S",HISTORY:"A:I"}

class Sheet:
    tab_ids={}; kept={}  # Replaced per instance on first use, never changed in place.
    keep_seconds=180
    def __init__(self):
        from google.oauth2.service_account import Credentials
        from googleapiclient.discovery import build
        raw=os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
        if not raw: raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON missing")
        cred=Credentials.from_service_account_info(json.loads(raw),scopes=["https://www.googleapis.com/auth/spreadsheets"])
        self.id=os.environ["SPREADSHEET_ID"]; self.api=build("sheets","v4",credentials=cred,cache_discovery=False,requestBuilder=sheets_quota.request_builder()).spreadsheets()
        if self.read(DB,"A1:S1")[0]!=HEAD: raise RuntimeError("DB header mismatch; no writes")
    def read(self,tab,range_):
        return self.api.values().get(spreadsheetId=self.id,range=f"'{tab}'!{range_}",valueRenderOption="UNFORMATTED_VALUE").execute(num_retries=3).get("values",[])
    def all_rows(self,tab):
        """Whole tab for duplicate checks. Re-read every few minutes, not once per posting:
        this run's own appends are added below, and only outside edits can be missed meanwhile."""
        kept=self.kept.get(tab)
        if kept is None or time.monotonic()-kept[0]>=self.keep_seconds:
            kept=(time.monotonic(),list(self.read(tab,WHOLE[tab]))); self.kept={**self.kept,tab:kept}
        return kept[1]
    def append_verified(self,tab,range_,row):
        try: target=self._append_verified(tab,range_,row)
        except Exception:
            self.kept={k:v for k,v in self.kept.items() if k!=tab} # Unknown result: read again next time.
            raise
        if tab in self.kept: self.kept[tab][1].append(list(row))
        return target
    def _append_verified(self,tab,range_,row):
        # Do not retry ambiguous append; caller checks DB next run.
        res=self.api.values().append(spreadsheetId=self.id,range=f"'{tab}'!{range_}",valueInputOption="RAW",insertDataOption="INSERT_ROWS",body={"values":[row]}).execute(num_retries=0)
        target=res["updates"]["updatedRange"]
        back=self.api.values().get(spreadsheetId=self.id,range=target,valueRenderOption="UNFORMATTED_VALUE").execute(num_retries=3).get("values",[])
        if not back or back[0]!=row: raise RuntimeError("append readback mismatch: "+target)
        if len(row)==len(HEAD): format_deadline(self,tab,int(re.search(r"![A-Z]+(\d+)",target).group(1)),row)
        return target
    def record(self,company,status,found,details,reason,saved):
        cov=[] if company in daily_boards.NAMES else self.read(COVER,"A1:H27")
        for i,r in enumerate(cov,1):
            if r and r[0]==company:
                # Preserve successful timestamp and unknown consecutive-failure count.
                success={"C":stamp(),"E":0} if status=="검색 성공" else {}
                edits={"B":stamp(),"D":status,"F":found,"G":details,"H":reason,**success}
                self.api.values().batchUpdate(spreadsheetId=self.id,body={"valueInputOption":"RAW","data":[{"range":f"'{COVER}'!{col}{i}","values":[[val]]} for col,val in edits.items()]}).execute(num_retries=2)
                check=self.read(COVER,f"A{i}:H{i}")[0]
                if check[0]!=company or check[3]!=status or check[5]!=found: raise RuntimeError("coverage readback mismatch")
                break
        else:
            # New daily boards have no reserved coverage rows. Never reuse platform or weekday rows.
            if company not in daily_boards.NAMES: raise RuntimeError("coverage source row missing")
        # A completed record links one source to an Actions attempt, not to overall workflow success.
        result=f"Python 신규 저장·검증 {saved}건"
        run=os.getenv("GITHUB_RUN_ID",""); attempt=os.getenv("GITHUB_RUN_ATTEMPT","")
        if os.getenv("GITHUB_ACTIONS")=="true" and run.isascii() and run.isdigit() and attempt.isascii() and attempt.isdigit():
            result+=f"; Actions {run}/{attempt}"
        self.append_verified(HISTORY,"A:I",[stamp(),"핵심 기업 채용 수집",company,status,reason,0 if status=="검색 성공" else "미확인",found,details,result])
    def save(self,row):
        """Core save decision: True = verified new row, False = review, None = duplicate.
        Only a verified append is truthy, as required by the deadline recheck too."""
        kind=job_identity.verdict(self.all_rows(DB)[1:],row)
        if kind=="duplicate": return None
        if kind=="review":
            self.note_review(row)
            return False
        if kind: raise ValueError("unknown identity decision")
        self.append_verified(DB,"A:S",row)
        return True
    def note_review(self,row,reason="같은 기업·직무의 재게시 또는 다른 팀 공고"):
        """Keep a doubtful posting visible in the private history tab, once per URL."""
        url=row[4] if str(row[4]).startswith("http") else next(reversed(job_identity.urls(row[18])),"")
        return note_posting(self,row[1],row[3],url,reason)
    def hold(self,row,reason):
        """Doubtful eligibility: note it for review unless the DB already has this posting."""
        if job_identity.verdict(self.all_rows(DB)[1:],row)=="duplicate": return False
        return self.note_review(row,reason)

def note_posting(sheet,company,title,url,reason,*,shared=False):
    past=sheet.all_rows(HISTORY)
    key=f"{title} | {url}"
    if any(len(r)>8 and r[1]==REVIEW_TASK and r[2]==company and
           (r[8]==key if shared or not url else str(r[8]).endswith("| "+url)) for r in past): return False
    sheet.append_verified(HISTORY,"A:I",[stamp(),REVIEW_TASK,company,"검토 필요",reason,"미확인",1,1,key])
    return True

class Cafe24Board(HTMLParser):
    """Cafe24 embeds the JD in <dd> and repeats it in a table. Never submit the apply form."""
    def __init__(self):
        super().__init__()
        self.openings=[]; self.cells=None; self.text=None
    def handle_starttag(self,tag,attrs):
        if tag=="dt":
            self.cells=[]; self.text=[]
        elif tag=="dd" and self.cells is not None:
            self.text=[]
        elif tag=="br" and self.text is not None: self.text.append("\n")
    def handle_data(self,data):
        if self.text is not None: self.text.append(data)
    def handle_endtag(self,tag):
        if tag=="dl": self.cells=self.text=None
        if tag not in ("dt","dd") or self.text is None: return
        self.cells.append("".join(self.text).strip()); self.text=None
        if len(self.cells)==3:
            title,period,body=self.cells
            if title and "모집기간" in period and "마감" not in period and "지원하기" in body:
                self.openings.append((norm(title),body))
            self.cells=None

def cafe24_board(src,sheet):
    """No individual GET URL. A shared board must never identify an auto-saved row."""
    review=[]; errors=[]; listings=[]; failed=False
    try: listings=fetch(src["url"],parser=Cafe24Board).openings
    except Exception as exc: errors.append("HTTP "+db_error(exc))
    for title,body in listings:
        if not technical(title,src["company"]) or business_only(title): continue
        if not screen(title+" "+body[:900]): continue
        why="공식 목록 내 공고: 개별 상세 URL·자격 확인 필요"
        review.append({"url":src["url"],"label":title,"reason":why})
        if sheet:
            try: note_posting(sheet,src["company"],title,src["url"],why,shared=True)
            except Exception as exc:
                failed=True; errors.append("DB 검토 이력 오류: "+db_error(exc)); break
    n=len(listings); status="부분 확인" if n else "접근 실패"
    reason=(f"공식 목록 본문 {n}건; 개별 URL 없음·검토 전용 {len(review)}건; 페이지 범위 미검증"
            if n else "모집 중인 본문 미확인(공고 없음 아님)")
    if errors: reason+="; "+" | ".join(errors)
    result=dict(company=src["company"],status=status,detail_links=0,inline_posts=n,found=0,details=n,
                nontech=0,saved=0,reason=reason,store_error=failed,candidates=[],review=review)
    return finish_company(result,sheet,0 if n else "미확인")

def post_form(url,form):
    req=urllib.request.Request(url,data=form.encode(),headers={"User-Agent":"CareerMonitor/1.0 (public job links; low frequency)","Accept":"text/html","Content-Type":"application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req,timeout=20) as r: return r.read(7_000_000).decode("utf-8",errors="replace")

def samsung_postings(src,sheet):
    """Group-wide postings cover many roles, so a person decides; nothing is saved as a candidate."""
    review=[]; errors=[]; rows=[]; complete=False; failed=False; skipped=0
    try: rows,complete=samsung_board.openings(post_form,src["company"])
    except samsung_board.BoardError as exc: errors.append(str(exc))
    except Exception as exc: errors.append("HTTP "+db_error(exc))
    for row in rows:
        if samsung_board.experienced_only(row): skipped+=1; continue
        review.append({"url":row["url"],"label":row["title"],"reason":"통합 공고: 모집 직무·자격 직접 확인"})
        if sheet:
            try: note_posting(sheet,src["company"],row["title"],row["url"],samsung_board.note(row))
            except Exception as exc:
                failed=True; errors.append("DB 검토 이력 오류: "+db_error(exc)); break
    status="접근 실패" if errors and not rows else "검색 성공" if complete and not errors else "부분 확인"
    reason=f"삼성 채용 목록 {src['company']} {len(rows)}건"+("; 전 건 수신" if complete else "; 일부 누락" if status!="접근 실패" else "")+f"; 검토 대기 대상 {len(review)}건; 경력 전용 {skipped}건"
    if errors: reason+="; "+" | ".join(errors)
    result=dict(company=src["company"],status=status,detail_links=len(rows),found=0,details=len(rows),nontech=0,saved=0,
                reason=reason,store_error=failed,candidates=[],review=review)
    return finish_company(result,sheet,"미확인" if status=="접근 실패" else 0)

def daangn_total(src,page,items):
    """Only the unfiltered official board can prove coverage. Count distinct role IDs, not tags."""
    if src["company"]!="당근" or src["url"]!="https://careers.daangn.com/jobs/": return None
    totals=set(re.findall(r"(?<![0-9,])([0-9]+)\s*개의 공고가 열려있어요",norm(" ".join(page.body))))
    if len(totals)!=1: return None
    ids=[re.fullmatch(r"/jobs/role/([0-9]+)/?",urllib.parse.urlsplit(u).path) for u,_ in items]
    if not ids or not all(ids) or len({m[1] for m in ids})!=len(ids): return None
    return int(totals.pop())

def browser_links(src,max_pages):
    # Browser rendering handles ordinary JS; it does not evade access controls.
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        exe=os.getenv("CHROMIUM_PATH")
        with p.chromium.launch(headless=True,**({"executable_path":exe} if exe else {})) as b:
            page=b.new_page()
            response=page.goto(src["url"],wait_until="domcontentloaded",timeout=25000)
            if response and response.status>=400: raise RuntimeError("browser HTTP "+str(response.status))
            out=[]; seen=set()
            for _ in range(max_pages):
                page.wait_for_timeout(1200)
                # Some boards hydrate long after the navigation menu. Wait once for the
                # source's own posting pattern, not for a fixed number of unrelated links.
                if not out:
                    from playwright.sync_api import TimeoutError as BrowserTimeout
                    try:
                        page.wait_for_function(
                            """detail => {const re=new RegExp(detail,'i');
                               return [...document.links].some(a=>re.test(a.href) && a.innerText.trim());}""",
                            arg=src["detail"],timeout=5500)
                    except BrowserTimeout: pass  # The caller still labels an empty board unknown.
                chunk=page.locator("a[href]").evaluate_all("(els) => els.map(e => [e.href, (e.innerText||e.getAttribute('aria-label')||e.title||'').trim()])")
                signature=tuple(sorted(a[0] for a in chunk))
                if signature in seen: break
                seen.add(signature); out.extend(chunk)
                nxt=page.get_by_role("button",name=re.compile(r"^(다음|더 보기|더보기|Next|Load more)$",re.I)).first
                if nxt.count()==0: nxt=page.get_by_role("link",name=re.compile(r"^(다음|더 보기|더보기|Next|Load more)$",re.I)).first
                if nxt.count()==0 or not nxt.is_visible() or not nxt.is_enabled(): break
                nxt.click(timeout=5000)
            return out

def collect(src, args, sheet):
    if src.get("inline")=="cafe24":
        return cafe24_board(src,sheet)
    if src.get("inline")=="samsung":
        return samsung_postings(src,sheet)
    errors=[]; found=0; details=0; saved=0; candidates=[]; review=[]; store_error=False
    jobs=None; complete=False; unread=0; nontech=0; held=0
    # One outcome per provisional candidate. Eligibility holds are outside this denominator.
    outcomes=[]; counts=dict(duplicate=0,review=0,unchecked=0,uncertain=0)
    if src.get("daily"):
        # On shared boards generic HTML fallback could attribute a different affiliate.
        try:
            listed,complete=daily_boards.listing(src,listing_request)
            jobs={j["url"]:j for j in listed}
            if len(jobs)!=len(listed): complete=False
        except Exception as exc:
            jobs={}; errors.append("공식 목록 "+db_error(exc))
    elif src["company"] in API_SOURCES:
        listed,complete,problem=load_listing(src["company"])
        if problem: errors.append(problem) # Fall back to the page's own links below.
        else: jobs={j["url"]:j for j in listed}
    if jobs is None:
        try: listing=fetch(src["url"]); raw=listing.links
        except Exception as e: listing=None; raw=[]; errors.append("HTTP "+db_error(e))
        items=links(src,raw)
        expected=daangn_total(src,listing,items) if listing else None
        complete=expected is not None and len(items)==expected
        if args.browser and not complete:
            try: items=links(src,raw+browser_links(src,args.max_pages))
            except Exception as e: errors.append("Browser "+db_error(e))
    else:
        items=[(url,norm(j["title"]+" "+j["_career"])) for url,j in jobs.items() if j["_entry"] is not False and j["jobStatus"]!="closed"]
    total=len(items) if jobs is None else len(jobs)
    started=time.monotonic()
    for url,title in items:
        if src.get("daily"):
            if time.monotonic()-started>180:
                complete=False; errors.append("상세 확인 시간 제한"); break
            listed=jobs[url]
            if not daily_boards.technical_role(listed): continue
            if SENIOR.search(listed["title"]) or (FRONT.search(title) and not re.search("full.?stack|풀스택|백엔드|backend",title,re.I)): continue
        # The title alone rarely says whether new graduates may apply; then the posting decides.
        second=not screen(title)
        if second and not src.get("daily"):
            if not worth_reading(jobs[url]["title"] if jobs is not None else title,src["company"],"" if jobs is not None else title): continue
        try:
            if jobs is not None:
                page,read=listed_page(src,jobs[url],args.browser,second)
            else:
                page=fetch(url)
                # Do not treat a blank client-rendered shell as the posting.
                read=bool(job_text(page,next((h for h in page.h1 if h),title)))
                if args.browser and not read:
                    page=render(url)
                    read=bool(job_text(page,next((h for h in page.h1 if h),title)))
                # Older boards without a verifiable total stay partial even in a lightweight preview.
                if not args.browser and not complete and page.h1: read=True
            if second and not read:
                if src.get("daily"): unread+=1
                held+=1
                review.append({"label":title,"url":url,"reason":"신입 여부 판단 보류: 상세 본문 미확인"})
                continue
            if (jobs is None or src.get("daily")) and not read:
                unread+=1
                review.append({"label":title,"url":url,"reason":"공식 상세 본문 미확인"})
                continue
            employer=jobs[url]["hiringOrganization"]["name"] if src.get("daily") else src["company"]
            details+=1; row=classify({**src,"company":employer},url,title,page,screened=second)
            job=next(structured(page.jsonld),{}) if row else {}
            text=job.get("description") or "\n".join(page.body)
            # English years of experience only from the posting itself, not from a whole page.
            limit,why=eligibility.strictest(eligibility.graduation_check(title,text),eligibility.degree_check(title,text),eligibility.experience_check(row[3],job.get("description"))) if row else ("","")
            if row and src.get("daily"):
                # For broad titles require evidence of technical work in the posting.
                row[14]=job_fit.judge(row[3],row[1],text)[0] or "하"
            if row and (row[14]=="하" or business_only(row[3])):
                # Policy: non-technical work is counted, never stored, assistant and contract jobs included.
                nontech+=1; limit,why="제외","비기술 직무"
            if (second or src.get("daily")) and row and limit!="제외":
                posted=job.get("description") or job_text(page,row[3])
                kind,cause=eligibility.check(row[3],posted)
                if kind: limit,why=kind,cause
                career=jobs[url]["_career"] if jobs is not None else ""
                junior_title=src.get("daily") and JUNIOR.search(row[3])
                if limit!="제외" and not junior_title and not open_to_new(posted,career):
                    # Counted for every such posting; only the target roles are worth a review line each.
                    held+=1
                    limit,why=("검토","신입 지원 가능 여부 미기재") if row[14]=="상" else ("보류","신입 지원 가능 여부 미기재(건수만)")
            if row and not read and limit!="제외":
                unread+=1
                if not limit: limit,why="검토","상세 본문 미확인"
            if limit:
                review.append({"url":url,"label":title,"reason":why})
                if sheet and limit=="검토":
                    try: sheet.hold(row,why)
                    except Exception as exc:
                        store_error=True
                        errors.append("DB 검토 이력 오류: "+db_error(exc))
            elif row:
                found+=1; candidates.append(row)
                if not sheet:
                    outcome="unchecked"
                else:
                    try:
                        decision=sheet.save(row)
                        if decision is True: saved+=1; outcome="saved"
                        elif decision is None: outcome="duplicate"
                        elif decision is False: outcome="review"
                        else: raise ValueError("unknown save decision")
                    except Exception as exc:
                        # An append might already have happened. Never guess or retry it.
                        store_error=True
                        outcome="uncertain"
                        errors.append("DB 저장 오류/결과 불확실: "+db_error(exc))
                if outcome!="saved": counts[outcome]+=1
                outcomes.append({"url":url,"result":outcome})
            else: review.append({"url":url,"label":title,"reason":"상세 확인 후 필터/소속 불명"})
        except Exception as e:
            errors.append("detail "+db_error(e)); review.append({"url":url,"label":title,"reason":"상세/저장 오류"})
        if store_error: break
        time.sleep(.3)
    # No links from an HTML page means the list was not read, never that there are no jobs.
    # Only a listing that declares its own total can prove an empty result.
    if complete and not errors and not unread: status="검색 성공"
    else: status="부분 확인" if total or complete else "접근 실패"
    if jobs is None:
        scope=f"공식 상세 링크 {total}개; "+("페이지/필터 전체범위 미검증" if total else "목록을 읽지 못함(공고 없음 아님)")
        if expected is not None:
            scope=f"공식 목록 {expected}건; 고유 상세 링크 {total}개; "+("목록 수 일치" if complete else "정적 목록 불일치")
        if unread: scope+=f"; 상세 본문 미확인 {unread}건"
    elif src.get("daily"):
        scope="목록 확인 불가(공고 없음 아님)" if not total and not complete else f"공식 목록 {total}건"+("; 전체 확인" if complete else "; 전체 범위 미검증")
        if unread: scope+=f"; 상세 본문 미확인 {unread}건"
    else: scope=f"공개 목록 API {total}건"+("(IT 직군)" if src["company"] in IT_ONLY else "")+("; 전 건 수신" if complete else "; 일부 페이지 누락")+(f"; 상세 본문 미확인 {unread}건" if unread else "")
    parts=[scope,f"잠정 후보 {found}건"]
    if nontech: parts.append(f"비기술 제외 {nontech}건")
    if held: parts.append(f"신입 여부 판단 보류 {held}건")
    if errors: parts.append(" | ".join(errors[:5]))
    reason="; ".join(parts)
    if found:
        reason+=("; 기존 중복 {duplicate}건; 동일성 검토 {review}건; "
                 "DB 미대조 {unchecked}건; 저장 판단·결과 미확인 {uncertain}건").format(**counts)
    result={"outcomes":outcomes,"outcome_counts":counts,"company":src["company"],"status":status,"detail_links":total,"found":found,"details":details,"nontech":nontech,"held":held,"saved":saved,"reason":reason,"store_error":store_error,"candidates":candidates,"review":review}
    return finish_company(result,sheet,found if total or complete else "미확인")

def finish_company(result,sheet,found):
    """Losing the history write must not erase a successful DB readback from the report."""
    if sheet:
        try:
            sheet.record(result["company"],result["status"],found,result["details"],result["reason"],result["saved"])
        except Exception as exc:
            result.update(store_error=True,status="실행 오류",reason="DB 이력 저장 오류: "+db_error(exc)+"; "+result["reason"])
    return result

def public_result(result):
    """Counts and status only: this repository's Actions logs and artifacts are public."""
    out={k:v for k,v in result.items() if k not in ("candidates","review","outcomes")}
    out["reason"]=re.sub(r"https?://\S+","[url]",str(out.get("reason","")))
    reasons={}
    for x in result.get("review",[]): reasons[x["reason"]]=reasons.get(x["reason"],0)+1
    return {**out,"review_reasons":reasons}

def exit_code(results):
    """0 full, 2 partial, 3 a DB/run error or not one source reachable."""
    if any(r.get("store_error") or r["status"]=="실행 오류" for r in results): return 3
    if results and all(r["status"]=="접근 실패" for r in results): return 3
    return 0 if all(r["status"]=="검색 성공" for r in results) else 2

def main():
    ap=Parser()
    ap.add_argument("--source",action="append",help="exact company name, repeatable")
    ap.add_argument("--write",action="store_true")
    ap.add_argument("--browser",action="store_true")
    ap.add_argument("--max-pages",type=int,default=5)
    ap.add_argument("--report",default="report.json")
    ap.add_argument("--show-candidates",action="store_true",help="include job details in the report; local use only")
    a=ap.parse_args()
    if a.show_candidates and os.getenv("GITHUB_ACTIONS"): ap.error("--show-candidates is not allowed in public Actions")
    sources=json.loads((ROOT/"sources.json").read_text())
    if a.source:
        sources=[s for s in sources if s["company"] in a.source]
        if len(sources)!=len(set(a.source)): ap.error("unknown --source")
    try: sheet=Sheet() if a.write else None
    except Exception as exc:
        print("DB 초기화 실패: "+db_error(exc),file=sys.stderr)
        return 3
    results=[]
    for src in sources:
        try: r=collect(src,a,sheet)
        except Exception as e:
            r={"company":src["company"],"status":"실행 오류","reason":str(e)[:500]}
        results.append(r); Path(a.report).write_text(json.dumps(results if a.show_candidates else [public_result(x) for x in results],ensure_ascii=False,indent=2),encoding="utf-8")
        print(r["company"],r["status"],"links",r.get("detail_links","미확인"),"details",r.get("details","미확인"),"found",r.get("found","미확인"),"nontech",r.get("nontech","미확인"),"saved",r.get("saved","미확인"),"outcomes",r.get("outcome_counts",{}),"held",r.get("held","미확인"),"reasons",public_result(r)["review_reasons"],flush=True)
        # Collector-made text only (error type and HTTP status); never the response or a posting.
        if r.get("store_error"): print("  "+public_result(r)["reason"],flush=True)
        if r.get("store_error"): break
    return exit_code(results)
if __name__=="__main__": sys.exit(main())
