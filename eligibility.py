"""Hard requirements that exclude a February 2027 graduate without work experience.

check() returns ("", "") when nothing conflicts, ("제외", reason) for a clear conflict and
("검토", reason) when the wording needs a person. Preferred qualifications are ignored."""
import html
import re

GRADUATION = (2027, 2)
HEAD = r"(?:우대\s*(?:사항|조건|자격)|자격\s*요건|지원\s*자격|필수\s*(?:자격|사항|요건)|주요\s*업무|담당\s*업무|preferred qualifications|nice to have|(?:basic|minimum|required) qualifications)"
PREFERRED_HEAD = re.compile(r"^\W*(?:우대\s*(?:사항|조건|자격)|preferred qualifications|nice to have)", re.I)
OTHER_HEAD = re.compile(r"^\W*"+HEAD, re.I)
PREFERRED = re.compile(r"우대|선호|preferred|a plus\b", re.I)
DEGREE = re.compile(r"(?:석사|박사|석[·/]?박사)\s*(?:학위)?\s*(?:이상|필수|소지|취득|졸업|학위자|\(?예정)|(?:master'?s|ph\.?d\.?|doctoral)\s*(?:degree)?\s*(?:is\s*)?(?:required|or higher)", re.I)
BACHELOR = re.compile(r"학사|대졸|학력\s*무관|bachelor|\bBS\b", re.I)
EXPERIENCE = re.compile(r"경력\s*[:：(]?\s*[1-9]\d*\s*년?\s*(?:차)?\s*(?:이상|필수|↑|[~∼～–-]\s*\d+\s*년)|[1-9]\d*\s*년\s*(?:차\s*)?이상[^\n]{0,25}(?:경력|경험)|경력(?:직|자)?\s*(?:필수|만\s*지원)|신입\s*(?:은|는)?\s*(?:지원\s*)?(?:불가|제외)", re.I)
NEW_REFUSED = re.compile(r"신입\s*(?:은|는)?\s*(?:지원\s*)?(?:불가|제외)")
OPEN_TO_NEW = re.compile(r"신입\s*(?:[·/,~∼～+&]|또는|및|이거나|혹은)|(?:[·/,]|또는|및|혹은)\s*신입|신입도?\s*(?:지원\s*)?가능|경력\s*(?:무관|0)|entry.level|new.grad", re.I)
ONLY_GRADUATED = re.compile(r"졸업\s*예정자?\s*(?:는|은)?\s*(?:지원\s*)?(?:불가|제외)|(?:기\s*졸업자|졸업자|졸업한\s*(?:자|분))\s*(?:만|에\s*한)")
DATE = re.compile(r"(?:(20\d{2})\s*(?:년|[./-])|(?<!\d)['’]?(2\d|3[0-5])\s*년(?!\s*이상))\s*(?:(\d{1,2})\s*월?)?((?:\s*[,/·]\s*\d{1,2}\s*월)*)")


def segments(text):
    """Requirement lines only. HTML blocks, bullets and inline section headings all end a line."""
    text = html.unescape(str(text or ""))
    text = re.sub(r"<(?:br|/?(?:p|li|ul|ol|div|h\d|tr|dt|dd))\b[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub("("+HEAD+")", r"\n\1", text, flags=re.I)
    preferred = False
    for line in re.split(r"[\n\r;•]|\.\s+(?=\D)", text):
        line = re.sub(r"\s+", " ", line).strip()
        if not line:
            continue
        if OTHER_HEAD.match(line):
            preferred = bool(PREFERRED_HEAD.match(line))
        if not preferred and not PREFERRED.search(line):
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

def check(title, description=""):
    unclear = ""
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
