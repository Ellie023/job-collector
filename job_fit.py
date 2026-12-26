"""One job-fit rule for the platform and deep collectors: 상, 중, or not our kind of work.

A single word is not evidence: '서버' is also restaurant floor staff, '인프라' civil works,
and '시스템' often just part of the employer's name. The title decides; the body only helps
when the title is too general."""
import re

I=re.I
# Work that is not IT, whatever technology the title mentions.
NOT_OURS=(
    ("영업·마케팅",re.compile(r"영업|세일즈|마케팅|마케터|사업\s*(?:기획|개발|전략|제휴)|\bsales\b|\bmarket(?:ing|er)\b|business development|account (?:executive|manager|strategist)",I)),
    ("외식·매장",re.compile(r"서빙|바리스타|주방|조리|캐셔|레스토랑|매장\s*(?:관리|판매|직원)",I)),
    ("토목·설비·생산",re.compile(r"토목|건축|플랜트|육가공|용접|생산(?:직|관리|기술)?|설비|기계(?!\s*학습)|냉동|공조|\bcooling\b|\bUPS\b|\bBMS\b|보호\s*계전기|\bPLC\b|지그\s*설계|장비\s*설계|로켓|발사체|터보\s*펌프|하네스|현장\s*(?:서비스|시공)|조립|셋팅|field service|packaging|assembly|product quality|manufacturing engineer|mechanical engineer|electrical engineer",I)),
    ("반도체·소재",re.compile(r"회로\s*설계|\bRTL\b|\bMMIC\b|\bRF\b|물질|의약|화학",I)),
    ("경비·점검",re.compile(r"출동|경비|보안\s*(?:직(?!무)|요원)|순찰|점검\s*(?:요원|원)")),
    ("사무·금융",re.compile(r"사무|경영\s*지원|총무|회계|인사(?!이트)|입력|라벨링|펀드\s*운용|구매|에디터")),
)
# '영업 관리 시스템 개발자' builds software for sales; it is not a sales job.
BUILDS=re.compile(r"(?:영업|마케팅|세일즈|생산(?:관리)?|설비|회계|인사|구매|총무|사무|의약|화학|건축|기계|매장)[^/,|·&()\[\]]{0,8}?(?:시스템|플랫폼|솔루션|소프트웨어|S/?W|데이터|자동화)[^/,|·&()\[\]]{0,6}?(?:개발|운영|엔지니어|백엔드|구축)",I)
ROLE=re.compile(r"(?<!연구)(?<!연구 )(?<!사업)(?<!사업 )개발|엔지니어(?!링)|백엔드|아키텍|프로그래머|\b(?:engineer|developer|backend|devops|sre|architect)\b",I)
PARTS=re.compile(r"[/,|·&()\[\]+]|\s(?:및|또는)\s")
CORE=re.compile(r"백\s*엔드|back[- ]?end|\bBE\b|서버|\bserver\b|클라우드|\bcloud\b|인프라|\binfra(?:structure)?\b|플랫폼\s*(?:개발|운영|엔지니어)|\bplatform engineer|dev(?:sec)?ops|\bSRE\b|시스템\s*(?:엔지니어|운영|관리|프로그래머)|\bsystems? engineer|네트워크\s*(?:엔지니어|운영|관리|구축)|\bnetwork engineer|가상화|스토리지|쿠버네티스|kubernetes|분산\s*(?:시스템|처리)|리눅스|\blinux\b",I)
# Tools count only in the body, where two different signals are needed.
BODY=re.compile(CORE.pattern+r"|\b(?:docker|aws|fastapi|spring|postgresql|redis|kafka|terraform)\b",I)
# Watching or repairing servers, and security products: related, but not the target role.
WATCH=re.compile(r"\bOP\b|(?<![A-Za-z])OP(?![A-Za-z])|관제|모니터링",I)
HARDWARE=re.compile(r"\bH/?W\b|하드웨어|유지\s*보수|기술\s*지원|헬프\s*데스크",I)
SECURITY=re.compile(r"취약점|모의\s*해킹|보안\s*(?:솔루션|제품|컨설팅|진단|관제)|엔드포인트|end\s*point",I)
OTHER_FIELD=re.compile(r"로봇|로보틱스|robot|임베디드|embedded|펌웨어|firmware",I)
ADJACENT=re.compile(r"웹|앱|모바일|프론트|풀\s*스[택텍]|데이터|\b(?:web|app|mobile|front[- ]?end|full[- ]?stack|data|AI|ML|LLM|QA|test)\b|(?<![A-Za-z])AI(?![A-Za-z])|보안|테스트",I)
TECH=re.compile(r"백\s*엔드|서버|클라우드|인프라|(?<!연구)(?<!연구 )개발|엔지니어(?!링)|시스템|네트워크|보안|취약점|해킹|데이터|자동화|테스트|아키텍|소프트웨어|프로그래머|임베디드|펌웨어|전산|정보화|정보\s*(?:통신|보호|기술)|기술\s*지원|플랫폼|가상화|스토리지|로봇|머신\s*러닝|딥\s*러닝|풀\s*스[택텍]|(?<![A-Za-z])(?:AI|ML|SW|S/W|IT|IDC|QA|ERP|M365|LLM|BE|DB|OP)(?![A-Za-z])|\b(?:SRE|DevOps|MLOps|backend|back-end|software|engineer(?:ing)?|developer|development|cloud|platform|technical|security|network|data|infra(?:structure)?|architect|server|system|tech|test(?:ing)?)\b",I)
LEGAL=re.compile(r"\(주\)|㈜|주식회사|\(유\)|유한회사|\(재\)|\(사\)")

def without_company(title,company):
    """The employer's own name says nothing about the job."""
    title=LEGAL.sub(" ",title or "")
    name=LEGAL.sub(" ",company or "").strip()
    if len(name)>=2: title=re.sub(r"\s*".join(map(re.escape,name.split())),"  ",title,flags=I)
    return title

def excluded(title):
    """Reason when the whole title is other work; '' when any listed role is a technical one."""
    title=re.sub(r"\([A-Z0-9/]{1,8}\)"," ",title) # '회로설계(RTL) 엔지니어' is one role.
    title=BUILDS.sub(" 개발 ",title)
    why=next((name for name,p in NOT_OURS if p.search(title)),"")
    if why and any(ROLE.search(x) and not any(p.search(x) for _,p in NOT_OURS) for x in PARTS.split(title)): return ""
    return why

NO_EVIDENCE="기술 직무 근거 부족"
def judge(title,company="",body=""):
    """(fit, reason): fit is 상, 중 or None."""
    text=without_company(title,company)
    why=excluded(text)
    if why: return None,"비기술 업무: "+why
    signals={re.sub(r"\s","",x).casefold() for x in BODY.findall(body or "")}
    if not TECH.search(text):
        # e.g. '2026년 하반기 수시채용': only a clearly technical body can vouch for it.
        return ("중","") if len(signals)>=2 else (None,NO_EVIDENCE)
    if WATCH.search(text) or SECURITY.search(text) or OTHER_FIELD.search(text): return "중",""
    if HARDWARE.search(text) and not re.search(r"개발|백엔드|클라우드",text): return "중",""
    if CORE.search(text): return "상",""
    if ROLE.search(text) and not ADJACENT.search(text) and len(signals)>=2: return "상",""
    return "중",""
