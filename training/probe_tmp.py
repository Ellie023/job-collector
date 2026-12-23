import json,re,urllib.request,urllib.parse
UA={"User-Agent":"TrainingMonitor/1.0 (public recruitment notices)"}
def get(u,data=None,h={}):
    try:
        r=urllib.request.urlopen(urllib.request.Request(u,data=data,headers={**UA,**h}),timeout=30); b=r.read(4000000).decode("utf-8","replace"); print("\nGET",u[:160],r.status,r.headers.get("Content-Type"),len(b),flush=True); return b
    except Exception as e: print("\nFAIL",u[:160],repr(e),flush=True); return ""
B="https://recruit.cj.net/recruit/ko/recruit/recruit/"
def q(**k): return json.dumps({"pageVal":"1","pageIndex":"10","orderDesc":"1","sch_title":"","arrGubun":"","arrRecBu":"","arrRecJob":"","arrRecArea":"","schArea":"N",**k}).encode()
for k in [{},{"pageIndex":"200"},{"pageVal":"2"}]:
    b=get(B+"searchNewGonggoList.fo",q(**k),{"Content-Type":"application/json"}); print(k,b[:1800] if not k else b[:300]); print("cards",b.count("goNewDetail"),b.count("zz_jo_num"),b.count("ZZ_JO"))
b=get(B+"list.fo")
for pat in ["function goNewDetail","searchNewGonggoList","arrGubun"]:
    for m in list(re.finditer(pat,b))[:2]: print("----",pat,b[max(0,m.start()-200):m.start()+1100])
i=b.find("채용구분"); print(re.sub(r"\s+"," ",b[i:i+1500]))
t=re.sub(r"<script[\s\S]*?</script>","",get(B+"bestDetail.fo?zz_jo_num=J20261222040710")); print(re.sub(r"\s+"," ",re.sub("<[^>]+>"," ",t))[:1500])
for u in ["https://www.work24.go.kr/cm/main.do","https://www.work24.go.kr/cm/f/c/0100/selectUnifySearch.do?topQuery="+urllib.parse.quote("일경험 IT 인턴형"),"https://m.work24.go.kr/cm/main.do"]:
    b=get(u); 
    for m in list(re.finditer("일경험",b))[:12]: print("  *",re.sub(r"\s+"," ",b[max(0,m.start()-160):m.start()+120]))
