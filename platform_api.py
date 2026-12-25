"""Approved source APIs. Never log request URLs (query credentials)."""
import datetime as dt
import json, os, re
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
from collector import KST, norm
import rocketpunch_api
from platform_sources import TECH_WORDS

SARAMIN_API="https://oapi.saramin.co.kr/job-search"
WORK24_API="https://www.work24.go.kr/cm/openApi/call/wk/callOpenApiSvcInfo210L01.do"
class ProviderError(RuntimeError): pass

def read(url, params, accept):
    with urlopen(Request(url+"?"+urlencode(params),headers={"Accept":accept,"User-Agent":"CareerMonitor/1.0"}),timeout=20) as r:
        return r.read(5_000_000)

def name(x):
    return norm(str(x.get("name",""))) if isinstance(x,dict) else norm(str(x or ""))

def safe_url(value, hosts):
    p=urlsplit(value or "")
    if p.hostname not in hosts or p.scheme not in ("http","https"):return ""
    return urlunsplit(("https",p.netloc,p.path,p.query,""))

def saramin_page(data):
    if not isinstance(data,dict) or not isinstance(data.get("jobs"),dict):raise ProviderError("Saramin API response invalid or not authorized")
    j=data["jobs"]
    if not isinstance(j.get("job",[]),list):raise ProviderError("Unexpected job array")
    return j["job"] if "job" in j else [],int(j.get("total",0))

def saramin_queries(src,args):
    key=os.getenv("SARAMIN_API_KEY")
    if not key:return None
    # Today/tomorrow first, then all open roles. No use of undocumented filters.
    out={};errors=[];attempts=0;success=0
    for day in ("today","tomorrow",None):
        for word in TECH_WORDS[:args.max_queries]:
            if getattr(args,"stop",lambda:False)():
                errors.append("시간 예산으로 나머지 API 검색 미조회");return out,errors,attempts,success
            for page in range(args.max_pages):
                params={"access-key":key,"keywords":("장애인 " if src["disability"] else "")+word,"start":page,"count":100,"sort":"da","fields":"posting-date,expiration-date"}
                if day:params["deadline"]=day
                attempts+=1
                try:
                    items,total=saramin_page(json.loads(read(SARAMIN_API,params,"application/json")))
                except Exception as e:
                    errors.append("사람인 API "+type(e).__name__+(" HTTP "+str(e.code) if hasattr(e,"code") else ""))
                    return out,errors,attempts,success
                success+=1
                for item in items:
                    if str(item.get("active"))!="1":continue
                    u=safe_url(item.get("url"),src["hosts"])
                    title=name(item.get("position",{}).get("title"))
                    if u and title:out[u]=title
                if (page+1)*100>=total:break
            # Prevent aggressive request loops; configured max_queries/pages bound use.
    return out,errors,attempts,success

def work24_page(raw):
    root=ET.fromstring(raw)
    if root.tag!="wantedRoot" or root.findtext("total") is None:raise ProviderError("Work24 API response invalid or not authorized")
    return root.findall("wanted"),int(root.findtext("total"))

def work24_queries(src,args):
    key=os.getenv("WORK24_API_KEY")
    if not key:return None
    out={};errors=[];attempts=0;success=0
    for word in TECH_WORDS[:args.max_queries]:
        if getattr(args,"stop",lambda:False)():
            errors.append("시간 예산으로 나머지 API 검색 미조회");return out,errors,attempts,success
        for pref in ("D","Y"):
            for page in range(1,args.max_pages+1):
                attempts+=1
                params={"authKey":key,"callTp":"L","returnType":"XML","startPage":page,"display":100,"keyword":word,"pref":pref}
                try:items,total=work24_page(read(WORK24_API,params,"application/xml"))
                except Exception as e:
                    errors.append("고용24 API "+type(e).__name__+(" HTTP "+str(e.code) if hasattr(e,"code") else ""))
                    return out,errors,attempts,success
                success+=1
                for item in items:
                    u=safe_url(item.findtext("wantedInfoUrl"),src["hosts"])
                    title=norm(item.findtext("title") or "")
                    if u and title:out[u]=title
                if page*100>=total:break
    return out,errors,attempts,success

def discover_api(src,args):
    if src["key"]=="rocketpunch":return rocketpunch_api.queries(args)
    if src["key"]=="saramin":return saramin_queries(src,args)
    if src["key"]=="work24":return work24_queries(src,args)
    return None
