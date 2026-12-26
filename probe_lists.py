import json,urllib.request,re,collections
from playwright.sync_api import sync_playwright
UA={"User-Agent":"CareerMonitor/1.0 (public job links; low frequency)","Accept":"application/json"}
def get(u):
    with urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=20) as r: return r.read().decode()
for base,cid in (("https://career.megazone.com","f3b6f7b0-94a2-11ec-990c-a70e6ab23542"),("https://bespinglobalrecruit.ninehire.site","88c2a790-ac89-11ef-a560-bf5ce29a44e4")):
    allr=[];page=1
    while True:
        try: d=json.loads(get(f"{base}/_backend/identity-access/homepage/recruitments?companyId={cid}&page={page}&countPerPage=10&order=created_at_desc"))
        except Exception as e: print("ERR",page,type(e).__name__,getattr(e,"code","")); break
        allr+=d["results"]
        if not d["results"] or len(allr)>=d["count"]: break
        page+=1
    print("=====",base,"count",d["count"],"got",len(allr),"pages",page,"unique",len({x["addressKey"] for x in allr}))
    print("keys",sorted(allr[0])); print("FULL",json.dumps(allr[0],ensure_ascii=False)[:2500])
    c=collections.Counter
    for f in (lambda x:json.dumps(x.get("career"),sort_keys=True)[:60],lambda x:x.get("status"),lambda x:str((x.get("reception") or {}).get("canSubmit")),lambda x:x.get("deadlineType"),lambda x:str(x.get("jobPostingIsActive")),lambda x:json.dumps(x.get("affiliation"),ensure_ascii=False)[:120]): print("  ",c(map(f,allr)).most_common(9))
    for x in allr:
        if (x.get("career") or {}).get("type")!="experienced": print("  J",x["addressKey"],x["externalTitle"],x.get("career"),x["employmentType"],x["endAt"])
    k=next((x for x in allr if (x.get("career") or {}).get("type")!="experienced"),allr[0])["addressKey"]
    h=get(f"{base}/job_posting/{k}"); t=re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>"," ",h,flags=re.S); print("  DETAIL static",len(h),re.sub(r"\s+"," ",t)[:600],"| ldjson","ld+json" in h)
with sync_playwright() as p, p.chromium.launch() as b:
    for u in ("https://smileshark.recruiter.co.kr/career/job","https://smileshark.recruiter.co.kr/career/jobs/133255"):
        page=b.new_page(); calls=[]
        def seen(r):
            if "api-recruiter" in r.url and r.request.resource_type in("xhr","fetch"):
                try: calls.append((r.status,r.request.method,r.url,(r.request.post_data or "")[:500],r.text()[:1800]))
                except Exception: pass
        page.on("response",seen); page.goto(u,wait_until="domcontentloaded",timeout=30000); page.wait_for_timeout(5000)
        print("=====",u); [print("  xhr",json.dumps(c,ensure_ascii=False)) for c in calls if re.search("position|job",c[2])]
        print("  text",re.sub(r"\s+"," ",page.inner_text("body"))[:1500]); print("  links",[x for x in page.locator("a[href]").evaluate_all("e=>e.map(x=>x.getAttribute('href'))") if "/jobs/" in x])
        try: s=get(u); print("  static",len(s),re.sub(r"\s+"," ",re.sub(r"<script.*?</script>|<[^>]+>"," ",s,flags=re.S))[:300])
        except Exception as e: print("  static",type(e).__name__)
        page.close()
