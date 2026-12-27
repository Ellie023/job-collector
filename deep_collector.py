"""Weekday discovery; shared A:S DB, dedicated coverage rows, no revalidation sweep."""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.parse
from collections import defaultdict
from pathlib import Path

from collector import (ROOT, Parser, exit_code, DB, COVER, HISTORY, HEAD, HTML, Sheet, canonical,
                       deadline_serial, now, stamp, norm, structured, links,
                       db_error, CLOSED)
import deep_adapters
import eligibility
import job_fit
import job_identity
import sheets_quota
from job_identity import CORE_ALIASES

TASK = "요일별 심층 탐색"
DAYS = {"mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5}
TECH = re.compile(r"보안|취약점|아키텍트|머신러닝|DevSecOps|MLOps|machine learning|백엔드|서버|클라우드|인프라|시스템|전산|정보보안|네트워크|데이터|개발자|개발|엔지니어|소프트웨어|임베디드|자동화|테스트|아키텍처|기술지원|\b(?:backend|back-end|server|cloud|infra(?:structure)?|system|network|security|data|software|developer|engineer|devops|sre|ml|ai|qa|test|architect|technical support|technical operations)\b", re.I)
STRONG = re.compile(r"백엔드|서버|클라우드|인프라|분산|시스템|전산|네트워크|Docker|Kubernetes|Python|FastAPI|AWS|PostgreSQL|\b(?:backend|back-end|server|cloud|infra(?:structure)?|system|network|devops|sre|platform engineering|distributed|container)\b", re.I)
PUBLIC_TECH = re.compile(r"백엔드|서버|클라우드|인프라|전산|정보시스템|시스템|정보보안|네트워크|DevOps|SRE|backend|server|cloud|infrastructure|network|system", re.I)
JUNIOR = re.compile(r"신입|경력\s*무관|인턴|어시스턴트|주니어|졸업예정|경력\s*없이|\b(?:intern(?:ship)?|entry[- ]level|junior|new[- ]grad(?:uate)?|graduate|associate|assistant)\b", re.I)
SENIOR = re.compile(r"경력직|시니어|수석|책임급|\b(?:senior|staff|principal|director|head of|lead engineer|manager)\b", re.I)
NONTECH = re.compile(r"인재\s*개발|신인\s*개발|\bHRD\b|디자이너|designer|account executive|partner management|사업개발|비즈니스 개발|영업|인사|마케팅|디자인|경영지원|콘텐츠 기획|기획자|회계|채용담당|business development|sales|marketing|recruiter|account manager|graphic design|human resources", re.I)
FRONT = re.compile(r"프론트엔드|front[ -]?end|frontend", re.I)
TALENT = re.compile(r"인재풀|인재DB|채용관심등록|expression of interest|talent pool|talent community", re.I)
KR = re.compile(r"대한민국|한국|서울|판교|성남|경기|인천|수원|대전|부산|대구|제주|광주|울산|세종|충청|충남|충북|전라|전남|전북|경상|경남|경북|강원|천안시|청주시|포항시|목포시|Seoul|South Korea|Republic of Korea|Korea(?:, Republic of)?|Pangyo|Seongnam|Incheon|Gyeonggi|Busan|Daejeon", re.I)
REQUIRED_EXP = re.compile(r"(?:경력|실무)\s*(?:최소\s*)?[1-9]\d*\s*년\s*(?:이상|필수)|(?:at least|minimum(?: of)?)\s*[1-9]\d*\+?\s*years?|\b[1-9]\d*\+\s*years?\b|\b[1-9]\d*\s+years?\s+of\s+(?:[\w-]+\s+){0,5}experience|\b[1-9]\d*\s*[-–—~]\s*\d+\s*years?\b|\b[1-9]\d*\s+years?\s+(?:working|work|relevant|professional)\s+experience",re.I)
# Korean word order "3년 이상의 백엔드 개발 경험"; not applied when the same line also accepts new grads.
KO_EXP = re.compile(r"[1-9]\d*\s*년\s*(?:차\s*)?이상[^\n.]{0,60}(?:경력|경험|실무)|(?:경력|경험|실무)[^\n.]{0,15}?[1-9]\d*\s*년\s*(?:차\s*)?이상|경력\s*[1-9]\d*\s*[~–-]\s*\d+\s*년",re.I)
# In a title any lower bound counts, e.g. "(2년 이상 / 인턴)" or "(5~8년)"; "(5년 이하)" does not.
TITLE_EXP = re.compile(r"[1-9]\d*\s*년\s*(?:차\s*)?이상|[1-9]\d*\s*[~–-]\s*\d+\s*년",re.I)
OPEN_TO_NEW = re.compile(r"신입|경력\s*무관|new[- ]grad|entry[- ]level",re.I)
DEGREE = re.compile(r"(?:석사|박사)\s*(?:학위\s*)?(?:필수|이상)|(?:master'?s|doctoral|phd)\s*(?:degree\s*)?(?:required|or higher)|must (?:have|hold) (?:a )?(?:master'?s|phd)",re.I)
PREFERRED = re.compile(r"우대|선호|preferred|nice to have|bonus|plus",re.I)
POSTING = re.compile(r"^(?:채용공고|채용 정보|recruitment|careers|open roles|jobs?|지원하기|apply(?: now)?|상세보기|더보기)$",re.I)
def key(s):
    s = re.sub(r"(주식회사|\(주\)|㈜|\binc\.?\b|\bltd\.?\b)", "", str(s or ""), flags=re.I)
    return re.sub(r"[^\w가-힣]", "", s.casefold())
ALIASES = {key(k): key(v) for k,v in CORE_ALIASES.items()}
def employer_key(s): return ALIASES.get(key(s), key(s))
CORE = {employer_key(s["company"]) for s in json.loads((ROOT/"sources.json").read_text())}
# Explicitly exclude subsidiaries covered by the existing core collector when the portal
# identifies them. Do not infer identity from words appearing in an unrelated JD.
CORE |= {employer_key(x) for x in ("토스페이먼츠","토스뱅크","토스증권","토스인슈어런스","당근페이")}

# Do not exclude unrelated employers just because their name starts with SK.
SK_CAREERS = {employer_key(x) for x in ("SK AX","SK하이닉스","SK텔레콤","SK이노베이션","SK브로드밴드","SK스퀘어","SK온","SK쉴더스","SK플래닛","SK네트웍스","SK C&C")}
def excluded_core(company):
    return employer_key(company) in CORE or employer_key(company) in SK_CAREERS
def clean_html(x):
    import html
    h=HTML(); h.feed(html.unescape(str(x or ""))); return "\n".join(norm(t) for t in h.body if norm(t))
def mandatory_segments(text):
    # Distinguish sections, not just individual lines containing "preferred".
    out=[]; preferred=False; qualifications=False
    for raw in re.split(r"[\n\r;•]",text):
        v=norm(raw)
        if not v: continue
        if re.match(r"^(?:preferred (?:qualifications|skills)|nice to have|우대\s*(?:조건|사항|자격))",v,re.I): preferred=True; continue
        if re.match(r"^(?:basic qualifications|required (?:qualifications|skills)|minimum qualifications|지원\s*자격|필수\s*(?:자격|사항)|자격요건)",v,re.I):
            preferred=False; qualifications=True; continue
        if re.match(r"^(?:supporting your|benefits|our values|moloco values|additional resources|복리후생|전형절차|privacy notice)",v,re.I):
            preferred=True; qualifications=False; continue
        if eligibility.NON_REQUIREMENT_HEAD.match(v):
            preferred=False; qualifications=False; continue
        if not preferred and not PREFERRED.search(v) and not eligibility.employer_experience(v):
            if qualifications and re.search(r"(?:\bMS\b|master'?s|Ph\.?D\.?|doctoral).{0,30}degree|(?:석사|박사)\s*학위",v,re.I) and not re.search(r"\bBS\b|bachelor|학사|equivalent|pursuing BS",v,re.I):
                out.append("석사 필수")
            out.append(v)
    return out
def evidence(text, loc):
    return "; ".join(x for x in (loc, "졸업·신입 조건 원문 확인 필요" if not JUNIOR.search(text) else "신입/인턴 관련 문구 확인; 졸업 조건 별도 확인") if x)

def source_error(exc):
    code=getattr(exc,"code",None)
    return f"HTTP {code}" if isinstance(code,int) else type(exc).__name__

def read_http(url, accept="text/html", timeout=10, limit=6_000_000, body=None):
    headers={"User-Agent":"Mozilla/5.0 CareerMonitor/1.0","Accept":accept}
    if body is not None: headers["Content-Type"]="application/x-www-form-urlencoded" if isinstance(body,str) else "application/json"
    req=urllib.request.Request(url,headers=headers,data=None if body is None else (body if isinstance(body,str) else json.dumps(body)).encode())
    for wait in (15,40,None):
        try:
            with urllib.request.urlopen(req,timeout=timeout) as r:
                raw=r.read(limit+1)
                if len(raw)>limit: raise RuntimeError("response exceeds size limit")
                return raw.decode(r.headers.get_content_charset() or "utf-8",errors="replace"),r.geturl()
        except urllib.error.HTTPError as exc:
            # Slow down when asked to; every other refusal is final.
            asked=str(exc.headers.get("Retry-After") or "") if exc.headers else ""
            if exc.code!=429 or wait is None or (asked.isdigit() and int(asked)>60): raise
            time.sleep(max(wait,int(asked) if asked.isdigit() else 0))
CLOSED_CARD = re.compile(r"^(?:마감|접수\s*마감|채용\s*마감|종료)$")
def card(src,label):
    """Split a multi-line listing card into (title, whole card text, deadline, closed)."""
    lines=[norm(x) for x in label.split("\n") if norm(x) and not re.fullmatch(r"NEW|HOT|추천|채용중|모집중|D-\d+|D-day",norm(x),re.I)]
    shut=any(CLOSED_CARD.match(x) for x in lines); lines=[x for x in lines if not CLOSED_CARD.match(x)]
    m=re.search(r"~\s*(20\d{2})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})\.?(?:\s*\([월화수목금토일]\))?(?:\s*\(?(\d{1,2}):(\d{2})\)?)?"," ".join(lines))
    end=None
    if m:
        y,mo,d,hh,mm=m.groups()
        try: end=dt.date(int(y),int(mo),int(d)).isoformat()+(f"T{int(hh):02}:{mm}" if hh else "")
        except ValueError: pass
    return (lines[0] if lines else ""),"\n".join(lines),end,shut
class ListingHTML(HTML):
    # Webtoon's official list uses show(id), rather than an href. The known
    # listing resolves that identifier to the public official detail URL.
    def __init__(self,url):
        super().__init__(); self.url=url
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="a" and urllib.parse.urlsplit(self.url).hostname=="recruit.webtoonscorp.com":
            m=re.fullmatch(r"show\('([0-9]+)'\);?",a.get("onclick",""))
            if m:
                a["href"]="/rcrt/view.do?annoId="+m.group(1)
                attrs=list(a.items())
        return super().handle_starttag(tag,attrs)
    def handle_endtag(self,tag):
        if tag=="a" and self.anchor and not self.skip:
            # Keep the pieces of a card apart, so its title can be told from its tags.
            self.links.append((self.anchor[0],"\n".join(norm(x) for x in self.anchor[1] if norm(x)))); self.anchor=None; return
        return super().handle_endtag(tag)

def get_page(url):
    html,final=read_http(url)
    h=ListingHTML(url); h.feed(html); h.final=final; return h
def location_of(job):
    loc=job.get("jobLocation",[])
    if isinstance(loc,dict): loc=[loc]
    values=[]
    for v in loc if isinstance(loc,list) else []:
        a=v.get("address",{}) if isinstance(v,dict) else {}
        if isinstance(a,dict):
            country=eligibility.address_country(a)
            address=eligibility.address_text(a)
            place=norm(" ".join(x for x in (address,"한국" if country in eligibility.KOREA else country) if x))
            if place: values.append(place)
        elif a: values.append(str(a))
    return "; ".join(dict.fromkeys(values))
def location_text(body):
    m=re.search(r"(?:근무지역|근무지|근무 장소|job location|locations|location)\s*[:：]?\s*([^\n]{1,70})",body,re.I)
    if m and KR.search(m.group(1)): return norm(m.group(1))
    return ""
def role_excerpt(text):
    match=re.search(r"(?:the opportunity|what you.ll build|what you.ll do|responsibilities|담당업무|주요업무|직무 내용|업무내용)",text,re.I)
    return norm(text[match.start():] if match else text)[:1000]

def region_check(src,company,location,text):
    if norm(location or "") in ("", "미확인", "미공개", "-") or src.get("large") or src.get("named") or src.get("global") or src.get("public"): return "",""
    return eligibility.region_check(location,company,eligibility.company_size(text))

def row_for(src,url,title,text,*,company="",location="",number="",posted="",deadline=None,employment="",official=True,apply_evidence=False):
    import html
    title=norm(html.unescape(title or "")); text=str(text or "")
    if not title or POSTING.fullmatch(title) or TALENT.search(title) or CLOSED.search(text): return None,"공고 아님/마감"
    if excluded_core(company or src["company"]): return None,"핵심 기업 수집 담당"
    if not TECH.search(title) and not (re.search(r"IT|정보통신|전산|디지털",title,re.I) and TECH.search(text)): return None,"기술직 미확보"
    if re.search(r"번역|통역|식자|로컬라이제이션|localization|translator|interpreter|화장품|수질|식품|품질관리|SCM 품질|제조 품질|품질검사",title,re.I) and not STRONG.search(title): return None,"비IT 직무"
    if (FRONT.search(title) and not re.search(r"풀스택|full.?stack|백엔드|backend",title,re.I)) or (NONTECH.search(title) and not re.search(r"기술지원|technical support|solutions architect|데이터 엔지니어",title,re.I)): return None,"제외 직무"
    if SENIOR.search(title) or re.search(r"전문연구요원",title) or (re.search(r"경력",title) and not JUNIOR.search(title)) or (TITLE_EXP.search(title) and not OPEN_TO_NEW.search(title)) or re.search(r"postdoc",title,re.I) or any(REQUIRED_EXP.search(s) or DEGREE.search(s) or (KO_EXP.search(s) and not OPEN_TO_NEW.search(s)) for s in mandatory_segments(text)):
        return None,"경력/학위 필수 또는 경력 전용"
    if src.get("public") and not PUBLIC_TECH.search(title+" "+text[:800]): return None,"공공 IT 범위 아님"
    # For global sources, only explicit job location in Korea is valid; a Korean filtered list is not enough.
    if src.get("global") and not KR.search(location): return None,"한국 근무 미확인"
    if location and not KR.search(location) and re.search(r"United States|Japan|Singapore|Germany|Bangalore|London|Tokyo|Taiwan|China|Australia",location,re.I):
        return None,"해외 근무"
    if src.get("portal") and not company: return None,"실제 채용 기업 미확인"
    company=company or src["company"]
    if region_check(src,company,location,text)[0]=="제외": return None,"수도권 외 중소기업"
    fit,unfit=job_fit.judge(title,company,text[:4000])
    if not fit and unfit!=job_fit.NO_EVIDENCE: return None,unfit
    fit=fit or "하"
    if fit=="하" and (src.get("public") or not (src.get("large") or src.get("global") or src.get("named"))): return None,"중 이상 조건 불충족"
    if re.search(r"2027\s*년?\s*(?:1\s*학기|spring semester).{0,45}(?:재학|enroll)",text,re.I): return None,"2027년 1학기 재학 필수 가능성; 검토"
    if not deadline:
        if re.search(r"채용\s*(?:시|완료\s*시)\s*마감|상시\s*(?:채용|모집)|영입\s*종료\s*시",text,re.I): deadline="수시"
        else:
            m=re.search(r"(?:마감(?:일|일시)?|접수\s*종료|deadline|closing date)\s*[:：]?\s*(20\d{2})[./년-]\s*(\d{1,2})[./월-]\s*(\d{1,2})(?:일)?(?:[ T]\s*(\d{1,2}):(\d{2}))?",text,re.I)
            if m:
                y,mo,d,hh,mm=m.groups()
                try: deadline=dt.date(int(y),int(mo),int(d)).isoformat()+(f"T{int(hh):02}:{int(mm):02}" if hh is not None else "")
                except ValueError: pass
    end,note=deadline_serial(deadline)
    if isinstance(end,(int,float)):
        day=deadline_serial(now().date().isoformat())[0]
        if end<day: return None,"마감 날짜 경과"
    label=title+" "+str(employment)
    declared_kind=eligibility.employment_kind(employment,title,text)
    kind="인턴" if re.search(r"인턴|\bintern",label,re.I) else "어시스턴트" if re.search(r"어시스턴트|\bassistant",title,re.I) else "계약직" if re.search(r"계약직|contract",label,re.I) or declared_kind=="계약직" else "정규직" if re.search(r"정규직|full.time|permanent",label,re.I) else "미확인"
    uid=employer_key(company)+"-"+hashlib.sha256((canonical(url)+"|"+key(title)).encode()).hexdigest()[:16]
    # The board entry/official posting is not equivalent to tested submission.
    # For a platform listing the URL belongs in source history, never official URL.
    row=[uid,company,str(number or ""),title,url if official else "",now().date().isoformat(),str(posted or ""),
         stamp() if apply_evidence else "",end,"접수중" if apply_evidence else "미확인",kind,
         evidence(title+" "+text,""),location or "미확인",role_excerpt(text),fit,"미확인",
         "우대 문구 확인" if re.search(r"장애인.{0,25}우대|disabilities.{0,80}encouraged",text,re.I) else "미확인",
         ("공식 목록/API 확인" if official else "외부 상세 확인")+"; "+("접수 양식 확인" if apply_evidence else "실시간 제출 미확인")+"; 적합도 잠정; "+note,
         "요일별 심층 Python | "+src["company"]+" | "+url]
    return row,"후보"

def same_or_suspect(a,b):
    # Existing IDs are kept. Different roles under one bulk recruitment URL stay separate.
    return job_identity.classify(a,b,bulk=True)=="duplicate"

class DeepSheet(Sheet):
    def __init__(self):
        super().__init__()
        cov=self.read(COVER,"A1:T1000")
        if cov[0][:8] != ["출처","마지막 시도 KST","마지막 성공 KST","검색 상태","연속 실패","발견 수","상세 검증 수","실패 이유"]:
            raise RuntimeError("coverage header mismatch")
        if self.read(HISTORY,"A1:I1")[0][:3] != ["실행 KST","자동화","출처"]:
            raise RuntimeError("history header mismatch")
        self.groups=self.deep_rows(cov)
    @staticmethod
    def deep_rows(cov):
        return {r[0]:(i,r) for i,r in enumerate(cov,1) if i>=28 and len(r)>9 and r[8]=="요일별 심층"}
    def save(self,row):
        rows=self.all_rows(DB)
        kind=job_identity.verdict(rows[1:],row,bulk=True)
        if kind=="review": self.note_review(row)
        if kind: return False
        self.append_verified(DB,"A:S",row)
        return True
    def record_source(self,src,result,group_results,expected):
        # Fresh row lookup by name+deep scope, never a fixed row number or shared daily row.
        cov=self.deep_rows(self.read(COVER,"A1:T1000"))
        if src["group"] not in cov: raise RuntimeError("deep coverage source missing")
        i,prev=cov[src["group"]]
        done=len(group_results)==expected and all(r["status"]=="검색 성공" for r in group_results)
        failed=all(r["status"]=="접근 실패" for r in group_results) and len(group_results)==expected
        status="검색 성공" if done else "접근 실패" if failed else "부분 확인"
        t=stamp()
        found=sum(r["found"] for r in group_results) if all(isinstance(r["found"],int) for r in group_results) else "미확인"
        details=sum(r["details"] for r in group_results) if all(isinstance(r["details"],int) for r in group_results) else "미확인"
        # Only complete group success updates C and resets failure count. Preserve C otherwise.
        old_fail=prev[4] if len(prev)>4 else ""
        count=0 if done else (int(old_fail)+1 if failed and isinstance(old_fail,(int,float)) and prev[3]=="접근 실패" else 1 if failed and prev[3]=="검색 성공" else "미확인")
        summary=f"실행 범위 {len(group_results)}/{expected}; "+ " | ".join(f"{r['company']}: {r['status']}, 발견 {r['found']}, 저장 {r['saved']}; {r['reason']}" for r in group_results)
        # Only B:H, no formula/metadata columns. No raw DB response in logs.
        vals=[t,prev[2] if len(prev)>2 else "",status,count,found,details,summary[:3500]]
        if done: vals[1]=t
        updates=[{"range":f"'{COVER}'!B{i}","values":[[t]]},
                 {"range":f"'{COVER}'!D{i}:H{i}","values":[vals[2:]]}]
        if done: updates.append({"range":f"'{COVER}'!C{i}","values":[[t]]})
        self.api.values().batchUpdate(spreadsheetId=self.id,body={"valueInputOption":"RAW","data":updates}).execute(num_retries=0)
        check=self.read(COVER,f"A{i}:H{i}")[0]
        if [x if x is not None else "" for x in check] != [x if x is not None else "" for x in [src["group"],*vals]]: raise RuntimeError("coverage readback mismatch")
        hr=[t,TASK,src["group"]+" / "+src["company"],result["status"],result["reason"],count,
            result["found"],result["details"],f"Python 신규 저장·재조회 {result['saved']}건; 중복/의심 {result['duplicates']}건"]
        self.append_verified(HISTORY,"A:I",hr)

def greenhouse_jobs(src):
    raw,_=read_http("https://boards-api.greenhouse.io/v1/boards/"+urllib.parse.quote(src["greenhouse"],safe="")+"/jobs?content=true","application/json",timeout=40,limit=deep_adapters.MAX_BYTES)
    d=json.loads(raw)
    jobs=d.get("jobs"); total=d.get("meta",{}).get("total")
    if not isinstance(jobs,list): raise RuntimeError("unexpected Greenhouse schema")
    result=[]
    for j in jobs:
        url=j.get("absolute_url",""); title=j.get("title","")
        if not url or not title or not re.search(src["detail"],url,re.I): continue
        result.append((url,title,{"text":clean_html(j.get("content","")), "company":src["company"],"location":(j.get("location") or {}).get("name",""),"number":str(j.get("id","")),"official":True}))
    return result, total==len(jobs)==len(result)

# Cards often use an empty overlay link; read its accessible name or the card heading.
LINKS_JS = """(els) => els.map(e => {
  const t = x => (x || '').trim();
  let s = t(e.innerText) || t(e.getAttribute('aria-label')) || t(e.title);
  if (!s && e.getAttribute('aria-labelledby')) s = t(e.getAttribute('aria-labelledby').split(/\\s+/).map(i => document.getElementById(i)?.innerText || '').join(' '));
  if (!s || /^(learn more|view job|자세히 보기|상세보기|더보기)$/i.test(s)) {
    const h = e.closest('li, article, tr, [role=listitem], [class*=card], [class*=tile]')?.querySelector('h1,h2,h3,h4,[class*=title]');
    s = t(h?.innerText) || s;
  }
  const id = (e.getAttribute('onclick') || '').match(/^show\\('([0-9]+)'\\)/);  // Webtoon
  return [id ? new URL('/rcrt/view.do?annoId=' + id[1], location.href).href : e.href, s.replace(/^learn more about /i, '')];
})"""
NEXT = re.compile(r"^(?:다음|다음\s*페이지(?:로 이동)?|더\s*보기|(?:Go to )?Next(?: page)?|Load more|Show more)$",re.I)
def next_control(page,number):
    # A named next/more control first, then the visible number of the next page.
    for name,exact in ((NEXT,False),(str(number),True)):
        for role in ("button","link"):
            c=page.get_by_role(role,name=name,exact=exact).first
            if c.count() and c.is_visible() and c.is_enabled(): return c
    return None
def browser_page(url,max_pages=1,trace=None):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        exe=os.getenv("CHROMIUM_PATH")
        with p.chromium.launch(headless=True,**({"executable_path":exe} if exe else {})) as b:
            page=b.new_page()
            if trace is not None:
                # Public endpoint paths only (no query, body or headers), to locate a listing API.
                def note(res):
                    if "json" in res.headers.get("content-type",""):
                        u=urllib.parse.urlsplit(res.url); trace.setdefault("json",{})[u.netloc+u.path]=res.status
                        if re.search(r"recruit|rcrt|apply|job|announce|list",u.path,re.I) and u.hostname.split(".")[-2:]==urllib.parse.urlsplit(url).hostname.split(".")[-2:]:
                            try: trace.setdefault("calls",[]).append([res.request.method,res.url[:400],(res.request.post_data or "")[:300],res.text()[:3500]])
                            except Exception: pass
                page.on("response",note)
            res=page.goto(url,wait_until="domcontentloaded",timeout=18000)
            if res and res.status>=400: raise RuntimeError("browser HTTP "+str(res.status))
            try: page.wait_for_load_state("networkidle",timeout=8000)
            except Exception: pass  # analytics can keep the page busy
            out=[]; html=""; signatures=set()
            for number in range(2,max_pages+2):
                page.wait_for_timeout(900)
                html=page.content()
                try: chunk=page.locator("a[href]").evaluate_all(LINKS_JS)
                except Exception:  # the page replaced itself while being read
                    page.wait_for_timeout(2500); html=page.content(); chunk=page.locator("a[href]").evaluate_all(LINKS_JS)
                signature=tuple(sorted(a[0] for a in chunk))
                if signature in signatures: break
                signatures.add(signature); out.extend(chunk)
                if number>max_pages: break
                nxt=next_control(page,number)
                try:
                    if nxt is None: page.evaluate("window.scrollTo(0, document.body.scrollHeight)")  # infinite scroll
                    else: nxt.click(timeout=4000)
                except Exception: break  # keep the pages already read; never claimed complete
            if trace is not None:
                # Script-only links and pager markup, to write a parser from.
                trace["scripted"]=page.evaluate("""() => [...document.querySelectorAll('[onclick],a[href^="javascript:"]')].map(e => (e.getAttribute('onclick')||e.getAttribute('href')).slice(0,90)+' | '+(e.innerText||'').trim().slice(0,40)).slice(0,400)""")
                trace["pager"]=page.evaluate("""() => [...document.querySelectorAll('a,button,li')].filter(e => /^(2|다음|next|더보기|load more|>)$/i.test((e.innerText||e.getAttribute('aria-label')||'').trim())).map(e => e.outerHTML.slice(0,220)).slice(0,4)""")
            h=HTML(); h.feed(html); h.links=out; h.final=page.url
            return h

def numbered_pages(src,limit):
    """Follow a page query parameter. Returns (links, end_proven).

    The end is proven only by a later page with no job link. A site that ignores the
    parameter repeats page 1, which proves nothing.
    """
    raw=[]; seen=set(); parts=urllib.parse.urlsplit(src["url"])
    for n in range(2,limit+1):
        q=[(k,v) for k,v in urllib.parse.parse_qsl(parts.query) if k!=src["page_param"]]+[(src["page_param"],str(n))]
        time.sleep(.3)
        h=get_page(urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(q))))
        found={canonical(u) for u,_ in links(src,h.links)}
        if not found: return raw,True
        if found<=seen: return raw,False
        seen|=found; raw.extend(h.links)
    return raw,False

def path_shapes(raw,base):
    # Audit aid: how links on this page look, with ids collapsed.
    out={}
    for href,_ in raw:
        u=urllib.parse.urlsplit(urllib.parse.urljoin(base,href))
        if u.scheme not in ("http","https"): continue
        shape=(u.hostname or "")+re.sub(r"\d{3,}","{n}",u.path)
        q=",".join(sorted(urllib.parse.parse_qs(u.query)))
        shape+=("?"+q if q else ""); out[shape]=out.get(shape,0)+1
    return sorted(out.items(),key=lambda x:-x[1])[:25]

def source_listing(src,args):
    errors=[]; trace=getattr(args,"trace",None)
    if src.get("greenhouse") or src.get("api"):
        kind="Greenhouse" if src.get("greenhouse") else src["api"]["type"]
        try:
            items,complete=greenhouse_jobs(src) if src.get("greenhouse") else deep_adapters.fetch(src,read_http)
            if trace is not None: trace["via"]=kind
            return items,complete,[],True
        except Exception as exc: errors.append(kind+" "+source_error(exc)+(": "+str(exc) if isinstance(exc,deep_adapters.SchemaError) else ""))
    raw=[]; loaded=False; ended=False
    limit=max(getattr(args,"max_pages",1),src.get("max_pages",0))
    try:
        h=get_page(src["url"]); raw.extend(h.links); loaded=True
        if trace is not None: trace["final"]=h.final
    except Exception as exc: errors.append(source_error(exc))
    if loaded and src.get("page_param") and links(src,raw):
        try: more,ended=numbered_pages(src,limit); raw.extend(more)
        except Exception as exc: errors.append("페이지 이동 "+source_error(exc))
    # Render JS when requested, except where numbered pages already gave the list.
    # Never claim complete based on a generic Next button.
    if args.browser and not (src.get("page_param") and links(src,raw)):
        try:
            try: h=browser_page(src["url"],limit,trace)
            except Exception as exc:
                if str(exc).startswith("browser HTTP"): raise  # a refusal is final
                time.sleep(5); h=browser_page(src["url"],limit,trace)
            raw.extend(h.links)
            # The browser reading succeeded, so an earlier plain HTTP refusal is not a gap.
            if not loaded: errors=[e for e in errors if not e.startswith(("HTTP ","URLError","TimeoutError"))]
            loaded=True
            if trace is not None: trace["final"]=h.final
        except Exception as exc:
            errors.append("Browser "+(str(exc) if str(exc).startswith("browser HTTP") else type(exc).__name__))
    found=[(u,l,None) for u,l in links(src,raw) if not POSTING.fullmatch(l)]
    if trace is not None and not found: trace["shapes"]=path_shapes(raw,trace.get("final") or src["url"])
    return found,ended,errors,loaded

class EmptyBody(RuntimeError):
    """The page answered, but only its menus were readable."""
BODY=[re.compile(x,re.I) for x in (r"업무",r"자격",r"경험",r"역량",r"우대",r"responsib",r"qualif",r"experience",r"require",r"skills?\b")]
def has_body(text,title):
    text=norm(text).replace(norm(title),"")
    return sum(bool(x.search(text)) for x in BODY)>=2

def detail_fields(src,url,label,args):
    try: h=get_page(url)
    except Exception:
        if not args.browser: raise
        h=browser_page(url)
    j=next(structured(h.jsonld),{})
    if args.browser and not j and (len(norm(" ".join(h.body)))<350 or not has_body(" ".join(h.body),card(src,label)[0])):
        # A long menu is not a posting: read the page once more after its script has run.
        h=browser_page(url); j=next(structured(h.jsonld),{})
    name,whole,card_end,_=card(src,label)
    title=norm(str(j.get("title") or (name if src.get("card_title") else next((v for v in h.h1 if v and not POSTING.fullmatch(v)),label))))
    desc=clean_html(j.get("description")) or "\n".join(h.body)
    org=j.get("hiringOrganization",{})
    company=org.get("name","") if isinstance(org,dict) else ""
    if src.get("shared") and employer_key(company)!=employer_key(src["company"]): return title,None
    if not src.get("portal"): company=src["company"]
    if not j and len(norm(desc))<180: raise RuntimeError("detail unavailable")
    if not j and not has_body(desc,title): raise EmptyBody("본문 미확인")
    if src.get("card_title"): desc=whole+"\n"+desc  # the card carries required experience and contract type
    jid=j.get("identifier",{})
    number=jid.get("value","") if isinstance(jid,dict) else jid
    if not number:
        q=urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        number=next((q[k][0] for k in ("annoId","id","jobId","rec_idx","recruitId") if k in q),"")
        if not number: number=urllib.parse.urlsplit(url).path.rstrip("/").split("/")[-1]
    return title,dict(text=desc,company=company,location=location_of(j) or location_text(desc) or src.get("listed_in",""),
                      number=number,posted=j.get("datePosted",""),deadline=j.get("validThrough") or card_end,
                      employment=j.get("employmentType",""),official=not src.get("portal") or bool(src.get("public")))

def collect_source(src,args,sheet=None):
    found=details=saved=duplicates=0; candidates=[]; review=[]; store_error=False
    items,complete,errors,loaded=source_listing(src,args)
    # New lists first. Prior confirmed rows are not opened again when the list
    # itself identifies the same public URL with the same title.
    existing=sheet.read(DB,"A:S")[1:] if sheet else []
    scan=items if complete and all(x[2] is not None for x in items) else sorted(items,key=lambda x: (not (TECH.search(x[1]) and JUNIOR.search(x[1])),not TECH.search(x[1])))[:max(args.max_details,src.get("max_details",0))]
    started=time.monotonic(); stopped=False; waited=sheets_quota.QUOTA.waited
    for url,label,info in scan:
        if time.monotonic()-started-(sheets_quota.QUOTA.waited-waited)>getattr(args,"source_seconds",240):
            # One slow or throttled site must not consume the whole day's run.
            stopped=True; errors.append("출처별 시간 한도 도달"); break
        if not TECH.search(label) and not JUNIOR.search(label) and info is None:
            continue
        if info is not None and info.get("_review"):
            # Unreadable posting: a person has to open it, so it is never stored as a candidate.
            if info.get("_experienced") or (re.search(r"경력",label) and not JUNIOR.search(label)):
                review.append({"url":url,"title":label,"reason":"경력 채용 구분"}); continue
            review.append({"url":url,"title":label,"reason":info["_review"]})
            if sheet:
                row=[""]*19; row[1:5]=[src["company"],info.get("number",""),label,url]; row[18]=src["company"]+" | "+url
                try: sheet.hold(row,info["_review"])
                except Exception as exc:
                    store_error=True; errors.append("DB 쓰기/재조회 불확실 "+db_error(exc)); break
            continue
        lazy=info is not None and (info.get("_detail") or info.get("_page"))
        if (info is None or lazy) and any(len(r)>4 and r[4] and canonical(str(r[4]))==canonical(url) and key(r[3]) in (key(label),key(card(src,label)[0])) for r in existing):
            duplicates+=1; continue
        if info is not None and info.get("_experienced") and not re.search(r"신입|인턴|계약직|어시스턴트|intern|assistant",label,re.I):
            review.append({"url":url,"title":label,"reason":"경력 채용 구분"}); continue
        try:
            if lazy:
                # Reject on title/location first, so only plausible roles cost a request.
                title=label; fields={k:v for k,v in info.items() if not k.startswith("_")}
                row,why=row_for(src,url,title,**fields)
                if not row:
                    review.append({"url":url,"title":title,"reason":why}); continue
                time.sleep(.3)
                if info.get("_detail"): extra=info["_detail"]()
                else:
                    _,page=detail_fields(src,url,label,args)
                    extra={k:page[k] for k in ("text","deadline","employment")}
                if not norm(extra.get("text")): raise RuntimeError("detail unavailable")
                fields.update({k:v for k,v in extra.items() if v})
            elif info is not None: title=label; fields={k:v for k,v in info.items() if not k.startswith("_")}
            else:
                if src.get("card_title") and card(src,label)[3]:
                    review.append({"url":url,"title":label,"reason":"마감 표시"}); continue
                title,fields=detail_fields(src,url,label,args)
            if fields is None:
                review.append({"url":url,"title":label,"reason":"공용 포털 소속 미확인"}); continue
            details+=1; row,why=row_for(src,url,title,**fields)
            if not row:
                review.append({"url":url,"title":title,"reason":why}); continue
            limit,why=eligibility.strictest(eligibility.graduation_check(title,fields.get("text")),eligibility.experience_check(title,fields.get("text")),region_check(src,row[1],fields.get("location"),fields.get("text")))
            if limit:
                review.append({"url":url,"title":title,"reason":why})
                if sheet and limit=="검토":
                    try: sheet.hold(row,why)
                    except Exception as exc:
                        store_error=True; errors.append("DB 쓰기/재조회 불확실 "+db_error(exc)); break
                continue
            found+=1; candidates.append(row)
            if sheet:
                try:
                    if sheet.save(row): saved+=1
                    else: duplicates+=1
                except Exception as exc:
                    store_error=True; errors.append("DB 쓰기/재조회 불확실 "+db_error(exc)); break
        except EmptyBody:
            # Never grade a posting on its title and the site menu.
            errors.append("본문 미확인"); why="본문 미확인: 메뉴만 읽힘"
            review.append({"url":url,"title":label,"reason":why})
            name,_,ends,_=card(src,label)
            row,_=row_for(src,url,name if src.get("card_title") else label,"",company=(info or {}).get("company",""),location=(info or {}).get("location",""),deadline=ends)
            if row and sheet:
                try: sheet.hold(row,why)
                except Exception as exc:
                    store_error=True; errors.append("DB 쓰기/재조회 불확실 "+db_error(exc)); break
        except Exception as exc:
            errors.append("상세 "+source_error(exc))
            review.append({"url":url,"title":label,"reason":"상세 미확인"})
            # Preserve clearly technical/junior list evidence as a provisional
            # candidate even if detail access failed, without inventing employer/location.
            if not src.get("portal") and not src.get("shared") and TECH.search(label) and JUNIOR.search(label):
                location=(info or {}).get("location") or next((m.group(0) for m in KR.finditer(label)), "")
                row,_=row_for(src,url,card(src,label)[0] if src.get("card_title") else label,label,location=location,deadline=card(src,label)[2])
                if row and not region_check(src,row[1],location,label)[0]:
                    row[17]="공식 목록만 확인; 상세/접수/자격 미확인"
                    found+=1; candidates.append(row)
                    if sheet:
                        try:
                            if sheet.save(row): saved+=1
                            else: duplicates+=1
                        except Exception as db_exc:
                            store_error=True; errors.append("DB 쓰기/재조회 불확실 "+db_error(db_exc)); break
    total_scanned=len(scan)==len(items) and not stopped
    status="접근 실패" if not loaded else "검색 성공" if complete and total_scanned and not errors and not store_error else "부분 확인"
    # HTML generic pagination / zero links does NOT prove empty inventory.
    count=found if items or (complete and loaded) else "미확인"
    detail_count=details if items or (complete and loaded) else "미확인"
    reason=f"상세 링크 {len(items)}; 확인 {details}; "+("전체 목록 확인" if complete and total_scanned else "목록/필터 전체 미확인")
    if errors: reason+="; "+" | ".join(dict.fromkeys(errors))[:500]
    return {"company":src["company"],"group":src["group"],"day":src["day"],"status":status,"found":count,"details":detail_count,
            "saved":saved,"duplicates":duplicates,"reason":reason,"store_error":store_error,"candidates":candidates,"review":review}

def select_sources(sources,day,source=None,sheet=None):
    if source:
        matched=[s for s in sources if s["company"] in source or s["group"] in source]
        if any(not any(x in (s["company"],s["group"]) for s in matched) for x in source): raise ValueError("unknown source")
        return matched
    if day in DAYS: return [s for s in sources if s["day"]==DAYS[day]]
    if not sheet: raise ValueError("weekend resume needs DB access or explicit --day/--source")
    prior=sheet.deep_rows(sheet.read(COVER,"A1:T1000"))
    # Source-level history prevents revisiting already complete constituent sources
    # within this week's scheduled scope; partial sources may be resumed.
    history=sheet.read(HISTORY,"A:I")
    week=now().date()-dt.timedelta(days=now().weekday())
    complete=set()
    for r in history[1:]:
        if len(r)>3 and r[1]==TASK and r[3]=="검색 성공" and isinstance(r[0],str) and r[0][:10]>=week.isoformat():
            complete.add(r[2])
    return [s for s in sources if s["group"] in prior and s["group"]+" / "+s["company"] not in complete
            and (len(prior[s["group"]][1])<4 or prior[s["group"]][1][3]!="검색 성공" or str(prior[s["group"]][1][2])[:10]<week.isoformat())]

def public_result(result):
    """Counts and status only: this repository's Actions logs and artifacts are public."""
    out={k:v for k,v in result.items() if k not in ("candidates","review")}
    reasons={}
    for x in result.get("review",[]): reasons[x["reason"]]=reasons.get(x["reason"],0)+1
    return {**out,"candidate_count":len(result.get("candidates",[])),"review_reasons":reasons}

def audit(sources,args):
    """Read-only listing check. Prints to the log what is needed to repair a source."""
    out=[]
    for s in sources:
        args.trace={}
        try: items,complete,errors,loaded=source_listing(s,args)
        except Exception as exc: items,complete,errors,loaded=[],False,[source_error(exc)],False
        state="접근 실패" if not loaded else "전체 확인" if complete else "링크 확보" if items else "링크 미확보"
        r={"day":s["day"],"company":s["company"],"state":state,"links":len(items),"complete":complete,"errors":errors,
           **args.trace}
        if items: r.pop("json",None); r.pop("scripted",None); r.pop("calls",None)
        elif r.get("scripted"):
            # Keep rows that carry an id; drop the menu.
            r["scripted"]=[x for x in r["scripted"] if re.search(r"\d{3,}|Korea|한국",x) and "menu" not in x][:8] or r["scripted"][:12]
        out.append(r); print("AUDIT "+json.dumps(r,ensure_ascii=False),flush=True)
        Path(args.report).write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    totals={}
    for r in out: totals[r["state"]]=totals.get(r["state"],0)+1
    print("AUDIT-TOTAL "+json.dumps(totals,ensure_ascii=False),flush=True)
    return 0

def main():
    ap=Parser(description=__doc__)
    ap.add_argument("--day",choices=[*DAYS,"weekend"],default=next((k for k,v in DAYS.items() if v==now().isoweekday()),"weekend"))
    ap.add_argument("--source",action="append",help="exact configured company or coverage group; overrides day")
    ap.add_argument("--write",action="store_true")
    ap.add_argument("--check-db",action="store_true",help="authenticate/read DB only (no writes unless --write)")
    ap.add_argument("--browser",action="store_true"); ap.add_argument("--max-pages",type=int,default=3); ap.add_argument("--max-details",type=int,default=100)
    ap.add_argument("--report",default="deep-report.json")
    ap.add_argument("--source-seconds",type=int,default=240,help="detail time limit per source")
    ap.add_argument("--audit",action="store_true",help="listing check only: no details, no DB")
    ap.add_argument("--show-candidates",action="store_true",help="print and report job details; local use only")
    args=ap.parse_args()
    if args.show_candidates and os.getenv("GITHUB_ACTIONS"): ap.error("--show-candidates is not allowed in public Actions")
    sources=json.loads((ROOT/"deep_sources.json").read_text())
    if args.max_pages<1 or args.max_details<1: ap.error("positive scan limit required")
    if args.audit:
        if args.write or args.check_db: ap.error("--audit never uses the DB")
        return audit(select_sources(sources,args.day,args.source) if args.source or args.day in DAYS else sources,args)
    try:
        db=DeepSheet() if args.write or args.check_db or (args.day=="weekend" and not args.source) else None
        selected=select_sources(sources,args.day,args.source,db)
        if db:
            missing={x["group"] for x in sources}-set(db.groups)
            if missing: raise RuntimeError("configured coverage group missing")
            print("DB header / deep coverage scope / history header verified",flush=True)
    except Exception as exc:
        print("초기화 실패: "+db_error(exc),file=sys.stderr); return 3
    sheet=db if args.write else None
    reports=[]; grouped=defaultdict(list)
    expected={s["group"]:sum(t["group"]==s["group"] for t in sources) for s in selected}
    for s in selected:
        try:
            result=collect_source(s,args,sheet); grouped[s["group"]].append(result)
            if sheet:
                try: sheet.record_source(s,result,grouped[s["group"]],expected[s["group"]])
                except Exception as exc:
                    result["store_error"]=True; result["reason"]+="; 이력 쓰기/재조회 오류 "+db_error(exc)
        except Exception as exc:
            result={"company":s["company"],"group":s["group"],"day":s["day"],"status":"실행 오류","found":"미확인","details":"미확인","saved":"미확인","duplicates":0,"reason":db_error(exc),"store_error":True}
        reports.append(result)
        Path(args.report).write_text(json.dumps(reports if args.show_candidates else [public_result(x) for x in reports],ensure_ascii=False,indent=2),encoding="utf-8")
        print(s["company"],result["status"],"found",result["found"],"saved",result["saved"],"detail",result["details"],"|",result["reason"][:300],flush=True)
        if args.show_candidates:
            for c in result.get("candidates",[]): print("CAND "+json.dumps([c[1],c[3],c[8],c[10],c[12],c[14],c[18].rsplit(" | ",1)[-1]],ensure_ascii=False),flush=True)
            for c in result.get("review",[]): print("SKIP "+json.dumps([result["company"],norm(c["title"])[:70],c["reason"]],ensure_ascii=False),flush=True)
    if not selected:
        Path(args.report).write_text("[]",encoding="utf-8")
    return exit_code(reports)
if __name__=="__main__": sys.exit(main())
