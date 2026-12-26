"""Platform/public/disability collection: source-local execution, append-only DB."""
import argparse, datetime as dt, hashlib, json, os, re, sys, time
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit, urljoin, parse_qs, urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from collector import Parser, HTML, Sheet, HEAD, DB, COVER, HISTORY, TECH, JUNIOR, FRONT, norm, structured, now, stamp, deadline_serial, db_error as core_db_error, browser_links
import eligibility
import job_fit
import job_identity
from platform_sources import sources, TECH_WORDS
from platform_api import discover_api
from platform_report import UNREACHED, ReportError, load_key, write_recovery, read_recovery
TASK="플랫폼 및 공공 IT 채용 수집"
def db_error(exc):
    # Never expose request URLs, response bodies, or credentials.
    if isinstance(exc, HTTPError):
        return f"HTTPError HTTP {exc.code}"
    return core_db_error(exc)
JUNIOR_EVIDENCE=re.compile(r"신입|인턴|경력\s*(?:무관|제한\s*없음)|경력\s*관계없음|초급|졸업\s*예정|\b(?:intern|internship|entry.level|graduate|new.grad)\b",re.I)
TECH_EXTRA=re.compile(r"전산|정보화|정보통신|기술지원|IT\s*(?:운영|지원|헬프데스크|개발)|\bIT\b|SW개발|가상화|스토리지|ERP|M365",re.I)
STRONG=re.compile(r"백엔드|backend|클라우드|cloud|인프라|서버|server|분산|스토리지|DevOps|SRE|가상화|Docker|Kubernetes|FastAPI|플랫폼 엔지니어",re.I)
# "장애인 채용 플랫폼 개발" describes a product, not a disability recruitment track.
DISABILITY=re.compile(r"장애인.{0,18}(?:전용|만\s*채용|제한경쟁|특별\s*채용|신입\s*채용|우대|가산점)|장애인\s*(?:인턴|경력|공개|직원)?\s*채용(?!\s*(?:플랫폼|솔루션|서비스|시스템|사이트|포털))|(?:장애인등록증|등록\s*장애인|장애인\s*증명서).{0,30}(?:우대|가산점|소지|필수)|중[·ㆍ.]?경증\s*장애인",re.I)
EXCLUSIVE=re.compile(r"장애인.{0,10}(?:전용|만\s*채용|제한경쟁|특별\s*채용|신입\s*채용)|중[·ㆍ.]?경증\s*장애인",re.I)
NO_TECH=re.compile(r"사무보조|단순\s*(?:업무|입력)|바리스타|미화|영업|물류|디자인|마케팅|생산직")
REQUIRED_EXP=re.compile(r"(?:경력|실무\s*경험)\s*[:：]?\s*\d+\s*년\s*이상|\d+\s*년\s*이상의?\s*(?:관련|실무|개발)\s*경력|경력직\s*채용",re.I)
REQUIRED_RANGE=re.compile(r"경력\s*[:：(]?\s*[1-9]\d*\s*년?\s*(?:[~∼～–-]\s*\d+\s*년|↑)",re.I)
NO_JUNIOR=re.compile(r"신입\s*(?:은|는)?\s*(?:지원\s*)?(?:불가|제외)")
JUNIOR_ALLOWED=re.compile(r"신입.{0,8}(?:경력|~)|경력.{0,12}(?:우대|무관)|경력.{0,14}또는\s*신입")
def experience_conflict(text):
    if NO_JUNIOR.search(text):return True
    return bool((REQUIRED_EXP.search(text) or REQUIRED_RANGE.search(text)) and not JUNIOR_ALLOWED.search(text))
def labeled_experience(value):
    """Restore the label lost in field extraction: '3년 이상' -> '경력 3년 이상'."""
    value=norm(str(value or ""))
    return "경력 "+value if re.match(r"\d",value) else value
def months_experience(value):
    try:months=int(value)
    except (TypeError,ValueError):return ""
    return "경력 무관" if months<=0 else f"경력 {max(1,-(-months//12))}년 이상"
DEGREE=re.compile(r"(?:석사|박사)\s*(?:학위)?\s*(?:이상|필수|소지자)|(?:master.s|doctoral|PhD)\s+(?:degree\s+)?required",re.I)
CLOSED=re.compile(r"마감된 공고|마감되었습니다|접수가 종료|채용이 종료|no longer accepting|position is closed",re.I)
BLOCKED=re.compile(r"Sorry, you have been blocked|Access Denied|Attention Required!|captcha challenge",re.I)
class Page(HTML):
    def __init__(self):
        super().__init__(); self.meta={}; self.onclick=[]; self.headings=[]; self.heading=None; self.jobkorea_items=[]; self._recruit_item=None; self._item_depth=0; self._item_span=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="div":
            if self._recruit_item is not None:self._item_depth+=1
            elif a.get("data-sentry-component")=="RecruitmentItem":
                self._recruit_item=[];self._item_depth=1
        if self._recruit_item is not None and tag=="span" and self._item_span is None:
            self._item_span=[a.get("class",""),[]]
        if tag in ("h2","h3","h4"): self.heading=[tag,[]]
        if tag=="meta":
            k=a.get("property") or a.get("name")
            if k and a.get("content"): self.meta[k]=a["content"]
        if tag=="a" and a.get("onclick"): self.onclick.append((a["onclick"],len(self.links)))
        super().handle_starttag(tag,attrs)
    def handle_data(self,data):
        if self._item_span is not None and not self.skip:self._item_span[1].append(data)
        if self.heading:self.heading[1].append(data)
        super().handle_data(data)
    def handle_endtag(self,tag):
        if tag=="span" and self._item_span is not None:
            cls,parts=self._item_span;self._recruit_item.append((cls,norm(" ".join(parts))));self._item_span=None
        if tag=="div" and self._recruit_item is not None:
            self._item_depth-=1
            if self._item_depth==0:
                self.jobkorea_items.append(self._recruit_item);self._recruit_item=None;self._item_span=None
        if self.heading and self.heading[0]==tag:
            self.headings.append(norm(" ".join(self.heading[1])));self.heading=None
        super().handle_endtag(tag)
def open_with_retry(req,timeout):
    """One retry for dropped connections only. An HTTP answer (403, 404, 500) is final."""
    try:return urlopen(req,timeout=timeout)
    except HTTPError:raise
    except OSError:
        time.sleep(3)
        return urlopen(req,timeout=timeout)
def fetch_page(url, timeout=18):
    req=Request(url, headers={"User-Agent":"CareerMonitor/1.0 (personal job search; low frequency)","Accept":"text/html"})
    with open_with_retry(req,timeout) as r:
        if r.getcode() != 200: raise RuntimeError("HTTP "+str(r.getcode()))
        data=r.read(7_000_000)
        charset=r.headers.get_content_charset()
        if not charset:
            m=re.search(br'charset\s*=\s*["\']?([\w-]+)',data[:10000],re.I)
            charset=m.group(1).decode() if m else None
        try: text=data.decode(charset or "utf-8")
        except (UnicodeError,LookupError): text=data.decode("cp949",errors="replace")
        p=Page();p.feed(text)
        if BLOCKED.search(norm(" ".join(p.body))[:1000]): raise RuntimeError("access blocked")
        p.final_url=r.geturl()
        return p,text
def source_number(key,url):
    p=urlsplit(url);q=parse_qs(p.query)
    param={"saramin":"rec_idx","alio":"idx","work24":"wantedAuthNo","incruit":"job","kead":"bbsCnId"}.get(key)
    if param and q.get(param): return q[param][0]
    m=re.search(r"/(?:GI_Read|wd|recruit|career|jobs)/(\d+)",p.path,re.I)
    return m.group(1) if m else ""
def canonical_detail(src,url):
    p=urlsplit(url)
    if p.scheme!="https" or p.hostname not in src["hosts"] or not re.search(src["detail"],url,re.I): return None
    k=src["key"]; n=source_number(k,url)
    if not n: return None
    if k=="saramin": return f"https://m.saramin.co.kr/job-search/view?rec_idx={n}"
    if k=="jobkorea": return f"https://www.jobkorea.co.kr/Recruit/GI_Read/{n}"
    if k=="jasoseol": return f"https://jasoseol.com/recruit/{n}"
    if k=="wanted": return f"https://www.wanted.co.kr/wd/{n}"
    if k=="alio": return f"https://job.alio.go.kr/recruitview.do?idx={n}"
    if k=="kead": return f"https://www.kead.or.kr/bbs/jobinfo/bbsView.do?bbsCnId={n}&bbsCode=jobinfo&menuId=MENU2201"
    if k=="incruit" and p.hostname=="job.incruit.com": return f"https://job.incruit.com/jobdb_info/jobpost.asp?job={n}"
    return url.split("#")[0]
def collect_links(src,listing,page,raw):
    pairs=list(page.links)
    if src["key"]=="kead":
        # Public page uses an onclick with a numeric notice identifier, not an href.
        for m in re.finditer(r'fn_bbsView\(\s*[\'"](\d+)[\'"]\s*\)[^>]*>(.*?)</a>',raw,re.I|re.S):
            pairs.append((f"/bbs/jobinfo/bbsView.do?bbsCnId={m[1]}&bbsCode=jobinfo&menuId=MENU2201",norm(re.sub("<[^>]+>"," ",m[2]))))
    if src["key"]=="alio":
        # Only explicit public hrefs/known numeric detail callbacks; never guess IDs.
        for m in re.finditer(r'(?:fnView|recruitView|fn_view)\(\s*[\'"]?(\d+)[\'"]?\s*\)[^>]*>(.*?)</a>',raw,re.I|re.S):
            pairs.append((f"/recruitview.do?idx={m[1]}",norm(re.sub("<[^>]+>"," ",m[2]))))
    out={}
    for href,title in pairs:
        u=canonical_detail(src,urljoin(listing,href))
        if u and title: out.setdefault(u,title)
    return out
def pick_text(body, start, stop, limit=1000):
    m=re.search(start,body,re.I)
    if not m:return ""
    text=body[m.end():]; end=re.search(stop,text,re.I) if stop else None
    return norm(text[:end.start()] if end else text)[:limit]
def date_from(text):
    m=re.search(r"(20\d{2})[.\-/년]\s*(\d{1,2})[.\-/월]\s*(\d{1,2})\s*일?\s*(?:\([월화수목금토일]\))?\s*(?:(\d{1,2}):(\d{2})|(\d{1,2})시(?:\s*(\d{1,2})분)?)?",text)
    if not m:return ""
    try:
        d=dt.date(*map(int,m.group(1,2,3)))
        h=m[4] or m[6]; minute=m[5] or m[7] or "0"
        if h is None:return d.isoformat()
        if int(h)==24 and int(minute)==0:return (d+dt.timedelta(days=1)).isoformat()+"T00:00:00"
        return dt.datetime.combine(d,dt.time(int(h),int(minute))).isoformat(timespec="minutes")
    except ValueError:return ""
def safe_role(title):return norm(re.sub(r"^\[[^\]]*(?:지사|지역본부)\]\s*","",title))
def jobkorea_location(page,addresses):
    """Only JobPosting.jobLocation or the visible RecruitmentItem work-address field."""
    values=[]
    for address in addresses:
        # Actual JobKorea JSON-LD frequently has streetAddress alone, without region/locality.
        street=address.get("streetAddress")
        if isinstance(street,str) and norm(street):
            values.append(norm(street))
        else:
            region=norm(" ".join(str(address.get(k) or "") for k in ("addressRegion","addressLocality")))
            if region:values.append(region)
    if not values:
        for item in page.jobkorea_items:
            if item and item[0][1]=="근무지주소":
                values.extend(v for cls,v in item[1:] if "text-[#222222]" in cls.split() and v and v not in ("미확인","지도보기","-"))
    return "; ".join(dict.fromkeys(values))

OPEN_ENDED=re.compile(r"마감일\s*[:：]?\s*(?:상시\s*채용|채용\s*시\s*(?:까지|마감))")
def jobkorea_open_ended(page,body):
    """Open-ended postings carry a made-up validThrough one year after posting.

    The posting's own description decides; the body is read only when it names no deadline."""
    described=[norm(page.meta.get(k,"")) for k in ("description","og:description")]
    stated=[x for x in described if "마감일" in x]
    return any(OPEN_ENDED.search(x) for x in stated or [body])

def classify_detail(src,url,label,page):
    key=src["key"]; job=next(structured(page.jsonld),{})
    body=norm(" ".join(page.body))
    title=norm(str(job.get("title") or next((x for x in page.h1 if x and x not in ("전체메뉴","채용정보")), "")))
    org=job.get("hiringOrganization") or {}
    company=norm(str(org.get("name",""))) if isinstance(org,dict) else ""
    jd=norm(re.sub("<[^>]+>"," ",str(job.get("description") or "")))
    qual="";loc="";kind="";posted="";date=""
    if key=="saramin":
        # Mobile uses "title" rather than og:title; both are public posting metadata.
        meta=page.meta.get("og:title") or page.meta.get("title","")
        m=re.match(r"^\[([^\]]+)\]\s*(.*?)\s*(?:\(D[-+]\d+\)|\(상시채용\)|\(채용시마감\))?\s*-\s*사람인$",meta)
        if m:
            company=company or norm(m[1]);title=title or norm(m[2])
        summary=pick_text(body,r"주요 채용 정보\s+",r"구직자 개인정보 보호|접수기간 및 문의처|기업정보",1400)
        desc=page.meta.get("description","")
        experience=pick_text(summary,r"경력\s+",r"학력|마감일|급여|지역",100)
        experience=labeled_experience(experience)
        education=pick_text(summary,r"학력\s+",r"마감일|급여|지역",100)
        qual=norm(" ".join([experience,education]))
        if not experience:
            qual=norm(" ".join([pick_text(desc,r"경력\s*:\s*",r",",100),pick_text(desc,r"학력\s*:\s*",r",",100)]))
        kind=pick_text(summary,r"근무형태\s+",r"경력|학력|마감일",90)
        loc=pick_text(summary,r"지역\s+",r"근무일시|근무일수|직급/직책|자격요건|우대사항|급여|복리후생",150)
        period=pick_text(body,r"접수기간 및 문의처\s+",r"접수방법|전형절차",500)
        date=date_from(pick_text(period,r"마감일\s+",r"※|접수방법",75))
        date=date or date_from(pick_text(desc,r"마감일\s*:\s*",r",",45))
        if not date and re.search(r"마감일\s*(?:상시채용|채용시마감)",summary):date="수시"
        # Disability must be stated in the posting itself, not inferred from search terms.
        special=pick_text(summary,r"우대사항\s+",r"복리후생|상세요강|구직자 개인정보|\*하단에 명시된",450)
        if special:qual=norm(qual+" "+special)
        detail_qual=pick_text(summary,r"자격요건\s+(?:상세보기\s+더보기\s+)?(?:자격 요건\s+)?",r"우대사항|우대 사항|\*하단에 명시된",480)
        if detail_qual:qual=norm(qual+" "+detail_qual)
        jd=pick_text(summary,r"(?:주요업무|담당업무|주요 업무)\s+",r"자격요건|자격 요건|우대사항|우대 사항|\*하단에 명시된",700)
    elif key=="kead":
        title=safe_role(title)
        company=pick_text(body,r"(?:사업체명|사업장명|기업명)\s*[:：]\s*",r"\s+(?:\d+\.|○|★|직무|채용)",90)
        jd=pick_text(body,r"(?:직무내용|담당업무|모집직무)\s*[:：]\s*",r"\s+(?:\d+\.\s*(?:채용인원|근무지|지원자격)|○\s*(?:근무|지원))",900)
        qual=pick_text(body,r"지원자격\s*(?:및 우대사항)?\s*[:：]?\s*",r"\s+(?:\d+\.\s*지원방법|제출처|○\s*지원방법)",500)
        loc=pick_text(body,r"도·광역시\s+",r"분류|마감일",80).replace("시·군·구 "," ")
        kind=pick_text(body,r"고용형태\s*[:：]\s*",r"\s+(?:\d+\.|○|급여|보수)",90)
        date=date_from(pick_text(body,r"마감일\s+",r"등록일",40));posted=date_from(pick_text(body,r"등록일\s+",r"\s+\d+\.|사업체명",40))
        if re.search(r"모집마감\s*[:：]\s*채용 시 마감",body):date="수시"
    elif key=="work24":
        title=next((m.group(1) for m in re.finditer(r"(\[장애인[^\]]+\][^\n]{5,140}?)\s+조회수",body)),title)
        company=pick_text(body,r"사업체명\s*[:：]\s*",r"\s*(?:-\s*20\d{2}년|○|모집직무|\d+\.)",100)
        if title and "장애인" in title: title=title.strip()
        jd=pick_text(body,r"모집직무 및 인원\s*[:：]\s*",r"○\s*지원자격|지원자격\s*[:：]",950)
        qual=pick_text(body,r"지원자격\s*[:：]\s*",r"○\s*(?:고용형태|근무|채용)|모집요강",550)
        loc=pick_text(body,r"지역\s+(?=서울|경기|인천|부산|대전|대구|광주|울산|세종|충|전|경|강|제주)",r"고용형태",100)
        kind=pick_text(body,r"고용형태\s+고용형태\s+",r"근무형태",100)
        if re.search(r"채용\s*시\s*마감",title) or re.search(r"채용\s*시\s*마감됩니다",jd+" "+body[max(0,body.find(title)):max(0,body.find(title))+900]):date="수시"
    elif key=="alio":
        # Prefer explicit agency and body; multi-position or attachment-only notices remain review.
        company=company or next((x for x in page.headings if x and x not in ("공공기관 채용정보","채용정보","상세요강 전체보기","응시자격") and len(x)<70),"")
        if not title or title==company or title=="공공기관 채용정보":title=norm(label)
        jd=pick_text(body,r"응시자격\s+",r"결격사유|우대내용",1000)
        qual=jd
        loc=pick_text(body,r"근무지\s+",r"급여정보|채용인원",80)
        kind=pick_text(body,r"고용형태\s+",r"대체인력여부",80)
        # Do not write broad recruitment notices without a separately identified technical position.
        if not (TECH.search(title) or TECH_EXTRA.search(title)):return None,"공공기관 다직렬/첨부 공고 검토 필요"
        date=date_from(pick_text(body,r"(?:마감일|서류접수 마감일)\s*[:：]?\s*",r"까지|접수방법",80))
    if not company:
        meta=page.meta.get("og:title","")
        m=re.match(r"\[([^\]]+)\]\s*(.+?)\s*(?:채용 공고|채용|[-|])",meta)
        if m: company=norm(m[1]); title=title or norm(m[2])
    if key=="company": company=src.get("company",company)
    if not title or not company: return None,"기업/직무 식별 불가"
    # Restrict classification to posting-specific text; not site-wide menus/recommendations.
    if job:
        qual=qual or pick_text(body,r"자격요건\s+",r"우대사항|상세 정보 더 보기|마감일|기술 스택",800)
        locobj=job.get("jobLocation") or []
        if isinstance(locobj,dict):locobj=[locobj]
        addresses=[x.get("address",{}) for x in locobj if isinstance(x,dict)] if isinstance(locobj,list) else []
        addresses=[x for x in addresses if isinstance(x,dict)]
        foreign=[a for a in addresses if eligibility.address_country(a) and eligibility.address_country(a) not in eligibility.KOREA]
        if addresses and len(foreign)==len(addresses):return None,"해외 근무 제외"
        loc=loc or (jobkorea_location(page,[a for a in addresses if a not in foreign]) if key=="jobkorea" else "; ".join(dict.fromkeys(place for a in addresses if a not in foreign and (place:=eligibility.address_text(a)))))
        kinds=job.get("employmentType") or ""
        kind=kind or ", ".join(str(x) for x in kinds) if isinstance(kinds,list) else kind or str(kinds)
        kind={"FULL_TIME":"정규직","INTERN":"인턴","CONTRACTOR":"계약직","TEMPORARY":"기간제"}.get(kind,kind)
        date=date or job.get("validThrough") or ""
        posted=posted or str(job.get("datePosted") or "")[:10]
        exp=job.get("experienceRequirements") or ""
        if isinstance(exp,dict):exp=months_experience(exp.get("monthsOfExperience"))
        elif isinstance(exp,str):exp=labeled_experience(exp)
        qual=norm((qual+" "+str(exp)).strip())
    if key=="jobkorea" and not loc:loc=jobkorea_location(page,[])
    if key=="jobkorea" and jobkorea_open_ended(page,body):date="수시"
    # Strong evidence from actual detail, not mixed list text or general navigation.
    if key=="wanted":
        want_meta=pick_text(body,re.escape(company)+r"\s*[∙·]\s*",re.escape(title),160)
        if want_meta:qual=norm(want_meta+" "+qual)
        if re.search(r"경력\s*\d+\s*년\s*이상",want_meta):return None,"경력 필수"
        if not date and re.search(r"마감일\s+(?:상시채용|채용시마감)",body):date="수시"
        if not date:date=date_from(pick_text(body,r"마감일\s+",r"근무지역",70))
    if not jd and key in ("jobkorea","jasoseol","company"):
        jd=pick_text(body,r"(?:주요업무|담당업무|직무내용|모집 직무)\s+",r"지원자격|자격요건|우대사항|기업정보",850)
        qual=qual or pick_text(body,r"(?:자격요건|지원자격)\s+",r"우대사항|접수기간|기업정보",650)
        kind=kind or pick_text(body,r"(?:고용형태|근무형태)\s+",r"경력|급여|지원자격|근무시간",70)
        if not date:date=date_from(pick_text(body,r"마감일\s+",r"접수방법|근무지역|기업정보",70))
    if key=="jasoseol":date=job_identity.jasoseol_deadline(body) or job_identity.jasoseol_clock(date)
    if eligibility.fixed_term(title,job.get("description"),jd) and not re.search(r"인턴|\bintern(?:ship)?\b",title+" "+kind,re.I):
        kind="계약직"
    evidence=norm(" ".join([title,jd,qual,kind]))
    if CLOSED.search(evidence) or CLOSED.search(body[max(0,body.find(title)):max(0,body.find(title))+350]):return None,"마감 표시"
    if not (TECH.search(title) or TECH_EXTRA.search(title) or (key=="kead" and (TECH.search(jd) or TECH_EXTRA.search(jd)))):return None,UNREAD if key=="kead" and not jd else "기술 직무 근거 부족"
    if FRONT.search(title) and not re.search(r"백엔드|backend|풀스택|full.?stack",title,re.I):return None,"프론트 전용"
    if NO_TECH.search(title) and not (STRONG.search(title+" "+jd) or TECH_EXTRA.search(title)):return None,"비기술 업무"
    fit,unfit=job_fit.judge(title,company,jd)
    if not fit:return None,UNREAD if unfit==job_fit.NO_EVIDENCE and not jd else unfit
    if DEGREE.search(title) or DEGREE.search(qual):return None,"석박사 필수 또는 자격 재검토"
    if experience_conflict(title+" "+qual):return None,"경력 필수 또는 상충"
    limit,doubt=eligibility.strictest(eligibility.graduation_check(title,job.get("description"),jd,qual),eligibility.experience_check(title,job.get("description"),jd,qual))
    if limit=="제외":return None,doubt
    if not JUNIOR_EVIDENCE.search(evidence) and not ("관계없음" in qual or "경력 관계없음" in body[:3200]):
        return None,"신입 허용 근거 부족" if jd or qual else UNREAD
    disabled="미확인"
    if EXCLUSIVE.search(title+" "+qual):disabled="전용"
    elif DISABILITY.search(title+" "+qual+" "+jd):disabled="우대/전형 문구 확인"
    elif key=="kead":disabled="장애인 채용 경로; 전형 세부 미확인"
    if src["disability"] and disabled=="미확인":return None,"장애인 전형 근거 부족" if jd or qual else UNREAD
    region=eligibility.region_check(loc,company,eligibility.company_size(body))
    if region[0]=="제외":return None,region[1]
    deadline,note=deadline_serial(date)
    if isinstance(deadline,(int,float)):
        today=deadline_serial(now().date().isoformat())[0]
        if deadline < today or (deadline<today+(now().hour*60+now().minute)/1440 and deadline%1):return None,"확정 마감 경과"
    number=source_number(key,url)
    if not number: number=hashlib.sha256(url.encode()).hexdigest()[:16]
    # Platform posting dates are not employer official dates.
    return [key+"-"+number,company,number,title,url if src["official"] else "미확인",now().date().isoformat(),posted if src["official"] else "","",deadline,"미확인",kind or "미확인",qual[:650] or "신입 허용 근거 확인; 세부 자격 미확인",loc or "미확인",jd[:850] or title,fit,"미확인",disabled,"외부/공식 상세 확인; 잠정 적합도; 실제 접수 미확인; "+note,"Python "+src["name"]+"; "+url+(" ; 플랫폼 게시일 "+posted if posted and not src["official"] else "")],doubt or region[1]

@lru_cache(maxsize=1)
def identity_sources():return sources()
def identities(r):
    """Recognize both previous ChatGPT IDs and links in S; no changes to old rows."""
    def val(i):return str(r[i] or "") if i<len(r) else ""
    out=set()
    for s in identity_sources():
        if s["key"]=="company":continue
        k=s["key"]
        if val(0).startswith(k+"-") and val(2):out.add((k,val(2)))
        for u in re.findall(r"https?://[^\s;|<>]+",val(4)+" "+val(18)):
            u=u.rstrip(").,")
            if urlsplit(u).hostname in s["hosts"]:
                n=source_number(k,u)
                if n:out.add((k,n))
    return out
def title_key(s):return re.sub(r"\W","",s or "").casefold()
def match_kind(old,new):
    """'duplicate' = certain; 'similar' = human review, never silently dropped or appended."""
    kind=job_identity.classify(old,new,extra=identities,today=now().date())
    if kind:return "similar" if kind=="review" else kind
    def v(r,i):return str(r[i] or "") if i<len(r) else ""
    if not job_identity.same_employer(v(old,1),v(new,1)):return ""
    a,b=title_key(v(old,3)),title_key(v(new,3))
    if min(len(a),len(b))>=6 and (a in b or b in a):return "similar"
    return ""
def duplicate(old,new):return match_kind(old,new)=="duplicate"
class PlatformSheet(Sheet):
    def save(self,row):
        existing=self.all_rows(DB)
        if existing[0]!=HEAD:raise RuntimeError("DB header mismatch")
        kinds={match_kind(r,row) for r in existing[1:]}
        if "duplicate" in kinds:return "duplicate"
        if "similar" in kinds:
            self.note_review(row,"기존 공고와 유사: 재게시·다른 팀·중복 여부 확인")
            return "similar"
        try:self.append_verified(DB,"A:S",row)
        except Exception:
            # A lost response can leave a committed row. Never blindly retry append.
            again=self.read(DB,"A:S")
            if any(r==row for r in again[1:]):return "verified_after_uncertain"
            raise
        return "saved"
    def known(self):
        """Posting identities and URLs already stored, so they do not use up the detail cap."""
        ids=set();urls=set()
        for r in self.all_rows(DB)[1:]:
            ids|=identities(r)
            urls.update(re.findall(r"https?://[^\s;|<>]+"," ".join(str(r[i] or "") for i in (4,18) if i<len(r))))
        return ids,urls
    def record_platform(self,name,status,found,details,reason,saved):
        # Only dedicated general rows are updated; disability runs get separate history.
        cov=self.read(COVER,"A1:H27")
        for i,r in enumerate(cov,1):
            if r and r[0]==name:
                values=[stamp(),status,found,details,reason]
                edits={"B":values[0],"D":values[1],"F":values[2],"G":values[3],"H":values[4]}
                self.api.values().batchUpdate(spreadsheetId=self.id,body={"valueInputOption":"RAW","data":[{"range":f"'{COVER}'!{c}{i}","values":[[v]]} for c,v in edits.items()]}).execute(num_retries=0)
                back=self.read(COVER,f"A{i}:H{i}")[0]
                if back[0]!=name or any(back[ord(c)-65]!=v for c,v in edits.items()):raise RuntimeError("coverage readback mismatch")
                break
        self.append_verified(HISTORY,"A:I",[stamp(),TASK,name,status,reason,"미확인",found,details,f"Python 저장·재조회 {saved}건"])
    def verify_candidates(self, rows):
        latest=self.read(DB,"A:S")
        return [r[0] for r in rows if not any(x==r for x in latest[1:])]
def search_api(src, word):
    """Optional licensed search API; no scraping search engine results or anti-bot bypass."""
    key=os.getenv("BRAVE_SEARCH_API_KEY")
    if not key:return {}
    domain=" OR ".join("site:"+d for d in src["domains"][:8])
    q=f"({domain}) {word} "+("장애인 채용" if src["disability"] else "신입 인턴 채용")
    url="https://api.search.brave.com/res/v1/web/search?"+urlencode({"q":q,"count":10,"search_lang":"ko","country":"KR"})
    with urlopen(Request(url,headers={"Accept":"application/json","X-Subscription-Token":key}),timeout=15) as res:
        data=json.load(res)
    out={}
    for item in data.get("web",{}).get("results",[]):
        u=item.get("url","")
        if src["key"]=="company":
            # Official company domains/patterns only.
            if company_source(src,u):out[u]=item.get("title","")
        else:
            url=canonical_detail(src,u)
            if url:out[url]=item.get("title","")
    return out
def company_source(src,url):
    for x in src.get("companies",[]):
        if urlsplit(url).hostname in x["hosts"] and re.search(x["detail"],url,re.I) and urlsplit(url).scheme=="https":
            return {**src,"company":x["company"],"hosts":x["hosts"],"detail":x["detail"]}
    return None
BLOCK_CODES=(401,403,429,503)
def is_blocked(exc):
    return isinstance(exc,HTTPError) and exc.code in BLOCK_CODES or str(exc)=="access blocked"
def is_transient(exc):
    """Network trouble says nothing about the posting; 404/410 does."""
    return is_blocked(exc) or isinstance(exc,OSError) and getattr(exc,"code",None) not in (404,410)
def over_budget(args,share=1.0):
    budget=getattr(args,"time_budget",0) or 0
    return bool(budget and time.monotonic()-getattr(args,"started",time.monotonic())>budget*share)
RECHECK_DAYS=7
# "seen" keeps one mark per URL. REJECTED + time: the posting was read and clearly does not fit.
# A bare time: it was only tried (unreadable, error, cut off), so the next run may open it again.
# Marks written before this distinction are bare, so they are never skipped.
REJECTED="제외 "
UNREAD="상세 본문 판독 부족"
UNREAD_REASONS={UNREAD,"기업/직무 식별 불가"}
def rejected_mark():return REJECTED+stamp()
def mark_time(mark):return mark.removeprefix(REJECTED)
def recent_cutoff():
    """Rejections stamped at or after this are not opened again; the posting may change later."""
    return (now()-dt.timedelta(days=RECHECK_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
DISCOVERY_SHARE=.55 # Leave time for details, DB writes and the history record.
def discover(src,args):
    found={};errors=[];success=0; attempts=0;blocked=set()
    api=discover_api(src,args)
    if api is not None:
        raw,api_errors,api_attempts,api_success=api
        for u,t in raw.items():
            detail=canonical_detail(src,u)
            if detail:found[detail]=t
        errors.extend(api_errors);attempts+=api_attempts;success+=api_success
    # Approved API and public HTML are independent; an API failure does not block the latter.
    for listing in ([] if api is not None and not api[1] else src["urls"][:args.max_queries]):
        if over_budget(args,DISCOVERY_SHARE):
            errors.append("시간 예산으로 나머지 목록 미조회");break
        if urlsplit(listing).hostname in blocked:continue
        attempts+=1
        try:
            page,raw=fetch_page(listing)
            if src["key"]=="company":
                items={urljoin(listing,u):t for u,t in page.links if t and company_source(src,urljoin(listing,u)) and DISABILITY.search(t)}
            else:items=collect_links(src,listing,page,raw)
            if not items and args.browser and not src["key"]=="company" and not (src["key"]=="work24" and "검색 결과가 없습니다" in norm(" ".join(page.body))):
                # Only render ordinary successful HTML, never retry explicit access blocks.
                links=browser_links({"url":listing},args.max_pages)
                for u,t in links:
                    detail=canonical_detail(src,u)
                    if detail and t:items.setdefault(detail,t)
            if items:success+=1;found.update(items)
            elif src["key"]=="work24" and re.search(r"검색어\s*[^ ]+\s*에 대한 검색 결과가 없습니다",norm(" ".join(page.body))):
                # Verify that requested keyword and disability filter are echoed by the actual search page.
                q=parse_qs(urlsplit(listing).query)
                def echoes(field):
                    value=q.get(field,[""])[0]
                    return bool(value and re.search(r'name=["\']'+re.escape(field)+r'["\'][^>]*value=["\']'+re.escape(value)+r'["\']',raw))
                if echoes("keyword") and echoes("disableEmpHopeGbn"):success+=1
                else:errors.append("검색 0건 응답이나 필터 적용 미확인")
            elif src["key"]=="kead" and re.search(r'<span class="cnt">\s*0\s*건\s*</span>',raw) and parse_qs(urlsplit(listing).query).get("searchKeyword"):
                success+=1
            else:errors.append("목록 링크 미확보")
        except Exception as e:
            errors.append(db_error(e))
            # A blocked host is not hammered with many repeated attempts.
            if is_blocked(e):blocked.add(urlsplit(listing).hostname)
        time.sleep(.35)
    # Search provider is complementary and never treated as official complete coverage.
    if os.getenv("BRAVE_SEARCH_API_KEY"):
        for word in TECH_WORDS[:args.max_queries]:
            try:found.update(search_api(src,word))
            except Exception as e:
                errors.append("검색 API "+db_error(e));break
    elif not found and not success:errors.append("허가된 대체 검색 API 미설정")
    # Prioritize titles with technical or disability signals, while retaining bounded other titles.
    return sorted(found.items(),key=lambda x:(not bool(TECH.search(x[1]) or TECH_EXTRA.search(x[1])),not bool(JUNIOR_EVIDENCE.search(x[1])))),errors,attempts,success
def atomic_report(path,results):
    p=Path(path);tmp=p.with_suffix(p.suffix+".tmp");tmp.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8");tmp.replace(p)
def priority(row):
    d=row[8]
    return (0 if isinstance(d,(int,float)) else 1, d if isinstance(d,(int,float)) else 0, row[14]!="상")
def run_source(src,args,sheet,result,checkpoint,recovery,seen=None):
    args.started=time.monotonic()
    args.stop=lambda:over_budget(args,DISCOVERY_SHARE)
    result.update(name=src["name"],status="부분 확인",found=0,details=0,saved=0,duplicates=0,errors=[],review=[],pending=[],verified=[],candidates=[],recovered=0,known_skipped=0,recent_skipped=0,dropped=[],seen=dict(seen or {}),write_enabled=sheet is not None)
    def persist(row, recovery=False):
        if sheet is None:return
        result["pending"].append(row)
        checkpoint()
        try:
            status=sheet.save(row)
            if status=="duplicate":result["duplicates"]+=1
            elif status=="similar":
                url=next(iter(re.findall(r"https?://[^\s;|<>]+",row[18])),"")
                result["review"].append({"url":url,"reason":"기존 공고와 유사: 재게시/다른 팀/중복 여부 확인 필요","company":row[1],"title":row[3]})
                result["seen"][url]=rejected_mark()
            else:
                result["saved"]+=1;result["verified"].append(row)
                if recovery:result["recovered"]+=1
            result["pending"].remove(row)
        except Exception as e:
            result["errors"].append("DB 쓰기/재조회 오류 "+db_error(e))
        checkpoint()
    blocked=set() # Hosts; one employer refusing access must not stop the others.
    def evaluate(url,label,is_recovery=False):
        """Returns (row, settled). settled=False means the posting could not be checked."""
        actual=company_source(src,url) if src["key"]=="company" else src
        if not actual:return None,True
        # Marked before the request: a slow or failing link then waits behind untried ones next time.
        result["seen"][url]=stamp()
        try:
            page,_=fetch_page(url)
            if urlsplit(getattr(page,"final_url",url)).hostname not in actual["hosts"]:
                raise RuntimeError("unexpected redirect")
            result["details"]+=1
            row,why=classify_detail(actual,url,label,page)
            if row and why:
                # Saved rows must be eligible; a doubtful one waits in the private history tab.
                if sheet:
                    try:sheet.hold(row,why)
                    except Exception as e:
                        # Stays a bare try: the next run must try to record it again.
                        result["store_error"]=True
                        result["errors"].append("DB 쓰기/재조회 오류 "+db_error(e))
                        result["review"].append({"url":url,"reason":"검토 대기 저장 오류"})
                        checkpoint();return None,False
                row=None
            if not row:
                result["review"].append({"url":url,"reason":why})
                if why not in UNREAD_REASONS:result["seen"][url]=rejected_mark()
                checkpoint();return None,True
            if is_recovery:return row,True
            result["found"]+=1;result["candidates"].append(row);persist(row)
            return row,True
        except ReportError:raise
        except Exception as e:
            result["review"].append({"url":url,"reason":"상세 접근/파싱 오류 "+db_error(e)});result["errors"].append("상세 "+db_error(e))
            if is_blocked(e):blocked.add(urlsplit(url).hostname)
            gone=isinstance(e,HTTPError) and e.code in (404,410)
            if gone:result["seen"][url]=rejected_mark()
            checkpoint();return None,gone
    # Checkpoint all pending rows before network work, including a later source timeout.
    result["pending"].extend(recovery)
    checkpoint()
    for old in recovery:
        # Preserve original date after actual fresh detail check; never treat recovery as new result.
        url=next(iter(re.findall(r"https?://[^\s;|<>]+",old[18])),None)
        if not url or urlsplit(url).hostname in blocked:continue
        if src["key"]!="company" and not canonical_detail(src,url):continue
        candidate,settled=evaluate(url,old[3],True)
        if candidate:
            result["pending"].remove(old)
            candidate[5]=old[5];persist(candidate,True)
        elif settled:
            # Closed, removed or no longer eligible: keep evidence, but stop retrying it forever.
            result["pending"].remove(old)
            result["dropped"].append({"row":old,"reason":result["review"][-1]["reason"] if result["review"] else "출처 불일치"})
            checkpoint()
        else:
            checkpoint()
    if args.detail_url:
        items=[(u,"") for u in args.detail_url if (company_source(src,u) if src["key"]=="company" else canonical_detail(src,u))]
        errs=[];attempts=0;success=0
    else:
        items,errs,attempts,success=discover(src,args)
        if sheet and items:
            try:
                ids,urls=sheet.known()
                fresh=[(u,t) for u,t in items if u not in urls and (src["key"],source_number(src["key"],u)) not in ids]
                result["known_skipped"]=len(items)-len(fresh)
            except Exception as e:fresh=items;errs=errs+["기존 공고 조회 오류 "+db_error(e)]
        else:fresh=items
        # Postings clearly rejected this week are not opened again. Untried ones come first, then
        # the least recently tried, so links that keep failing cannot hold back the rest.
        # An old entry that is no longer listed is forgotten.
        cutoff=recent_cutoff();listed={u for u,_ in items}
        if items:result["seen"]={u:t for u,t in result["seen"].items() if u in listed or mark_time(t)>=cutoff}
        links_total=len(items);marks=result["seen"]
        waiting=[x for x in fresh if not (marks.get(x[0],"").startswith(REJECTED) and mark_time(marks[x[0]])>=cutoff)]
        result["recent_skipped"]=len(fresh)-len(waiting)
        items=sorted(waiting,key=lambda x:mark_time(marks.get(x[0],"")))
    if args.detail_url:links_total=len(items)
    result.update(list_attempts=attempts,lists_with_links=success,detail_links=links_total)
    result["errors"]+=errs
    # Search results lack reliable deadlines on many sites. Store each confirmed candidate immediately.
    skipped=0
    for url,label in items[:args.max_details or None]:
        if sheet and any("DB 쓰기/재조회 오류" in x for x in result["errors"]):
            result["review"].append({"url":url,"reason":"이전 저장 불확실로 상세 미실행"});continue
        if urlsplit(url).hostname in blocked:
            skipped+=1;continue
        if over_budget(args):
            result["errors"].append("시간 예산으로 나머지 상세 미조회");break
        evaluate(url,label);time.sleep(.4)
    if skipped:result["errors"].append(f"상세 접근 차단으로 {skipped}건 미조회")
    if blocked and not result["details"]:result["status"]="접근 실패"
    # A confirmed empty list (success) was reached, even if a later query failed.
    if not links_total and errs and not success:
        result["status"]="접근 실패" if any("HTTP" in e or "URLError" in e for e in errs) else "목록 미확인"
    if (result["pending"] or result.get("store_error")) and sheet:result["status"]="저장 미완료"
    reason=f"목록 {success}/{attempts}; 상세 링크 {links_total} (기존 {result['known_skipped']}, 최근 {RECHECK_DAYS}일 탈락 {result['recent_skipped']} 제외); 상한 {args.max_details or '없음'}; 전체 필터/마감순 미검증; 신규 후보 {result['found']}; 복구 {result['recovered']}; "+" | ".join(result["errors"][:5])
    result["reason"]=reason
    if sheet:
        try:
            sheet.record_platform(src["name"],result["status"],result["found"] if links_total or success else "미확인",result["details"],reason,result["saved"])
            result["history_verified"]=True
        except Exception as e:result["history_verified"]=False;result["errors"].append("이력 쓰기/재조회 오류 "+db_error(e));result["status"]="기록 미완료"
    checkpoint()

HARD_FAILURES={"실행 오류","저장 미완료","기록 미완료","최종 재조회 불일치","최종 재조회 오류"}
def main():
    p=Parser()
    p.add_argument("--source",action="append")
    p.add_argument("--write",action="store_true")
    p.add_argument("--browser",action="store_true")
    p.add_argument("--max-pages",type=int,default=2)
    p.add_argument("--max-queries",type=int,default=5)
    p.add_argument("--max-details",type=int,default=20,help="0 means no count limit; needs --time-budget")
    p.add_argument("--detail-url",action="append",help="Explicit real posting(s) for constrained integration validation")
    p.add_argument("--time-budget",type=int,default=0,help="Seconds per source; 0 means unlimited")
    p.add_argument("--recover",type=Path,help="Encrypted recovery checkpoint")
    p.add_argument("--recovery-out",type=Path,default=Path("platform-recovery.enc"))
    p.add_argument("--report",default="platform-report.json")
    a=p.parse_args()
    ss=[s for s in sources() if not a.source or s["name"] in a.source]
    if not ss or (a.source and len(ss)!=len(set(a.source))):p.error("unknown --source")
    if a.detail_url and len(ss)!=1:p.error("--detail-url requires exactly one source")
    if a.max_queries<1 or a.max_details<0 or a.max_pages<1:p.error("positive bounds required")
    if not a.max_details and a.time_budget<1:p.error("--max-details 0 requires --time-budget")
    results=[]
    # A write without an encrypted recovery checkpoint is never authorized.
    try:
        key=load_key(required=a.write or bool(a.recover))
        old=read_recovery(a.recover,key) if a.recover else []
        if a.recover and (not a.write or not old or any(not r["write_enabled"] or r["name"] not in {s["name"] for s in ss} for r in old)):
            raise ReportError("invalid recovery source or mode")
        if key is not None and Path(a.report).resolve()==a.recovery_out.resolve():raise ReportError("report paths overlap")
    except ReportError:
        results=[{"name":s["name"],"status":"실행 오류","errors":["복구 암호화 설정 오류"],"write_enabled":False} for s in ss]
        atomic_report(a.report,results);return 3
    def checkpoint():
        # Encrypt first, before any write guarded by persist(). A failure stops the operation.
        if key is not None:write_recovery(a.recovery_out,results,key)
        atomic_report(a.report,results)
    try:sheet=PlatformSheet() if a.write else None
    except Exception as e:
        results.extend({"name":s["name"],"status":"DB 초기화 실패","errors":[db_error(e)],"write_enabled":False} for s in ss)
        atomic_report(a.report,results);return 3
    # Keep untouched sources' queues in every checkpoint even with multiple CLI sources.
    results.extend({"name":s["name"],"status":"부분 확인","write_enabled":bool(a.write),
                    "pending":[row for rec in old if rec["name"]==s["name"] for row in rec["pending"]],
                    "seen":{u:t for rec in old if rec["name"]==s["name"] for u,t in rec["seen"].items()}} for s in ss)
    for src,result in zip(ss,results):
        pending=[row for rec in old if rec.get("name")==src["name"] for row in rec.get("pending",[]) if isinstance(row,list) and len(row)==len(HEAD)]
        seen={u:t for rec in old if rec.get("name")==src["name"] for u,t in (rec.get("seen") or {}).items()}
        try:run_source(src,a,sheet,result,checkpoint,pending,seen)
        except ReportError:
            result.update(status="실행 오류");result.setdefault("errors",[]).append("복구 암호화 설정 오류")
            atomic_report(a.report,results);return 3
        except Exception as e:
            result.update(name=src["name"],status="실행 오류");result.setdefault("errors",[]).append(db_error(e));checkpoint()
        print(src["name"],result.get("status"),"found",result.get("found","?"),"saved",result.get("saved","?"),"duplicates",result.get("duplicates","?"),"history",result.get("history_verified","dry-run"),flush=True)
    if sheet:
        for result in results:
            try:
                missing=sheet.verify_candidates(result.get("verified",[]))
                result["final_missing"]=missing
                if missing:
                    result["pending"] += [r for r in result["verified"] if r[0] in missing]
                    result["status"]="최종 재조회 불일치"
            except Exception as e:
                result["final_verification_error"]=db_error(e);result["status"]="최종 재조회 오류"
                result["pending"] += [r for r in result.get("verified",[]) if r not in result["pending"]]
    checkpoint()
    # 3: run/DB failure that needs attention. 2: bounded search, deliberately partial (never a false green).
    # One unreachable source is a warning; in Actions each source is its own process, so
    # the workflow's last job checks whether every source was unreachable.
    if len(results)>1 and all(r.get("status") in UNREACHED for r in results):return 3
    return 3 if any(r.get("status") in HARD_FAILURES for r in results) else 2
if __name__=="__main__":
    try:sys.exit(main())
    except Exception as e:
        # No exception message or traceback in public Action logs.
        print("실행 오류",db_error(e),file=sys.stderr)
        sys.exit(3)
