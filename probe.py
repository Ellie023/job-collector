import json,urllib.request,urllib.error
from playwright.sync_api import sync_playwright
B="https://careers.nhn.com"
def show(k,v): print("PROBE",k,json.dumps(v,ensure_ascii=False)[:7000],flush=True)
for path in ("/robots.txt","/recruits"):
    try:
        with urllib.request.urlopen(urllib.request.Request(B+path,headers={"User-Agent":"CareerMonitor/1.0 (public job links; low frequency)","Accept":"text/html"}),timeout=20) as r: show("plain "+path,[r.status,r.geturl(),r.read(1500).decode("utf-8","replace")])
    except urllib.error.HTTPError as e: show("plain "+path,[e.code,e.read(300).decode("utf-8","replace")])
    except Exception as e: show("plain "+path,repr(e)[:200])
with sync_playwright() as p:
    b=p.chromium.launch(); page=b.new_page()
    def note(r):
        if r.request.resource_type in ("xhr","fetch","document") and "nhn" in r.url:
            try: t=r.text()
            except Exception: t=""
            show("net",[r.request.method,r.status,r.url[:400],(r.request.post_data or "")[:500],r.headers.get("content-type"),t[:4500] if r.request.resource_type!="document" else len(t)])
    page.on("response",note)
    try:
        page.goto(B+"/recruits",wait_until="domcontentloaded",timeout=30000); page.wait_for_timeout(8000)
        show("url",page.url); show("text",page.inner_text("body")[:3500])
        show("links",page.evaluate("()=>[...document.querySelectorAll('a[href]')].map(e=>[e.getAttribute('href'),(e.innerText||'').trim().slice(0,120)]).slice(0,60)"))
    except Exception as e: show("browser",repr(e)[:400])
    b.close()
