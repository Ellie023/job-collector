import json,urllib.request,urllib.error
from playwright.sync_api import sync_playwright
B="https://www.samsungcareers.com"
def show(k,v): print("PROBE",k,json.dumps(v,ensure_ascii=False)[:6000],flush=True)
for path in ("/robots.txt","/hr/"):
    try:
        with urllib.request.urlopen(urllib.request.Request(B+path,headers={"User-Agent":"Mozilla/5.0 CareerMonitor/1.0","Accept":"text/html"}),timeout=20) as r: show("plain "+path,[r.status,r.read(1500).decode("utf-8","replace")])
    except urllib.error.HTTPError as e: show("plain "+path,[e.code,e.read(300).decode("utf-8","replace")])
    except Exception as e: show("plain "+path,type(e).__name__)
with sync_playwright() as p:
    b=p.chromium.launch(); page=b.new_page()
    def note(r):
        if r.request.resource_type in ("xhr","fetch","document"):
            try: t=r.text()
            except Exception: t=""
            show("net",[r.request.method,r.status,r.url[:300],(r.request.post_data or "")[:400],r.headers.get("content-type"),t[:1800] if r.request.resource_type!="document" else len(t)])
    page.on("response",note)
    try:
        page.goto(B+"/hr/",wait_until="domcontentloaded",timeout=30000); page.wait_for_timeout(7000)
        show("url",page.url); show("text",page.inner_text("body")[:3500])
        show("links",page.evaluate("()=>[...document.querySelectorAll('a,[onclick]')].map(e=>[e.getAttribute('href'),(e.getAttribute('onclick')||'').slice(0,90),(e.innerText||'').trim().slice(0,70)]).filter(x=>/no=|\\d{3,}|삼성/.test(x.join(' '))).slice(0,60)"))
    except Exception as e: show("browser",repr(e)[:400])
    b.close()
