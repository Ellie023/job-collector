"""Posting list of the Samsung group's career site, shared by every affiliate.

An affiliate's own page there is a company profile without postings. A group-wide posting is
titled "3급 신입사원 채용" and covers many roles, so what is found here goes to the review queue."""
import datetime as dt
import html
import re
from urllib.parse import urlencode

HOME = "https://www.samsungcareers.com/hr/"
LIST = HOME + "list.data"
# Units as the site names them: "삼성전자 DS부문" belongs here, "삼성전자판매" is another company.
AFFILIATES = {"삼성SDS": r"삼성\s*SDS", "삼성전자": r"삼성전자(?:\s*D[SX]\s*부문)?", "삼성전기": r"삼성전기"}
MAX_PAGES = 20


class BoardError(ValueError):
    """Unexpected list markup. Messages are fixed text, safe for public logs."""


def _text(pattern, block):
    m = re.search(pattern, block, re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m[1]))).strip() if m else ""


def _day(value):
    try:
        return dt.date(*map(int, value.split("."))).isoformat()
    except ValueError:
        return ""


def parse(page):
    """(postings, declared total, declared pages)"""
    tag = re.search(r"<input\b[^>]*\bdivCnt\b[^>]*>", page)
    count = {k: re.search(k + r'="([\d,]+)"', tag[0]) for k in ("data-value", "data-max")} if tag else {}
    if not count or not all(count.values()):
        raise BoardError("삼성 목록 형식 변경")
    out = []
    for block in re.split(r"<li\b[^>]*>", page)[1:]:
        number = re.search(r'<a\b[^>]*data-value="([\d,]+)"', block)
        company, title = _text(r'<p class="company">(.*?)</p>', block), _text(r'<h3 class="title">(.*?)</h3>', block)
        if not (number and company and title):
            continue
        number = number[1].replace(",", "")
        days = [_day(x) for x in re.findall(r"20\d\d\.\d\d\.\d\d", _text(r'class="period">(.*?)</span>', block))]
        out.append(dict(number=number, company=company, title=title, url=HOME + "?no=" + number,
                        career=_text(r'<p class="info">\s*<span>(.*?)</span>', block), posted=days[0] if days else "",
                        deadline=days[1] if len(days) > 1 else "", roles=[_text(r"(.*)", x) for x in re.findall(r'class="flag grey">(.*?)</span>', block, re.S)]))
    return out, *(int(count[k][1].replace(",", "")) for k in ("data-value", "data-max"))


def openings(post, company):
    """(open postings of one affiliate, whole list received). post(url, form) returns the page text."""
    seen = {}; total = None
    for page in range(1, MAX_PAGES + 1):
        rows, total, last = parse(post(LIST, urlencode({"currentPageNo": page, "intNo": 0, "strVal": "", "strTxt": "", "strKey": "", "strCompany": "",
                                                       "strType": "", "strOrderBy": "", "strEntity": ""})))
        seen.update((r["number"], r) for r in rows)
        if not rows or page >= last:
            break
    return [r for r in seen.values() if re.fullmatch(AFFILIATES[company], r["company"], re.I)], len(seen) == total


def experienced_only(row):
    return "경력" in row["career"] + row["title"] and not re.search(r"신입|인턴|무관", row["career"] + row["title"])


def note(row):
    """Why a person has to open it, with the facts that the list itself states."""
    roles = ", ".join(row["roles"])
    return ("통합 공고: 모집 직무·자격 직접 확인; " + f"구분 {row['career'] or '미기재'}; 접수 {row['posted'] or '미확인'}~{row['deadline'] or '미확인'}"
            + (f"; 직무 {roles[:300]}" if roles else ""))
