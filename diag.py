import base64,json,re,sys,time,zlib
from collections import Counter
from types import SimpleNamespace
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import padding
import platform_collector as pc
from platform_sources import sources
name=sys.argv[1]; src=next(s for s in sources() if s["name"]==name)
start=time.monotonic()
args=SimpleNamespace(browser=False,max_pages=2,max_queries=38,max_details=0,detail_url=None,time_budget=720,started=start,write=False)
items,errs,att,ok=pc.discover(src,args)
print("links",len(items),"lists",ok,"/",att,"errors",len(errs),flush=True)
out=[];n=Counter()
for url,label in dict(items).items():
    if time.monotonic()-start>690: break
    try:
        page,_=pc.fetch_page(url); row,why=pc.classify_detail(src,url,label,page)
    except Exception as e: n["예외 "+type(e).__name__]+=1; continue
    why="통과" if row else why; n[why]+=1
    body=pc.norm(" ".join(page.body)); job=next(pc.structured(page.jsonld),{})
    snip=[body[max(0,m.start()-50):m.end()+60] for m in re.finditer("장애",body)][:6]
    out.append(dict(u=url,l=label[:120],why=why,h1=page.h1[:2],t=page.meta.get("og:title") or page.meta.get("title",""),jt=job.get("title"),exp=str(job.get("experienceRequirements"))[:120],jd=len(str(job.get("description") or "")),snip=snip,co=str((job.get("hiringOrganization") or {}).get("name") if isinstance(job.get("hiringOrganization"),dict) else ""),n=len(body),b=body[-5200:] if src["key"] in ("work24","kead") else body[:5000]))
    time.sleep(.2)
print("REASONS",json.dumps(dict(n.most_common()),ensure_ascii=False),flush=True)
key=Fernet.generate_key(); pub=serialization.load_pem_public_key(open("diag_pub.pem","rb").read())
wrapped=pub.encrypt(key,padding.OAEP(padding.MGF1(hashes.SHA256()),hashes.SHA256(),None))
blob=base64.b64encode(wrapped).decode()+"."+Fernet(key).encrypt(zlib.compress(json.dumps(out,ensure_ascii=False).encode(),9)).decode()
for i in range(0,len(blob),4000): print("BLOB",blob[i:i+4000])
