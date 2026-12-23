"""Hard requirements that exclude a February 2027 graduate without work experience.

check() returns ("", "") when nothing conflicts, ("제외", reason) for a clear conflict and
("검토", reason) when the wording needs a person. Preferred qualifications are ignored."""
import html
import json
import re
from functools import lru_cache
from pathlib import Path

GRADUATION = (2027, 2)
REQUIRED_SECTION = r"(?:자격\s*요건|지원\s*자격|필수\s*(?:자격|사항|요건)|(?:basic|minimum|required) qualifications)"
NON_REQUIREMENT_SECTION = r"(?:about (?:the company|us|the team)|company (?:overview|profile|introduction)|our values|recruitment process|회사\s*소개|기업\s*소개|팀\s*소개|복리후생|채용\s*절차|전형\s*절차)"
HEAD = r"(?:우대\s*(?:사항|조건|자격)|"+REQUIRED_SECTION+r"|주요\s*업무|담당\s*업무|preferred qualifications|nice to have|(?:key |job )?responsibilities|what you(?:'ll| will) do|"+NON_REQUIREMENT_SECTION+r")"
PREFERRED_HEAD = re.compile(r"^\W*(?:우대\s*(?:사항|조건|자격)|preferred qualifications|nice to have)", re.I)
REQUIRED_HEAD = re.compile(r"^\W*"+REQUIRED_SECTION, re.I)
NON_REQUIREMENT_HEAD = re.compile(r"^\W*"+NON_REQUIREMENT_SECTION, re.I)
OTHER_HEAD = re.compile(r"^\W*"+HEAD, re.I)
PREFERRED = re.compile(r"우대|선호|preferred|a plus\b", re.I)
DEGREE = re.compile(r"(?:석사|박사|석[·/]?박사)\s*(?:학위)?\s*(?:이상|필수|소지|취득|졸업|학위자|\(?예정)|(?:master'?s|ph\.?d\.?|doctoral)\s*(?:degree)?\s*(?:is\s*)?(?:required|or higher)", re.I)
BACHELOR = re.compile(r"학사|대졸|학력\s*무관|bachelor|\bBS\b", re.I)
EXPERIENCE = re.compile(r"경력\s*[:：(]?\s*[1-9]\d*\s*년?\s*(?:차)?\s*(?:이상|필수|↑|[~∼～–-]\s*\d+\s*년)|[1-9]\d*\s*년\s*(?:차\s*)?이상[^\n]{0,25}(?:경력|경험)|경력(?:직|자)?\s*(?:필수|만\s*지원)|신입\s*(?:은|는)?\s*(?:지원\s*)?(?:불가|제외)", re.I)
NEW_REFUSED = re.compile(r"신입\s*(?:은|는)?\s*(?:지원\s*)?(?:불가|제외)")
OPEN_TO_NEW = re.compile(r"신입\s*(?:[·/,~∼～+&]|또는|및|이거나|혹은)|(?:[·/,]|또는|및|혹은)\s*신입|신입도?\s*(?:지원\s*)?가능|경력\s*(?:무관|0)|entry.level|new.grad", re.I)
ONLY_GRADUATED = re.compile(r"졸업\s*예정자?\s*(?:는|은)?\s*(?:지원\s*)?(?:불가|제외)|(?:기\s*졸업자|졸업자|졸업한\s*(?:자|분))\s*(?:만|에\s*한)")
DATE = re.compile(r"(?:(20\d{2})\s*(?:년|[./-])|(?<!\d)['’]?(2\d|3[0-5])\s*년(?!\s*이상))\s*(?:(\d{1,2})\s*월?)?((?:\s*[,/·]\s*\d{1,2}\s*월)*)")


def _section_segments(text):
    """Non-preferred lines, retaining whether a required section is active."""
    text = html.unescape(str(text or ""))
    text = re.sub(r"<(?:br|/?(?:p|li|ul|ol|div|h\d|tr|dt|dd))\b[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub("("+HEAD+")", r"\n\1", text, flags=re.I)
    preferred = False
    required = False
    for line in re.split(r"[\n\r;•]|\.\s+(?=\D)", text):
        line = re.sub(r"\s+", " ", line).strip()
        if not line:
            continue
        if OTHER_HEAD.match(line):
            preferred = bool(PREFERRED_HEAD.match(line))
            required = bool(REQUIRED_HEAD.match(line))
        if not preferred and not PREFERRED.search(line):
            yield line, required

def segments(text):
    """Requirement lines only. HTML blocks, bullets and inline section headings all end a line."""
    for line, _ in _section_segments(text):
        yield line

def graduation(line):
    """'' fine, '제외' certain conflict, '검토' unclear."""
    line = re.sub(r"졸업\s*(?:앨범|작품|사진|식)", "", line)
    if "졸업" not in line:
        return ""
    if ONLY_GRADUATED.search(line) and not re.search(r"예정자?\s*(?:포함|가능)|(?:및|또는|/)\s*졸업\s*예정", line):
        dates = []
    else:
        dates = [m for m in DATE.finditer(line) if 2000 <= _year(m) <= 2099 and _near(line, m)]
        if not dates:
            return ""
    if not dates:
        return "제외"
    months = []
    for m in dates:
        listed = [int(x) for x in re.findall(r"\d{1,2}", (m[3] or "")+" "+(m[4] or ""))]
        months += [(_year(m), x) for x in listed if 1 <= x <= 12] or [(_year(m), 1), (_year(m), 12)]
    first, last = min(months), max(months)
    if re.search(r"졸업(?:예정)?[자생]?\s*(?:은|는)?\s*(?:지원\s*)?(?:제외|불가)", line):
        return "검토"
    if re.search(r"이전|까지|이내|전까지", line) and len(dates) == 1:
        return "" if GRADUATION <= last else "제외"
    if re.search(r"이후|부터", line) and len(dates) == 1:
        return "" if first <= GRADUATION else "제외"
    if GRADUATION in months or (len(months) > 1 and first <= GRADUATION <= last and (re.search(r"[~∼～–]|부터", line) or not dates[0][3])):
        return ""
    # Every date named lies before graduation and the range is closed.
    return "제외" if last < GRADUATION and len(months) > 1 and re.search(r"[~∼～–]", line) else "검토"

def _year(m):
    return int(m[1]) if m[1] else 2000+int(m[2])

def _near(line, m):
    # A joining or application date elsewhere in the line says nothing about graduation.
    after = line[m.end():m.end()+22]
    if re.match(r"[\s\d일()까지부터이전후내,.월화수목금토]{0,14}(?:입사|입소|근무|출근|접수|지원\s*마감)", after):
        return False
    before = line[max(0, m.start()-14):m.start()]
    return bool(re.match(r"(?:(?!입사|입소|근무|접수|지원|채용).)*?졸업", after)) or bool(re.search(r"졸업[^,./]{0,10}$", before))

def graduation_check(*texts):
    """check() limited to graduation dates, for collectors with their own career and degree rules."""
    kinds = {graduation(line) for text in texts for line in segments(text)}
    if "제외" in kinds:
        return "제외", "졸업 시기 불일치"
    return ("검토", "졸업 시기 조건 확인 필요") if "검토" in kinds else ("", "")

# "3+ years", "at least 2 years", "2-4 years". The lower bound decides, so "0-2 years" is fine.
YEARS = re.compile(r"(?<![\d.])(?<!\d[-–~])(?<!\d [-–~] )(\d{1,2})\s*(?:\+|or more)?\s*(?:(?:[-–—~]|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b", re.I)
ENGLISH_REQUIRED = re.compile(r"\bat least\b|\bmin(?:imum|\.)|\brequir|\bmust\b|\d\s*\+|\bor more\b|^\W*\d", re.I)

def employer_experience(line):
    """Experience attributed to the employer or team is not an applicant qualification."""
    return bool(re.search(r"\b(?:our|the)\s+(?:company|team|organization|employees|founders)\s+(?:has|have|brings?|possesses?|with)\b", line, re.I)) and not re.search(
        r"\b(?:you|applicants?|candidates?)\s+(?:must|need|should|are required)\b", line, re.I)

def english_experience(line, required_section=False):
    if employer_experience(line) or not re.search(r"\bexperience\b", line, re.I) or not (required_section or ENGLISH_REQUIRED.search(line)) or OPEN_TO_NEW.search(line):
        return False
    return any(int(m[1]) >= 1 and not re.search(r"(?:up to|at most|no more than|less than|under|within|maximum(?: of)?)\s*$", line[:m.start()], re.I)
               for m in YEARS.finditer(line))

def experience_check(title, *texts):
    """English experience requirements. A junior title contradicts them, so a person decides."""
    if not any(english_experience(line, required) for text in (title, *texts) for line, required in _section_segments(text)):
        return "", ""
    junior = re.search(r"신입|인턴|\b(?:intern(?:ship)?|junior)\b", str(title or ""), re.I) or OPEN_TO_NEW.search(str(title or ""))
    junior = junior or any(OPEN_TO_NEW.search(line) and not NEW_REFUSED.search(line) for text in texts for line in segments(text))
    return ("검토", "신입·경력 조건 상충") if junior else ("제외", "경력 필수")

EQUIVALENT = re.compile(r"준하는|상응하는|동등한|또는|혹은|or equivalent", re.I)

def degree_check(*texts):
    """A graduate degree requirement; an accepted equivalent needs a person to judge."""
    kinds = {"검토" if EQUIVALENT.search(line) else "제외" for text in texts for line in segments(text)
             if DEGREE.search(line) and not BACHELOR.search(line)}
    return ("제외", "석·박사 필수") if "제외" in kinds else ("검토", "석사 이상 또는 동등 경험 확인 필요") if kinds else ("", "")

def strictest(*results):
    """The first '제외', else the first '검토', else ("", "")."""
    return next((r for kind in ("제외", "검토") for r in results if r[0] == kind), ("", ""))

METRO = re.compile(r"서울|경기|인천|수도권|재택|성남|분당|판교|과천|수원|부천|고양시|용인|안양|광명|하남|김포|화성시|동탄|평택|안산|의정부|파주|시흥|군포|구리시|남양주|의왕|이천시|안성시|양주시|오산시|송도"
                   r"|\b(?:Seoul|Gyeonggi|Incheon|Pangyo|Bundang|Seongnam|Suwon|remote)\b", re.I)
PROVINCES = re.compile(r"부산|대구|광주|대전|울산|세종|강원|충북|충남|충청|전북|전남|전라|경북|경남|경상|제주"
                       r"|\b(?:Busan|Daegu|Gwangju|Daejeon|Ulsan|Sejong|Gangwon|Chungcheong|Jeolla|Gyeongsang|Jeju)", re.I)
METRO_REGION = re.compile(r"서울|경기|인천|수도권|\b(?:Seoul|Gyeonggi|Incheon)\b", re.I)
REMOTE = re.compile(r"재택|\bremote\b", re.I)
NOT_REMOTE = re.compile(r"재택\s*(?:근무\s*)?(?:불가|없음)|\b(?:not remote|no remote)\b", re.I)
PLACE_SEPARATOR = re.compile(r"[;|/\n]|,(?=\s*(?:"+METRO_REGION.pattern+"|"+PROVINCES.pattern+"))", re.I)
KOREA = {"KR", "KOR", "KOREA", "SOUTH KOREA", "REPUBLIC OF KOREA", "대한민국", "한국"}
SIZE = re.compile(r"(?:기업\s*(?:형태|구분|규모)|회사\s*규모)\s*[:：]?\s*")
SIZE_VALUE = re.compile(r"(?:\d{1,4}\s*대기업|대기업|중견기업|중소기업|소기업|스타트업)(?=$|[\s,;/|()·])")
SIZE_RELATION = re.compile(r"^\s*\(?\s*(?:계열사|계열회사|자회사|협력사|고객사)")
OTHER_SIZE_OWNER = re.compile(r"(?:고객사|협력사|발주사|거래처|관계사|모회사|자회사|계열사|원청사)(?:의|\s*정보)?[\s:：·/-]*$", re.I)
SIZE_QUALIFIER = re.compile(r"^\s*\(([^()]*)\)")

def address_country(address):
    country = address.get("addressCountry") or ""
    return str(country.get("name", "") if isinstance(country, dict) else country).strip().upper()

def address_text(address):
    region = " ".join(str(address.get(k) or "") for k in ("addressRegion", "addressLocality"))
    street = str(address.get("streetAddress") or "")
    # A generic region/country or ambiguous locality must not hide a province
    # explicitly provided in the work street address.
    if not region.strip() or (street and not (METRO_REGION.search(region) or PROVINCES.search(region))
                              and (METRO_REGION.search(street) or PROVINCES.search(street))):
        region = street
    return " ".join(region.split())

def job_places(job):
    """Korean workplaces of a JobPosting. Without a country the address itself must name a Korean region."""
    places = job.get("jobLocation") or []
    out = []
    for place in [places] if isinstance(places, dict) else places if isinstance(places, list) else []:
        address = place.get("address") if isinstance(place, dict) else None
        if not isinstance(address, dict):
            continue
        country = address_country(address)
        text = address_text(address)
        if text and (country in KOREA or not country and (METRO.search(text) or PROVINCES.search(text))):
            out.append(text)
    return list(dict.fromkeys(out))

def company_size(text):
    """'large' or 'small' from an explicit company-size field; "" when absent or contradictory."""
    text = str(text or "")
    kinds = set()
    for label in SIZE.finditer(text):
        if OTHER_SIZE_OWNER.search(text[:label.start()]):
            continue
        rest = text[label.end():]
        # Only a value immediately after the field counts; never search nearby
        # recommendation/qualification text. Adjacent values can be conflicting.
        while (value := SIZE_VALUE.match(rest)):
            rest = rest[value.end():]
            if SIZE_RELATION.match(rest):
                # The relationship may instead introduce the next, foreign-owner field.
                next_label = SIZE.search(rest)
                separate_field = next_label and OTHER_SIZE_OWNER.fullmatch(rest[:next_label.start()].strip())
                if not separate_field:
                    break  # A group/customer relationship does not prove employer size.
            kinds.add("large" if value[0].endswith("대기업") or value[0]=="중견기업" else "small")
            # Parenthesized qualifiers must not hide a second, contradictory field value.
            while (qualifier := SIZE_QUALIFIER.match(rest)):
                nested = SIZE_VALUE.match(qualifier[1].strip())
                if nested and not SIZE_RELATION.match(qualifier[1].strip()[nested.end():]):
                    kinds.add("large" if nested[0].endswith("대기업") or nested[0]=="중견기업" else "small")
                rest = rest[qualifier.end():]
            rest = rest.lstrip(" \t\r\n,;/|·")
    return kinds.pop() if len(kinds) == 1 else ""

@lru_cache(maxsize=1)
def _targets():
    root = Path(__file__).parent
    core = json.loads((root/"sources.json").read_text(encoding="utf-8"))
    deep = json.loads((root/"deep_sources.json").read_text(encoding="utf-8"))
    return [s["company"] for s in core]+[s["company"] for s in deep if s.get("large") or s.get("named") or s.get("global")]

@lru_cache(maxsize=2048)
def targeted(company):
    """Employers this repository collects by name, wherever the job is."""
    from job_identity import same_employer
    # Match an explicit corporate suffix without changing shared duplicate identity rules.
    company = re.sub(r"\s+corp(?:oration)?\.?$", "", str(company or "").strip(), flags=re.I)
    return any(same_employer(company, name) for name in _targets())

def metro_location(location):
    """Use an explicit province before an ambiguous locality such as Songdo."""
    for part in PLACE_SEPARATOR.split(str(location or "")):
        if REMOTE.search(part) and not NOT_REMOTE.search(part):
            return True
        metro, province = METRO_REGION.search(part), PROVINCES.search(part)
        if metro or province:
            if metro and (not province or metro.start() < province.start()):
                return True
        elif METRO.search(REMOTE.sub("", part)):
            return True
    return False

def region_check(location, company, size=""):
    """Outside the capital area only large and mid-sized employers are saved; an unknown size waits for review."""
    if not str(location or "").strip() or metro_location(location) or size == "large" or targeted(company):
        return "", ""
    return ("제외", "수도권 외 중소기업") if size == "small" else ("검토", "수도권 외 근무지: 기업 규모 확인 필요")

FIXED_TERM = re.compile(
    r"\bfixed[- ]term\s+(?:role|position|appointment|employment|assignment|job|contract|of\s+\d+)"
    r"|\btemporary\s+(?:role|position|appointment|employment|assignment|job|contract)"
    r"|\b(?:employment|job type|employment type)\s*[:：]\s*(?:fixed[- ]term|temporary)\b"
    r"|(?:고용형태|근무형태|채용형태)\s*[:：]?\s*(?:계약직|기간제)"
    r"|\b(?:employment|contract|appointment)\s+(?:period|duration|term)\s*[:：]\s*\d+\s*[- ]?\s*(?:months?|years?)\b"
    r"|(?:고용|계약|근무)\s*기간\s*[:：]?\s*\d+\s*(?:개월|년)", re.I)

def fixed_term(*texts):
    """Explicit employment wording, not incidental 'temporary' work tasks."""
    for text in texts:
        for line in segments(text):
            for match in FIXED_TERM.finditer(line):
                prefix = line[:match.start()]
                if re.search(r"(?:\bnot(?:\s+an?)?|\bno|\bnon[- ]|\brather than|\bexperience\s+(?:in|with|as)(?:\s+an?)?)\s*$", prefix, re.I):
                    continue
                return True
    return False

def employment_kind(value, *posting_text):
    """Explicit fixed-term evidence takes precedence over FULL_TIME hours."""
    text = " ".join(map(str, value)) if isinstance(value, list) else str(value or "")
    if re.search(r"인턴|\bintern(?:ship)?\b", text, re.I):
        return "인턴"
    if re.search(r"계약|기간제|contract|temporary|fixed[- ]term", text, re.I) or fixed_term(*posting_text):
        return "계약직"
    return "정규직" if re.search(r"정규직|full[_ -]?time|permanent", text, re.I) else ""

def check(title, description=""):
    kind, unclear = experience_check(title, description)
    if kind == "제외":
        return kind, unclear
    lines = [*segments(title), *segments(description)]
    for line in lines:
        if DEGREE.search(line) and not BACHELOR.search(line):
            return "제외", "석·박사 필수"
        if NEW_REFUSED.search(line):
            return "제외", "경력 필수"
        if EXPERIENCE.search(line) and not OPEN_TO_NEW.search(line):
            if "신입" not in line:
                return "제외", "경력 필수"
            unclear = unclear or "신입·경력 조건 상충"
        kind = graduation(line)
        if kind == "제외":
            return "제외", "졸업 시기 불일치"
        unclear = unclear or ("졸업 시기 조건 확인 필요" if kind else "")
    return ("검토", unclear) if unclear else ("", "")
