import json,urllib.request
from playwright.sync_api import sync_playwright
H={}
with sync_playwright() as p, p.chromium.launch() as b:
    page=b.new_page(); page.on("request",lambda r:H.update({r.url:r.headers}) if "position/v1/jobflex" in r.url and r.method=="POST" else None)
    page.goto("https://smileshark.recruiter.co.kr/career/job",wait_until="domcontentloaded",timeout=30000); page.wait_for_timeout(4000)
print("=====HEADERS",json.dumps(H)[:1500])
body=json.dumps({"pageableRq":{"page":1,"size":50,"sort":["CREATED_DATE_TIME"]},"filter":{"keyword":"","tagSnList":[],"jobGroupSnList":[],"careerTypeList":[],"regionSnList":[],"submissionStatusList":[],"openStatusList":[],"resumeLanguageTypeList":[]}}).encode()
base={"User-Agent":"CareerMonitor/1.0 (public job links; low frequency)","Accept":"application/json"}
for name,extra in (("plain",{}),("origin",{"Origin":"https://smileshark.recruiter.co.kr","Referer":"https://smileshark.recruiter.co.kr/"}),("prefix",{"prefix":"smileshark.recruiter.co.kr"})):
    for u,d in (("https://api-recruiter.recruiter.co.kr/position/v1/jobflex",body),("https://api-recruiter.recruiter.co.kr/position/v2/jobflex/133255",None)):
        try:
            with urllib.request.urlopen(urllib.request.Request(u,data=d,headers={**base,**extra,**({"Content-Type":"application/json"} if d else {})}),timeout=20) as r: j=json.loads(r.read()); print("=====",name,u[-16:],r.status,json.dumps({k:(v if k not in("jobDescription","list") else len(v)) for k,v in j.items()},ensure_ascii=False)[:1300])
        except Exception as e: print("=====",name,u[-16:],type(e).__name__,getattr(e,"code",""))
