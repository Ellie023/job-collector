"""Deadline audit: conservative official evidence, source isolation, sparse verified writes."""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import urllib.parse as u
import urllib.request as req
from pathlib import Path
from collector import (DB, COVER, HISTORY, HEAD, KST, HTML, ROOT, Sheet, TECH,
                       FRONT, norm, structured, same, db_error)

EPOCH = dt.datetime(1899, 12, 30)
TASK = "IT 채용 마감 재점검"
PLATFORMS = [
    ("사람인", "https://www.saramin.co.kr/zf_user/jobs/list/job-category", r"/(?:job-search/view|zf_user/jobs/relay/view|zf_user/jobs/view)"),
    ("잡코리아", "https://www.jobkorea.co.kr/recruit/joblist", r"/Recruit/GI_Read/\d+"),
    ("자소설닷컴", "https://jasoseol.com/recruit", r"/(?:recruit|recruitment)/\d+"),
    ("원티드", "https://www.wanted.co.kr/wdlist", r"/wd/\d+"),
    ("슈퍼루키", "https://www.superookie.com/jobs", r"/jobs/[\w-]+"),
    ("링커리어", "https://linkareer.com/activity", r"/activity/\d+"),
    ("캐치", "https://www.catch.co.kr/NCS/RecruitSearch", r"/NCS/RecruitInfoDetails/\d+"),
    ("점핏", "https://jumpit.saramin.co.kr/positions", r"/position/\d+"),
    ("잡알리오", "https://job.alio.go.kr/recruit.do", r"/(?:recruitview|recruitView)\.do"),
]
MORNING = {"핵심 기업 채용 수집", "플랫폼 및 공공 IT 채용 수집", "신입·인턴 IT 공고 브리핑", "요일별 심층 탐색"}
CLOSED = {"마감", "마감됨", "접수 종료", "채용 종료", "closed", "expired"}
OPEN = {"접수중", "접수 중", "모집중", "모집 중", "open", "accepting applications"}
JUNIOR = re.compile(r"신입|경력\s*무관|인턴|\b(?:intern(?:ship)?|new grad(?:uate)?|entry.level)\b", re.I)
EXCLUDE = re.compile(r"어시스턴트|계약직|\b(?:assistant|contractor|contract)\b|(?:석사|박사)\s*(?:필수|이상)|경력\s*\d+\s*년\s*이상", re.I)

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

class Redirect(req.HTTPRedirectHandler):
    def __init__(self, allowed):
        self.allowed = allowed
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        if not authorized(newurl, self.allowed):
            raise ValueError("untrusted redirect")
        return super().redirect_request(request, fp, code, msg, headers, newurl)

def fetch_page(url, allowed):
    if not authorized(url, allowed):
        raise ValueError("untrusted host")
    opener = req.build_opener(Redirect(allowed))
    p = u.urlsplit(url)
    url = u.urlunsplit((p.scheme,p.netloc,u.quote(p.path,safe="/%:@!$&'()*+,;=-._~"),u.quote(p.query,safe="=&%:+;/?@,-._~"),""))
    request = req.Request(url, headers={"User-Agent":"CareerMonitor/1.0", "Accept":"text/html"})
    with opener.open(request, timeout=12) as response:
        final = response.geturl()
        if not authorized(final, allowed):
            raise ValueError("untrusted final URL")
        data = response.read(2_000_001)
        if len(data) > 2_000_000:
            raise ValueError("page exceeds limit")
        page = HTML()
        page.feed(data.decode(response.headers.get_content_charset() or "utf-8", errors="replace"))
        return final, page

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
        return (kst.replace(tzinfo=None)-EPOCH).total_seconds()/86400, kst, "시간대 확인"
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
                day = dt.date.fromisoformat(str(raw)[:10])
            except ValueError:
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
    if parsed and not same_day_only and row[8] != parsed[0] and "충돌" not in note:
        patch["I"] = parsed[0]
    if state and state != row[9]:
        patch["J"] = state
    if not parsed and not state:
        return {}
    patch["H"] = current.strftime("%Y-%m-%d %H:%M:%S")
    patch["R"] = "공식 상세 JobPosting 확인; " + note + ("; 접수 상태 미확인" if not state else "")
    if "I" in patch or "J" in patch:
        diff = ", ".join(f"{col}: {row[ord(col)-65]} → {patch[col]}" for col in ("I","J") if col in patch)
        patch["S"] = (str(row[18] or "") + "\n" + patch["H"] + " 공식 재점검 " + diff).strip()
    return patch

def formula_row(sheet, number):
    return pad(sheet.api.values().get(spreadsheetId=sheet.id,
        range=f"'{DB}'!A{number}:S{number}",valueRenderOption="FORMULA").execute(num_retries=2).get("values",[[]])[0])

def verified_patch(sheet, number, snapshot, patch):
    if not set(patch) <= {"H","I","J","R","S"}:
        raise ValueError("protected column")
    old = pad(sheet.read(DB,f"A{number}:S{number}")[0])
    if old != snapshot or not old[0]:
        raise RuntimeError("DB row changed; retry next run")
    formulas = formula_row(sheet,number)
    if any(isinstance(formulas[ord(c)-65],str) and formulas[ord(c)-65].startswith("=") for c in patch):
        raise RuntimeError("target contains formula; no write")
    sheet.api.values().batchUpdate(spreadsheetId=sheet.id,body={"valueInputOption":"RAW",
        "data":[{"range":f"'{DB}'!{c}{number}","values":[[v]]} for c,v in patch.items()]}).execute(num_retries=0)
    back = pad(sheet.read(DB,f"A{number}:S{number}")[0])
    after = formula_row(sheet,number)
    if any(back[ord(c)-65]!=v for c,v in patch.items()):
        raise RuntimeError("patch readback mismatch")
    if any(formulas[i]!=after[i] for i in range(19) if chr(i+65) not in patch):
        raise RuntimeError("protected cell changed during write")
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

def auxiliary_urls(row):
    out={}
    for url in re.findall(r"https://[^\s;|<>]+",str(row[18] or "")):
        url=url.rstrip(".,)")
        for name,base,pattern in PLATFORMS:
            allowed={host(base),*AUX_HOSTS.get(name,set())}
            if authorized(url,allowed) and re.search(AUX_DETAILS.get(name,pattern),url,re.I):
                out.setdefault(identity(url),(name,url,allowed))
    return list(out.values())

def normalized_title(value):
    # Only common job-board display suffixes and whitespace, not arbitrary fuzzy matches.
    value=re.sub(r"\s*(?:모집|채용 공고|채용)\s*$","",norm(value))
    return re.sub(r"\s+","",value).casefold()

def auxiliary_deadline(page,url,row):
    job=exact_job(page,url)
    if job and normalized_title(job.get("title"))==normalized_title(str(row[3])):
        org=job.get("hiringOrganization",{})
        if isinstance(org,dict) and norm(org.get("name","")).casefold()==norm(str(row[1])).casefold():
            return parse_deadline(job.get("validThrough"))
    # Public platform detail date label, only if the exact title and employer are visible.
    if not any(normalized_title(h)==normalized_title(str(row[3])) for h in page.h1):
        return None
    body=norm(" ".join(page.body))
    if not re.search(r"(?<![\w])"+re.escape(str(row[1]))+r"(?![\w])",body):
        return None
    matches=re.findall(r"마감일\s*(20\d{2})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})(?:\s*\([월화수목금토일]\))?",body)
    if len(set(matches))!=1:
        return None
    y,m,d=map(int,matches[0])
    try:
        return parse_deadline(dt.date(y,m,d).isoformat())
    except ValueError:
        return None

def revisit_auxiliary(row,fetch=fetch_page):
    confirmed=[]
    attempts=0
    for name,url,allowed in auxiliary_urls(row):
        attempts+=1
        try:
            final,page=fetch(url,allowed)
            if identity(final)!=identity(url):
                continue
            date=auxiliary_deadline(page,url,row)
            if date:
                confirmed.append((name,date))
        except Exception:
            continue
    return attempts,confirmed

def source_search(src, current, platform=False, key="", limit=8, fetch=fetch_page):
    name, url, pattern = src["company"], src["url"], src["detail"]
    hosts = {host(url), *src.get("hosts",[])}
    if platform:
        hosts |= AUX_HOSTS.get(name,set())
    links = {}
    errors = []
    try:
        final,page = fetch(url,hosts)
        raw = [(u.urljoin(final,h),t) for h,t in page.links]
    except Exception as exc:
        raw = []
        errors.append("목록 "+type(exc).__name__)
    if platform and key:
        for offset in range(3):
            try:
                raw += brave_links(key,url,current.date()+dt.timedelta(days=offset))
            except Exception as exc:
                errors.append("날짜검색 "+type(exc).__name__)
    elif platform:
        errors.append("날짜별 검색 API 미설정; 목록만")
    for link,title in raw:
        try:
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
            job = exact_job(page,link) if identity(final)==identity(link) else None
            if not job:
                errors.append("상세 구조/동일성 미확인")
                continue
            if date_in_window(job.get("validThrough"),current.date()):
                results.append((link,job))
        except Exception as exc:
            errors.append("상세 "+type(exc).__name__)
    return results, {"source":name,"status":"부분 확인" if links or (raw and not errors) else "접근 실패" if not raw and errors else "부분 확인",
                     "links":len(links),"checked":min(len(links),limit),"dated":len(results),
                     "reason":"; ".join(dict.fromkeys(errors)) or "제한 목록/상세 샘플; 전수 아님"}

def candidate(src, link, job, current, platform):
    title = norm(job.get("title"))
    jd = norm(re.sub(r"<[^>]+>"," ",str(job.get("description") or "")))
    scope = title+" "+jd
    if not TECH.search(title) or not JUNIOR.search(scope) or EXCLUDE.search(scope):
        return None
    if FRONT.search(title) and not re.search(r"백엔드|backend|풀스택|full.?stack",title,re.I):
        return None
    kind = "인턴" if re.search(r"인턴|\bintern(?:ship)?\b",title+" "+str(job.get("employmentType","")),re.I) else "정규직" if "정규직" in scope else None
    if not kind:
        return None
    company = job.get("hiringOrganization",{})
    company = company.get("name","") if isinstance(company,dict) else ""
    if not company:
        return None
    # Shared official portals must prove employer identity via independently configured aliases.
    if not platform and norm(company).casefold() != norm(src["company"]).casefold():
        return None
    loc = job.get("jobLocation",[])
    loc = [loc] if isinstance(loc,dict) else loc
    locations=[]
    for item in loc if isinstance(loc,list) else []:
        a = item.get("address",{}) if isinstance(item,dict) else {}
        if not isinstance(a,dict):
            continue
        country = str(a.get("addressCountry","")).upper()
        locality = norm(str(a.get("addressRegion",""))+" "+str(a.get("addressLocality","")))
        if country in {"KR","KOR","KOREA","SOUTH KOREA","REPUBLIC OF KOREA","대한민국","한국"} and locality:
            locations.append(locality)
    if not locations or (platform and not re.search(r"서울|경기|인천|Seoul|Gyeonggi|Incheon", " ".join(locations), re.I)):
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
        ("보조 출처; 공식 검증 필요" if platform else "공식 구조화 상세; 자격 추가 검토")+"; "+note,
        TASK+" | "+src["company"]+" | "+link]

def run(sheet,current,write=False,limit=8):
    rows=sheet.read(DB,"A:S")
    if not rows or rows[0]!=HEAD:
        raise RuntimeError("header mismatch")
    history=sheet.read(HISTORY,"A:I")
    sheet.read(COVER,"A:H")  # Existing coverage is read only; no morning overwrite.
    done=morning_done(history,current.date())
    core=json.loads((ROOT/"sources.json").read_text())
    registry={s["company"]:s for s in core}
    stats={"db_rows":len(rows)-1,"due":0,"official_verified":0,"auxiliary_attempts":0,"auxiliary_verified":0,"auxiliary_date_differences":0,"patches":0,"patches_verified":0,"unverified":0,"new_candidates":0,"saved":0,"duplicates":0,"write_errors":0,"sources":[]}
    for number,raw in enumerate(rows[1:],2):
        row=pad(raw)
        if not date_in_window(row[8],current.date()) or not row[0] or not re.search(r"정규직|인턴|신입",str(row[10])) or re.search(r"계약직|어시스턴트",str(row[10])):
            continue
        stats["due"]+=1
        src=registry.get(row[1])
        try:
            if not src:
                raise ValueError("official employer not registered")
            allowed={host(src["url"]),*src.get("hosts",[])}
            url=str(row[4])
            if not authorized(url,allowed) or not re.search(src["detail"],url,re.I):
                raise ValueError("not trusted posting URL")
            final,page=fetch_page(url,allowed)
            job=exact_job(page,url,str(row[3])) if identity(final)==identity(url) else None
            if not job:
                raise ValueError("posting identity unverified")
            patch=proposed(row,job,current)
            if not patch:
                raise ValueError("deadline and status unverified")
            stats["official_verified"]+=1
            stats["patches"]+=bool("I" in patch or "J" in patch)
            if write:
                try:
                    verified_patch(sheet,number,row,patch)
                    stats["patches_verified"]+=1
                except Exception:
                    stats["write_errors"]+=1
        except Exception:
            stats["unverified"]+=1
            attempted,confirmed=revisit_auxiliary(row)
            stats["auxiliary_attempts"]+=attempted
            stats["auxiliary_verified"]+=bool(confirmed)
            # Auxiliary evidence never overwrites official date or reception state.
            old_day=int(row[8]) if isinstance(row[8],(int,float)) else None
            differences=[(source,parsed) for source,parsed in confirmed if old_day is not None and int(parsed[0])!=old_day]
            stats["auxiliary_date_differences"]+=bool(differences)
            if write and confirmed:
                try:
                    values=", ".join(f"{name}: {(EPOCH+dt.timedelta(days=parsed[0])).date().isoformat()}" for name,parsed in confirmed)
                    sheet.append_verified(HISTORY,"A:I",[current.strftime("%Y-%m-%d %H:%M:%S"),TASK,"보조 출처 재점검",
                        "부분 확인","공식 날짜/접수 상태 미확인","미확인",1,len(confirmed),
                        f"{row[0]} | {values}; 공식 검증 전 DB 상태 유지"])
                except Exception:
                    stats["write_errors"]+=1
    sources=[(dict(company=n,url=url,detail=p),True) for n,url,p in PLATFORMS]
    sources.extend((s,False) for s in core if s["company"] not in done)
    for src,platform in sources:
        saved=0
        try:
            found, report=source_search(src,current,platform,os.getenv("BRAVE_SEARCH_API_KEY",""),limit)
            for link,job in found:
                row=candidate(src,link,job,current,platform)
                if not row:
                    continue
                stats["new_candidates"]+=1
                if not write:
                    stats["duplicates"]+=any(same(r,row) or link in str(pad(r)[18]) for r in rows[1:])
                    continue
                try:
                    latest=sheet.read(DB,"A:S")
                    if any(same(r,row) or link in str(pad(r)[18]) for r in latest[1:]):
                        stats["duplicates"]+=1
                    elif sheet.save(row):
                        saved+=1
                        stats["saved"]+=1
                except Exception:
                    stats["write_errors"]+=1
            report["saved"]=saved
        except Exception as exc:
            report={"source":src["company"],"status":"실행 오류","reason":type(exc).__name__,"dated":0,"saved":saved}
        stats["sources"].append(report)
        if write:
            try:
                sheet.append_verified(HISTORY,"A:I",[current.strftime("%Y-%m-%d %H:%M:%S"),TASK,src["company"],
                    report["status"],report["reason"],"부분 확인",report["dated"],report.get("checked",0),f"신규 저장·재조회 {saved}건"])
            except Exception:
                stats["write_errors"]+=1
    stats["morning_skipped"]=len([s for s in core if s["company"] in done])
    stats["complete"]=not stats["unverified"] and not stats["write_errors"] and all(s["status"]=="검색 성공" for s in stats["sources"])
    return stats

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--write",action="store_true",help="Explicitly enable sparse verified updates and candidate append")
    ap.add_argument("--limit",type=int,default=8)
    args=ap.parse_args()
    if not 1<=args.limit<=50:
        ap.error("limit must be 1–50")
    try:
        stats=run(Sheet(),dt.datetime.now(KST),args.write,args.limit)
        print(json.dumps(stats,ensure_ascii=False,indent=2))
        return 0 if stats["complete"] else 2
    except Exception as exc:
        print("재점검 실패: "+db_error(exc),file=sys.stderr)
        return 1
if __name__=="__main__":
    sys.exit(main())
