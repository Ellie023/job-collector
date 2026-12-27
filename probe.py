import json,urllib.request
B="https://careers.nhn.com"
def show(k,v): print("PROBE",k,json.dumps(v,ensure_ascii=False)[:6500],flush=True)
def get(path):
    import time
    for n in range(4):
        t=time.time()
        try: return once(path)
        except Exception as e:
            show("try",[n,path,repr(e)[:120],round(time.time()-t,1)]); time.sleep(5)
    raise RuntimeError("gave up")
def once(path):
    with urllib.request.urlopen(urllib.request.Request(B+path,headers={"User-Agent":"CareerMonitor/1.0 (public job links; low frequency)","Accept":"application/json"}),timeout=20) as r: return json.loads(r.read())
allj=[]
for p in range(4):
    try: d=get(f"/v1/job-postings?intensive-recruiting=&page={p}&size=30")
    except Exception as e: show("list",repr(e)); break
    show("page",[p,len(d["result"]),d.get("totalCount")]); allj+=d["result"]
    if not d["result"]: break
for j in allj:
    if j["corporation"]["name"] in("NHN Cloud","NHN Enterprise"): show("job",[j["id"],j["corporation"]["name"],j["name"],j["careerType"]["name"],j["employeeType"]["name"],j["postingEndDatetime"],j["finishYn"],j["postingYn"],[s["name"] for s in j["jobSeries"]]])
j=next(j for j in allj if j["corporation"]["name"]=="NHN Cloud" and "SOC" in j["name"])
for path in (f"/v1/job-postings/{j['id']}",):
    try: show("detail",get(path))
    except Exception as e: show("detail",repr(e))
