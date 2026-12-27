"""Fields of 고용24 and 한국장애인고용공단 postings, read from the visible page text.

Both sites carry no JobPosting data. 고용24 prints fixed table headings; the agency's
posts are free text whose bullets and field names differ from branch to branch."""
import re

SPACE = re.compile(r"\s+")


def _between(text, start, stop, limit=900):
    m = re.search(start + r"\s*(.*?)\s*(?:" + stop + ")", text, re.S)
    return SPACE.sub(" ", m[1]).strip()[:limit] if m else ""


# 고용24's own occupation name says what the job is; keywords in a title also match cleaners and guards.
IT_OCCUPATION = re.compile(r"소프트웨어|정보\s*시스템|\bIT\b|데이터베이스|데이터\s*(?:시스템|분석|엔지니어)|빅데이터|인공지능|네트워크|웹\s*(?:개발|엔지니어|프로그래|운영)|프로그래머"
                           r"|정보\s*보안|정보\s*보호|(?:컴퓨터|서버|클라우드)\s*시스템|시스템\s*(?:엔지니어|운영자|개발)|모바일\s*(?:앱|애플리케이션)")


def experience(value):
    """'경력 (최소 2년 이상)' and a bare '경력' both refuse new graduates."""
    years = re.search(r"(\d+)\s*년", value)
    if "관계없음" in value or "무관" in value: return "경력 관계없음"
    if "신입" in value: return "신입" + (" 경력" if "경력" in value else "")
    if years: return f"경력 {years[1]}년 이상"
    return "경력직 채용" if "경력" in value else value


def work24(body, label=""):
    """{} when the page does not have the current layout."""
    company = _between(body, r"기업명", r"업종|기업규모|설립연도", 90)
    if not company:
        return {}
    title = _between(body, r"인쇄하기 채용정보 (?:기업정보 )?", r"조회수", 260)
    if title.startswith(company): title = title[len(company):].strip()
    title = re.sub(r"^(?:대기업|중견기업|중소기업|공공기관|강소기업|외국계기업)\s+(?=\S)", "", title)
    occupation = _between(body, r"\s모집 직종", r"관련 직종", 120)
    people = _between(body, r"\s장애인 채용 인원 (?=\d)", r"모집 직종", 80)
    m = re.search(r"\s경력 ((?:관계없음|신입|경력|무관).{0,40}?) 학력 (.{1,40}?) 자격 면허", body)
    closing = _between(body, r"접수 마감일", r"고용24 입사지원|접수 방법", 60)
    return dict(company=company, title=title or label, occupation=occupation,
                jd=(_between(body, r"\s모집요강 직무내용", r"더보기 접기 모집 인원|모집 인원,장애인 채용 인원") + (" 모집 직종 " + occupation if occupation else "")).strip(),
                # Experience goes last: "경력 2년 이상 학력무관" would read as "경력 … 무관".
                qual=" ".join(x for x in ("학력 " + m[2] if m else "", people, experience(m[1]) if m else "") if x),
                location=re.sub(r"(?<=[\d)])\s+\d+$", "", _between(body, r"\s근무 예정지 (?!,)", r"지도 보기|인근 전철역", 150)),
                kind=_between(body, r"\s고용 형태 (?!,)", r"임금 조건", 60), closing="수시" if "채용시까지" in closing else closing,
                posted=_between(body, r"\s채용공고 등록일시 (?=20)", r"인증기관", 30))


FIELDS = {
    "company": r"사업체명|사업장명|기업명|회사명|업체명",
    "role": r"채용\s?직무|모집\s?직무|모집\s?직종|직무\s?내용|담당\s?업무|주요\s?업무|업무\s?내용|직무",
    "qual": r"지원\s?자격|응시\s?자격|(?:필수\s?)?자격\s?요건|우대\s?사항",
    "location": r"근무지|근무\s?장소",
    "kind": r"고용\s?형태",
    "": r"근무\s?시간|근로\s?시간|근로\s?기간|근로\s?조건|근무\s?조건|근무\s?형태|근무일|휴무일|급여|채용\s?인원|선발\s?인원|모집\s?인원|복리\s?후생|편의\s?시설|작업\s?환경|전형|제출\s?서류"
        r"|지원\s?방법|접수\s?방법|접수처|모집\s?기간|접수\s?기간|계약\s?기간|지원\s?마감일|마감일|선발\s?방법|유의\s?사항|기타\s?사항|채용\s?관련|채용\s?문의|문의",
}
FIELD = re.compile(r"(?:^|(?<=\s))(?:[○◦●■▶▷ㅇ\-*※]|\d{1,2}\.|[①-⑩])\s*(?:" + "|".join(f"(?P<f{i}>{p})" for i, p in enumerate(FIELDS.values()))
                   + r"|(?P<level>학력|경력)(?=\s*[:：]))[^:：\s○]{0,8}(?:\s?(?:및|/)\s?\S{2,6})?\s*[:：]?")


def kead(body):
    m = re.search(r"등록일\s+20\d\d[-.]\d\d?[-.]\d\d?\s*(.*?)\s*(?:이전 게시물|채용정보 게시판 목록 이동|$)", body, re.S)
    text = m[1] if m else ""
    out = {k: [] for k in FIELDS}
    found = list(FIELD.finditer(text))
    for a, b in zip(found, [*found[1:], None]):
        value = SPACE.sub(" ", text[a.end():b.start() if b else len(text)]).strip()
        if a["level"]:
            out["qual"].append(a["level"] + " " + value)
            continue
        name = next(k for i, k in enumerate(FIELDS) if a[f"f{i}"])
        if value: out[name].append(value)
    if not out["company"]:
        return {}
    company = re.split(r"\s[-–*]\s|\((?=[^)]*(?:시|구|로|길)\s)", out["company"][0])[0].strip()[:60]
    qual = " ".join(out["qual"])[:700] + (" 장애인만 채용" if re.search(r"장애인만\s*채용", text) else "")
    return dict(company=company, jd=" ".join(out["role"])[:900], qual=qual.strip(), location=(out["location"] or [""])[0][:150], kind=(out["kind"] or [""])[0][:90])
