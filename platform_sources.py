"""Public listing entrypoints. Bounded queries, never claim complete coverage."""
from urllib.parse import urlencode, urlsplit
from pathlib import Path
import json, re
TECH_WORDS = ("백엔드","서버","클라우드","인프라","DevOps","SRE","플랫폼","시스템","전산","네트워크","보안","데이터","AI","SW","임베디드","QA","기술지원","IT운영","아키텍처")
DISABLED_WORDS = ("장애인", "장애인 특별채용", "장애인 제한경쟁")
def query(url, **p): return url + ("&" if "?" in url else "?") + urlencode(p)
def make(name, key, urls, detail, hosts, *, disability=False, official=False, domains=None):
    return dict(name=name,key=key,urls=urls,detail=detail,hosts=hosts,disability=disability,official=official,domains=domains or hosts)
SARAMIN="https://www.saramin.co.kr/zf_user/search/recruit"
JK="https://www.jobkorea.co.kr/Search/"
JAS="https://jasoseol.com/search"
WANTED="https://www.wanted.co.kr/search"
ALIO="https://job.alio.go.kr/recruit.do"
WORK="https://www.work24.go.kr/wk/a/b/1200/retriveDtlEmpSrchList.do"
INC="https://job.incruit.com/jobdb_list/searchjob.asp"
KEAD="https://www.kead.or.kr/bbs/jobinfo/bbsPage.do?menuId=MENU2201"
SARAMIN_HOST=["www.saramin.co.kr","m.saramin.co.kr","saramin.co.kr"]
JK_HOST=["www.jobkorea.co.kr","m.jobkorea.co.kr","jobkorea.co.kr"]
JAS_HOST=["jasoseol.com","secure.jasoseol.com"]
WANTED_HOST=["www.wanted.co.kr","recruit.wanted.co.kr"]
SUPERROOKIE_HOSTS=("www.superookie.com","superookie.com")
SUPERROOKIE_PATH=r"/jobs/[0-9a-f]{24}/?"
def superrookie_id(url):
    """Strict public posting ID; ignore tracking but reject unrelated hosts/paths."""
    try:p=urlsplit(url)
    except ValueError:return ""
    if p.scheme!="https" or p.hostname not in SUPERROOKIE_HOSTS or not re.fullmatch(SUPERROOKIE_PATH,p.path,re.I):return ""
    return p.path.strip("/").split("/")[-1].lower()
def superrookie_row_ids(row):
    def get(i):return str(row[i] or "") if len(row)>i else ""
    ids={superrookie_id(u.rstrip(").,")) for u in re.findall(r"https?://[^\s;|<>]+",get(4)+" "+get(18))}
    if get(0).startswith("superrookie-") and re.fullmatch(r"[0-9a-f]{24}",get(2),re.I):ids.add(get(2).lower())
    return ids-{""}
IT_GROUPS="94,160,161,172,173,174,162,175,176,177,178,163,179,180,181,182,164,165,166,167,168,169,170,171"
def sources():
    base=[
      make("사람인","saramin",[query(SARAMIN,searchword=w+" 신입") for w in TECH_WORDS],r"rec_idx=\d+",SARAMIN_HOST),
      make("잡코리아","jobkorea",[query(JK,stext=w+" 신입") for w in TECH_WORDS],r"/Recruit/GI_Read/\d+",JK_HOST),
      make("자소설닷컴","jasoseol",[query(JAS,dutyGroupIds=IT_GROUPS),query(JAS,division=1,dutyGroupIds=IT_GROUPS)],r"/(?:recruit|career)/\d+",JAS_HOST),
      make("원티드","wanted",["https://www.wanted.co.kr/wdlist/518?country=kr&years=-1"]+[query(WANTED,query=w+" 신입",tab="position") for w in TECH_WORDS],r"/wd/\d+",WANTED_HOST),
      make("잡알리오","alio",[query(ALIO,pageNo=p) for p in range(1,6)],r"(?:recruitview.do|recruitView.do)\?[^#]*idx=\d+",["job.alio.go.kr"],official=True),
      make("고용24(장애인 IT)","work24",[query(WORK,disableEmpHopeGbn=d,srcKeyword=w,keyword=w) for d in ("D","Y") for w in TECH_WORDS],r"empDetailAuthView.do\?[^#]*wantedAuthNo=",["www.work24.go.kr","m.work24.go.kr"],disability=True,official=True),
      make("인크루트 장애인채용","incruit",[query(INC,occ3=16151,rgn2=11,person="05"),query(INC,person="05")],r"(?:jobpost.asp\?[^#]*job=\d+|/jobs/\d+)",["job.incruit.com","lab.incruit.com","jlab.incruit.com"],disability=True),
      make("잡코리아(장애인 IT)","jobkorea",[query(JK,stext="장애인 "+w) for w in TECH_WORDS],r"/Recruit/GI_Read/\d+",JK_HOST,disability=True),
      make("사람인(장애인 IT)","saramin",[query(SARAMIN,searchword="장애인 "+w) for w in TECH_WORDS],r"rec_idx=\d+",SARAMIN_HOST,disability=True),
      make("한국장애인고용공단","kead",[query(KEAD,bbsCode="jobinfo",bbsNm="채용정보",bbsCnId="",registDeptCode="",adt2Code="",adt3Code="",adt1Code="",searchKeyword=w,pageIndex=p,recordCountPerPage=10) for p in (1,2) for w in TECH_WORDS],r"bbsView.do\?[^#]*bbsCnId=\d+",["www.kead.or.kr"],disability=True,official=True),
    ]
    core=json.loads((Path(__file__).parent/"sources.json").read_text())
    for item in core:
        from urllib.parse import urlsplit
        item["hosts"]=[urlsplit(item["url"]).hostname,*item.get("hosts",[])]
    base.append(make("기업 공식 페이지(장애인 IT)","company",[x["url"] for x in core],"",list(dict.fromkeys(h for x in core for h in x["hosts"])),disability=True,official=True))
    base[-1]["companies"]=core
    # Append only: artifact names use the matrix index; never shift existing recovery IDs.
    base.append(make("슈퍼루키","superrookie",["https://www.superookie.com/jobs/search"],
                     SUPERROOKIE_PATH,list(SUPERROOKIE_HOSTS)))
    return base

