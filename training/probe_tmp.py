import re,socket,ssl,time,urllib.request
def stage(host):
    t=time.time()
    try: ips=sorted({a[4][0] for a in socket.getaddrinfo(host,443,socket.AF_INET)}); print(host,"dns",ips,flush=True)
    except Exception as e: return print(host,"dns FAIL",e,flush=True)
    for n in range(2):
        t=time.time()
        try: s=socket.create_connection((ips[0],443),30)
        except Exception as e: print(host,"tcp FAIL",repr(e),round(time.time()-t,1),flush=True); continue
        print(host,"tcp ok",round(time.time()-t,2),flush=True); t=time.time()
        try:
            s.settimeout(30); w=ssl.create_default_context().wrap_socket(s,server_hostname=host); print(host,"tls ok",w.version(),round(time.time()-t,2),flush=True)
        except Exception as e: print(host,"tls FAIL",repr(e),round(time.time()-t,1),flush=True)
for h in ["yw.work24.go.kr","www.work24.go.kr","m.work24.go.kr","recruit.cj.net"]: stage(h)
def get(u,t=75):
    a=time.time()
    try:
        r=urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"TrainingMonitor/1.0 (public recruitment notices)"}),timeout=t); b=r.read(3000000).decode("utf-8","replace")
        print("GET",u,r.status,len(b),round(time.time()-a,1),flush=True); return b
    except Exception as e: print("GET FAIL",u,repr(e),dict(getattr(e,"headers",None) or {}),round(time.time()-a,1),flush=True); return ""
b=get("https://yw.work24.go.kr/d/a/selectWkexPrgmList.do"); print(b[:300])
i=b.find("모집기간"); print(b[max(0,i-2500):i+800])
for u in ["https://recruit.cj.net/recruit/ko/recruit/recruit/list.fo","https://www.cjolivenetworks.co.kr/recruit/job_notice","https://recruit.cj.net/robots.txt","https://yw.work24.go.kr/robots.txt"]:
    b=get(u)
    if "robots" in u: print(b[:500]); continue
    b=re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>","",b); 
    for m in list(re.finditer(r"zz_jo_num|goDetail|fn_\w*[dD]etail",b))[:3]: print("----",b[max(0,m.start()-400):m.start()+900])
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    br=p.chromium.launch()
    for u in ["https://recruit.cj.net/recruit/ko/recruit/recruit/list.fo","https://www.cjolivenetworks.co.kr/recruit/job_notice","https://yw.work24.go.kr/d/a/selectWkexPrgmList.do"]:
        pg=br.new_page()
        pg.on("request",lambda q: q.resource_type in("xhr","fetch") and print("XHR",q.method,q.url[:200],(q.post_data or "")[:300]))
        try:
            r=pg.goto(u,wait_until="domcontentloaded",timeout=75000); pg.wait_for_timeout(5000); print("PAGE",u,r.status,pg.url)
            print(pg.locator("body").inner_text()[:2500])
            print(pg.evaluate("()=>[...document.querySelectorAll('a')].filter(a=>/zz_jo_num|detail/i.test(a.outerHTML)).slice(0,6).map(a=>a.outerHTML.slice(0,900)).join('\\n@@\\n')"))
        except Exception as e: print("PAGE FAIL",u,str(e)[:300])
        pg.close()
