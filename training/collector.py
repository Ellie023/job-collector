"""Public training/work-experience evidence collector. No private Page credentials."""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, os, re, time, urllib.request, urllib.parse, urllib.error
from pathlib import Path
from html.parser import HTMLParser
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo
from training.periods import signals
from training.cj_careers import collect_cj
from training.work24_programs import programs, active_it

SOURCES = Path(__file__).with_name("sources.json")
KST = ZoneInfo("Asia/Seoul")
DATE = re.compile(r"(?:20\d{2}[.년/-]\s*)?\d{1,2}[.월/-]\s*\d{1,2}(?:일)?|20\d{2}년\s*\d{1,2}월")
RECRUIT = re.compile(r"모집|접수|신청|지원\s*일정|교육\s*일정|선발|마감|recruit|apply",re.I)
TOPIC = re.compile(r"백엔드|서버|클라우드|인프라|DevOps|SW|소프트웨어|AI|데이터|개발|보안|반도체|교육|부트캠프|일경험|인턴|프로젝트",re.I)
DETAIL = re.compile(r"모집|교육과정|교육 일정|신청|공지|채용|bootcamp|recruit|course|notice|program|dreamverse|apply",re.I)
CONTACT = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|(?<!\d)0\d{1,2}[- )]+\d{3,4}[- ]+\d{4}")
BLOCKS = {"p","li","tr","article","section","div","h1","h2","h3","h4","a","dt","dd","td","th","main"}
SKIP = {"script","style","noscript","header","footer","nav"}
def norm(s): return re.sub(r"\s+"," ",s).strip()
def public_text(s): return CONTACT.sub("[contact omitted]", norm(s))
def digest(s): return hashlib.sha256(s.encode()).hexdigest()
GATED = re.compile(r"(?:비공개|보호된)\s*페이지|this page is private",re.I)
LIVE = {"open","closes_today","upcoming","needs_review"}
def site(url):
    """Hostname without www., so example.com -> www.example.com is the same site."""
    return (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")
def expand(url, today):
    """Fill {today} and {today+N} so date-filtered listing URLs never go stale."""
    return re.sub(r"\{today(?:\+(\d+))?\}",lambda m:(today+dt.timedelta(days=int(m[1] or 0))).isoformat(),url)
def now(): return dt.datetime.now(KST).isoformat(timespec="seconds")

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]; self.skip=0; self.links=[]; self.texts=[]; self.visible=[]
    def handle_starttag(self,tag,attrs):
        if tag in SKIP: self.skip+=1
        if not self.skip and tag in BLOCKS:
            self.stack.append([tag,dict(attrs).get("href",""),[]])
    def handle_endtag(self,tag):
        if tag in SKIP and self.skip: self.skip-=1; return
        if self.skip or tag not in BLOCKS: return
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                _,href,data=self.stack.pop(i); s=public_text(" ".join(data))
                if s and len(s)<=1600: self.texts.append(s)
                if tag=="a" and href and s: self.links.append((href,s))
                break
    def handle_data(self,data):
        if not self.skip:
            self.visible.append(data)
            for obj in self.stack:
                if sum(map(len,obj[2]))<2500: obj[2].append(data)

def extract(html, url):
    return scan(html,url)[:2]

def scan(html, url):
    p=Page(); p.feed(html)
    evidence=[]
    for s in p.texts:
        if len(s)>=12 and RECRUIT.search(s) and (DATE.search(s) or TOPIC.search(s)) and s not in evidence:
            evidence.append(s)
    # Smaller, scoped evidence first; no whole-page status or inferred eligibility.
    evidence.sort(key=lambda s:(not bool(DATE.search(s)),len(s)))
    evidence=evidence[:80]
    links=[]
    for href,label in p.links:
        u=urllib.parse.urljoin(url,href)
        pu=urllib.parse.urlsplit(u)
        if pu.scheme=="https" and site(u)==site(url) and not pu.username and not pu.password and (DETAIL.search(label) or re.search(r"(?:prgmDtl|wr_id=|rm_ix=|articleNo=|p_process=select-board-view)", u)):
            u=urllib.parse.urldefrag(u)[0]
            if u!=url and u not in links: links.append(u)
    links.sort(key=lambda u:not bool(re.search(r"prgmDtl|wr_id=|rm_ix=|articleNo=|p_process=select-board-view",u)))
    return evidence,links[:8],bool(GATED.search(norm(" ".join(p.visible))))

def fetch(url, timeout=15):
    req=urllib.request.Request(url,headers={"User-Agent":"TrainingMonitor/1.0 (public recruitment notices)","Accept":"text/html"})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        final=r.geturl()
        if site(final)!=site(url):
            raise ValueError("redirect to different host; review official destination")
        if "html" not in r.headers.get("Content-Type","").lower(): raise ValueError("non-HTML source")
        raw=r.read(2_000_001)
        if len(raw)>2_000_000: raise ValueError("response exceeded size limit")
        return raw.decode(r.headers.get_content_charset() or "utf-8",errors="replace")

def retry_fetch(url, getter=fetch, attempts=3, sleep=time.sleep):
    """Retry transient server/network failures only; never retry forbidden/login."""
    for i in range(attempts):
        try:
            return getter(url)
        except (urllib.error.URLError, TimeoutError) as exc:
            code=getattr(exc,"code",None)
            if (code is not None and code not in {408,429,500,502,503,504}) or i+1==attempts:
                raise
            wait=(getattr(exc,"headers",None) or {}).get("Retry-After","")
            sleep(min(int(wait),15) if str(wait).isdigit() else 2*2**i)

def is_portal_list(url):
    return "selectWkexPrgmList" in urllib.parse.urlsplit(url).path

def visit(url, getter=fetch, browser=None):
    errors=[]
    def attempt(method, call):
        try:
            html=call(url)
            evidence,links,gated=scan(html,url)
            status = "restricted" if gated else "evidence" if evidence else "partial"
            meta = {}
            if not gated and is_portal_list(url):
                listed, meta = read_programs(html, dt.datetime.now(KST))
                status = "evidence" if meta["verified"] else "partial"
            else:
                listed = [] if gated else signals(evidence,dt.datetime.now(KST))
            return {"url":url,"checked_at":now(),
                    "status":status, **({"portal":meta} if meta else {}),
                    "evidence":evidence,"signals":listed,"fingerprint":digest(json.dumps(evidence,ensure_ascii=False)),
                    "links":links,"method":method,"attempt_errors":errors}
        except Exception as exc:
            errors.append({"method":method,"error":type(exc).__name__,"http_status":getattr(exc,"code",None)})
            return None
    result=attempt("http",lambda u: retry_fetch(u,getter) if getter is fetch else getter(u))
    # Menus and filter tags count as weak evidence, so undated HTML is rendered too.
    # A password-protected page is reported, never opened another way.
    dated=lambda r: sum(bool(DATE.search(s)) for s in r["evidence"])
    needs_render = not result or (result["status"] != "restricted" and (
        result["status"] == "partial" if "portal" in result else not dated(result)))
    if browser and needs_render and not any(e["http_status"] in {401,403,429} for e in errors):
        rendered=attempt("browser",browser)
        if rendered and result:
            if "portal" in result:
                better = rendered["status"] == "evidence" or (
                    rendered.get("portal", {}).get("parsed", 0) > result["portal"]["parsed"])
            else:
                better = dated(rendered) or len(rendered["evidence"])>len(result["evidence"])
            links=list(dict.fromkeys(rendered["links"]+result["links"]))[:8]
            if better or (rendered["status"]=="restricted" and not result["evidence"]): result=rendered
            result["links"]=links
        elif rendered: result=rendered
    if result:
        return result
    return {"url":url,"checked_at":now(),"status":"access_error","error":errors[-1]["error"],
            "http_status":next((e["http_status"] for e in errors if e["http_status"] is not None),None),
            "attempt_errors":errors,"evidence":[],"signals":[],"links":[]}

def read_programs(html, now):
    """Count all cards before filtering. Never infer an empty list from a failed parse."""
    p=Page(); p.feed(html)
    text=norm(" ".join(p.visible).replace("\u200b", "").replace("\ufeff", ""))
    rows=programs(text)
    total=re.search(r"총\s*([\d,]+)\s*건",text)
    expected=int(total[1].replace(",","")) if total else None
    empty=expected==0 and not rows and "검색 결과가 존재하지 않습니다" in text
    verified=empty or bool(rows and len(rows)==expected)
    out=[]
    for x in active_it(rows,now.date()):
        text=f'{x["title"]} / {x["type"]} / {x["region"]} / {x["seats"]}명'
        value="upcoming" if x["start"]>now.date().isoformat() else "closes_today" if x["end"]==now.date().isoformat() else "open"
        out.append({"state":value,"reason":None,"start":x["start"],"end":x["end"],"end_time":None,"text":text,"context":[text]})
    return out, {"total":expected, "parsed":len(rows), "active_it":len(out), "verified":verified}

def program_signals(html, now):
    return read_programs(html, now)[0]

def collect(source, getter=fetch, browser=None, follow=4):
    if source.get("adapter")=="cj_careers": return collect_cj(source,dt.datetime.now(KST))
    pages=[]; visited=set(); roles=source.get("url_roles",{}); follow=source.get("follow",follow)
    today=dt.datetime.now(KST).date()
    queue=[(expand(u,today),roles.get(u,"primary"),True) for u in source["urls"]]; extra=0
    while queue:
        url,role,seed=queue.pop(0)
        if url in visited: continue
        visited.add(url)
        # A direct socket probe need not use the same network path as HTTPS.
        result=visit(url,getter,browser)
        result["role"]=role; result["seed"]=seed; pages.append(result)
        # Policy/identity and secondary announcements do not crawl unrelated content.
        if role not in {"primary","operator_fallback"}: continue
        for link in result["links"]:
            if extra<follow and link not in visited and not any(u==link for u,*_ in queue):
                queue.append((link,role,False)); extra+=1
    primary=[p for p in pages if p["role"]=="primary"]
    seeds=[p for p in primary if p["seed"]]
    live=[{**s,"url":p["url"],"role":p["role"]} for p in pages if p["role"] in {"primary","operator_fallback","secondary_notice"}
          for s in p["signals"] if s["state"] in LIVE]
    fallback=[p for p in pages if p["role"] in {"operator_fallback","secondary_notice"}]
    # The homepage can answer even when the actual listing is missing.
    listings=[p for p in seeds if is_portal_list(p["url"])]
    return {"source":source["id"],"kind":source["kind"],"coverage":"partial",
            "primary_status":"evidence" if any(p["status"]=="evidence" for p in (listings or primary)) else "unverified",
            # Seeds decide source health; a followed link failing is recorded separately.
            "primary_gaps":[p["url"] for p in seeds if p["status"]!="evidence"],
            "followed_gaps":[p["url"] for p in primary if not p["seed"] and p["status"]!="evidence"],
            "live_signals":live,
            "closed_signals":sum(s["state"]=="closed" for p in pages for s in p["signals"]),
            "fallback_evidence":sum(len(p["evidence"]) for p in fallback),
            "reason":source.get("note","bounded link discovery; full listing, eligibility and application state require verification"),
            "pages":pages}

def render(url):
    from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
    with sync_playwright() as p:
        browser=p.chromium.launch()
        try:
            page=browser.new_page()
            response=page.goto(url,wait_until="domcontentloaded",timeout=20000)
            if response is None: raise ValueError("missing browser response")
            if response.status >= 400: raise urllib.error.HTTPError(url,response.status,"browser HTTP error",None,None)
            if site(page.url)!=site(url):
                raise ValueError("redirect to different host")
            try: page.wait_for_load_state("networkidle",timeout=8000)
            except PlaywrightTimeout: pass  # Long-polling pages never go idle; use what rendered.
            page.wait_for_timeout(1000)
            return page.content()
        finally: browser.close()

def describe_gap(result, url):
    page=next(p for p in result["pages"] if p["url"]==url)
    return f'{page["status"]} {page.get("http_status") or page.get("error") or ""}'.strip()

def summary(results):
    """Markdown for the Actions run page; excerpts are already contact-redacted."""
    cell=lambda s: str(s).replace("|","\\|").replace("<","&lt;").replace("\n"," ")
    lines=["### 수집 상태","","| 출처 | 공식 확인 | 진행·예정 신호 | 마감 신호 | 미확인 URL |","|---|---|---|---|---|"]
    for r in results:
        gaps="<br>".join(f'{cell(u)} ({cell(describe_gap(r,u))})' for u in r["primary_gaps"]) or "-"
        lines.append(f'| {r["source"]} | {r["primary_status"]} | {len(r["live_signals"])} | {r["closed_signals"]} | {gaps} |')
    for r in results:
        if r.get("listing"):
            n=r["listing"]; lines+=["",f'{r["source"]}: 전체 {n["total"]}건 중 {n["read"]}건 확인, 신입·인턴 가능 {n["entry_level"]}건, 그중 기술 직무 {n["matched"]}건',"","<details><summary>기술 직무로 보지 않은 신입·인턴 공고</summary>","",*[f"- {cell(t)}" for t in n["other_entry"]],"","</details>"]
        for page in r["pages"]:
            if not is_portal_list(page["url"]):
                continue
            n=page.get("portal")
            if not n:
                lines+=["",f'{r["source"]}: 목록 미확인 ({cell(describe_gap(r,page["url"]))})']
            else:
                count=n["total"] if n["total"] is not None else "미확인"
                check="목록 확인" if n["verified"] else "목록 미확인"
                matched=f'{n["active_it"]}건' if n["verified"] else "미확인"
                lines+=["",f'{r["source"]}: {check} · 표시 {count}건 / 읽음 {n["parsed"]}건 / 마감 전·당일 IT {matched} (해당 조회 범위 기준)']
            lines+=["운영기관 공고는 별도 확인합니다. 포털 미확인이나 IT 분류 0건만으로 개발 일경험 모집이 없다고 판단하지 마세요."]
    lines+=["","### 검토할 모집 신호 (자격·마감은 원문 확인 필요)",""]
    live=[(r["source"],s) for r in results for s in r["live_signals"]]
    lines+=[f'- **{src}** `{s["state"]}` {s["start"] or "?"} ~ {s["end"] or "?"}: {cell((s["context"] or [s["text"]])[0][:160])}{" ("+s["reason"]+")" if s["reason"] else ""} — {s["url"]}' for src,s in live] or ["없음 (미확인 URL이 있으면 모집이 없다는 뜻이 아님)"]
    return "\n".join(lines)+"\n"

def exit_code(results, strict=False):
    """0 completed, 1 no official source answered, 2 gaps exist (only with --strict)."""
    if all(r["primary_status"]!="evidence" for r in results): return 1
    return 2 if strict and any(r["primary_gaps"] for r in results) else 0

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--group",choices=["bootcamp","semiconductor","experience","career","all"],default="all")
    ap.add_argument("--source",default="")
    ap.add_argument("--report",required=True)
    ap.add_argument("--browser",action="store_true")
    ap.add_argument("--strict",action="store_true",help="exit 2 when any official seed URL is unverified")
    args=ap.parse_args()
    sources=[s for s in json.loads(SOURCES.read_text(encoding="utf-8")) if (args.group=="all" or s["kind"]==args.group) and (not args.source or s["id"]==args.source)]
    if not sources: ap.error("unknown source/group")
    started=now()
    # Source failures independent. Report written incrementally after each source.
    path=Path(args.report); path.parent.mkdir(parents=True,exist_ok=True)
    results=[]
    def checkpoint():
        report={"schema":2,"started_at":started,"updated_at":now(),"expected_sources":[s["id"] for s in sources],
                "coverage":"partial","results":results}
        tmp=path.with_suffix(".tmp"); tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8"); tmp.replace(path)
    checkpoint()
    for source in sources:
        result=collect(source,browser=render if args.browser else None)
        results.append(result); checkpoint()
        print(json.dumps({"source":source["id"],"pages":len(result["pages"]),"evidence":sum(len(p["evidence"]) for p in result["pages"]),"errors":sum(p["status"]=="access_error" for p in result["pages"]),"live":len(result["live_signals"]),"coverage":"partial"},ensure_ascii=False),flush=True)
        if os.environ.get("GITHUB_ACTIONS")=="true":
            for url in result["primary_gaps"]:
                print(f'::warning title={source["id"]} unverified::{describe_gap(result,url)} {url}'.replace("%","%25"),flush=True)
    text=summary(results); print(text,flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as f: f.write(text)
    # Exit 0 means the run completed; coverage stays "partial" in every report.
    return exit_code(results,args.strict)
if __name__=="__main__": raise SystemExit(main())
