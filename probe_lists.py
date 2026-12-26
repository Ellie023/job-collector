import json
from playwright.sync_api import sync_playwright
SITES=["https://career.megazone.com/job_posting","https://bespinglobalrecruit.ninehire.site/career","https://smileshark.recruiter.co.kr/"]
with sync_playwright() as p, p.chromium.launch() as b:
    for site in SITES:
        page=b.new_page(); calls=[]
        def seen(r):
            if r.request.resource_type in("xhr","fetch"):
                try: body=r.text()[:900]
                except Exception as e: body=type(e).__name__
                calls.append((r.status,r.request.method,r.url[:400],(r.request.post_data or "")[:400],body))
        page.on("response",seen)
        r=page.goto(site,wait_until="domcontentloaded",timeout=30000); page.wait_for_timeout(5000)
        print("=====",site,r.status,page.url)
        links=lambda:sorted(set(page.locator("a[href]").evaluate_all("e=>e.map(x=>x.getAttribute('href')+' :: '+(x.innerText||'').replace(/\\s+/g,' ').slice(0,60))")))
        L=links(); print(len(L)); [print("  a",x) for x in L[:40]]
        for c in calls: print("  xhr",json.dumps(c,ensure_ascii=False))
        print("  pager",page.evaluate("()=>{const e=[...document.querySelectorAll('button,a,li,div,span')].filter(x=>/^(2|16|5)$/.test((x.innerText||'').trim())).slice(-3);return e.map(x=>x.parentElement.parentElement.outerHTML.slice(0,1500))}"))
        calls.clear()
        try:
            page.get_by_text("2",exact=True).last.click(timeout=4000); page.wait_for_timeout(3000)
            print("  after click",page.url); N=links(); print("  new",[x for x in N if x not in L][:12])
            for c in calls: print("  xhr2",json.dumps(c,ensure_ascii=False))
        except Exception as e: print("  click",type(e).__name__)
        page.close()
