"""Public training/work-experience evidence collector. No private Page credentials."""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, re, time, urllib.request, urllib.parse
from pathlib import Path
from html.parser import HTMLParser
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

SOURCES = Path(__file__).with_name("sources.json")
KST = ZoneInfo("Asia/Seoul")
DATE = re.compile(r"(?:20\d{2}[.년/-]\s*)?\d{1,2}[.월/-]\s*\d{1,2}(?:일)?|20\d{2}년\s*\d{1,2}월")
RECRUIT = re.compile(r"모집|접수|신청|지원\s*일정|교육\s*일정|선발|마감|recruit|apply",re.I)
TOPIC = re.compile(r"백엔드|서버|클라우드|인프라|DevOps|SW|소프트웨어|AI|데이터|개발|보안|반도체|교육|부트캠프|일경험|인턴|프로젝트",re.I)
DETAIL = re.compile(r"모집|교육과정|교육 일정|신청|공지|채용|bootcamp|recruit|course|notice|program|dreamverse|apply",re.I)
CONTACT = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|(?<!\d)0\d{1,2}[- )]+\d{3,4}[- ]+\d{4}")
BLOCKS = {"p","li","tr","article","section","div","h1","h2","h3","h4","a","dt","dd"}
SKIP = {"script","style","noscript","header","footer","nav"}
def norm(s): return re.sub(r"\s+"," ",s).strip()
def public_text(s): return CONTACT.sub("[contact omitted]", norm(s))
def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def now(): return dt.datetime.now(KST).isoformat(timespec="seconds")

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]; self.skip=0; self.links=[]; self.texts=[]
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
            for obj in self.stack:
                if sum(map(len,obj[2]))<2500: obj[2].append(data)

def extract(html, url):
    p=Page(); p.feed(html)
    evidence=[]
    for s in p.texts:
        if len(s)>=12 and RECRUIT.search(s) and (DATE.search(s) or TOPIC.search(s)) and s not in evidence:
            evidence.append(s)
    # Smaller, scoped evidence first; no whole-page status or inferred eligibility.
    evidence.sort(key=lambda s:(not bool(DATE.search(s)),len(s)))
    evidence=evidence[:35]
    host=urllib.parse.urlsplit(url).hostname
    links=[]
    for href,label in p.links:
        u=urllib.parse.urljoin(url,href)
        pu=urllib.parse.urlsplit(u)
        if pu.scheme=="https" and pu.hostname==host and not pu.username and not pu.password and DETAIL.search(label):
            u=urllib.parse.urldefrag(u)[0]
            if u!=url and u not in links: links.append(u)
    return evidence,links[:8]

def fetch(url, timeout=15):
    req=urllib.request.Request(url,headers={"User-Agent":"TrainingMonitor/1.0 (public recruitment notices)","Accept":"text/html"})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        final=r.geturl()
        if urllib.parse.urlsplit(final).hostname!=urllib.parse.urlsplit(url).hostname:
            raise ValueError("redirect to different host; review official destination")
        if "html" not in r.headers.get("Content-Type","").lower(): raise ValueError("non-HTML source")
        raw=r.read(2_000_001)
        if len(raw)>2_000_000: raise ValueError("response exceeded size limit")
        return raw.decode(r.headers.get_content_charset() or "utf-8",errors="replace")

def visit(url, getter=fetch, browser=None):
    try:
        html=getter(url); evidence,links=extract(html,url)
        if not evidence and browser:
            html=browser(url); evidence,links=extract(html,url)
        # Evidence is not a verified open recruitment; preserve raw date/status language.
        return {"url":url,"checked_at":now(),"status":"evidence" if evidence else "partial",
                "evidence":evidence,"fingerprint":digest(json.dumps(evidence,ensure_ascii=False)),"links":links}
    except Exception as exc:
        if browser:
            try:
                html=browser(url); evidence,links=extract(html,url)
                return {"url":url,"checked_at":now(),"status":"evidence" if evidence else "partial","evidence":evidence,"fingerprint":digest(json.dumps(evidence,ensure_ascii=False)),"links":links}
            except Exception: pass
        return {"url":url,"checked_at":now(),"status":"access_error","error":type(exc).__name__,"http_status":getattr(exc,"code",None),"evidence":[],"links":[]}

def collect(source, getter=fetch, browser=None, follow=4):
    pages=[]; visited=set(); queue=list(source["urls"]); extra=0
    while queue:
        url=queue.pop(0)
        if url in visited: continue
        visited.add(url); result=visit(url,getter,browser); pages.append(result)
        for link in result["links"]:
            if extra<follow and link not in visited and link not in queue:
                queue.append(link); extra+=1
    return {"source":source["id"],"kind":source["kind"],"coverage":"partial",
            "reason":source.get("note","bounded link discovery; full listing, eligibility and application state require verification"),
            "pages":pages}

def render(url):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser=p.chromium.launch()
        try:
            page=browser.new_page()
            page.goto(url,wait_until="domcontentloaded",timeout=20000)
            if urllib.parse.urlsplit(page.url).hostname!=urllib.parse.urlsplit(url).hostname:
                raise ValueError("redirect to different host")
            page.wait_for_timeout(1200)
            return page.content()
        finally: browser.close()

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--group",choices=["bootcamp","semiconductor","experience","all"],default="all")
    ap.add_argument("--source",default="")
    ap.add_argument("--report",required=True)
    ap.add_argument("--browser",action="store_true")
    args=ap.parse_args()
    sources=[s for s in json.loads(SOURCES.read_text()) if (args.group=="all" or s["kind"]==args.group) and (not args.source or s["id"]==args.source)]
    if not sources: ap.error("unknown source/group")
    started=now()
    # Source failures independent. Report written incrementally after each source.
    path=Path(args.report); path.parent.mkdir(parents=True,exist_ok=True)
    results=[]
    def checkpoint():
        report={"schema":1,"started_at":started,"updated_at":now(),"expected_sources":[s["id"] for s in sources],
                "coverage":"partial","results":results}
        tmp=path.with_suffix(".tmp"); tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8"); tmp.replace(path)
    checkpoint()
    for source in sources:
        result=collect(source,browser=render if args.browser else None)
        results.append(result); checkpoint()
        print(json.dumps({"source":source["id"],"pages":len(result["pages"]),"evidence":sum(len(p["evidence"]) for p in result["pages"]),"errors":sum(p["status"]=="access_error" for p in result["pages"]),"coverage":"partial"},ensure_ascii=False),flush=True)
    # No verified exhaustive coverage is asserted by the pilot.
    return 2
if __name__=="__main__": raise SystemExit(main())
