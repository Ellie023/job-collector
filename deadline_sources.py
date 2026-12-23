"""Public JSON listings that the employers' own career sites (and Jumpit) load.

Each adapter returns (jobs, complete). complete is True only when every record the
listing itself declares was received. Jobs are JobPosting-shaped dicts, with:
  _id     posting number at the source
  _entry  False when the source explicitly says prior experience is required
Naive timestamps are read as KST only here, for Korean employers' own sites.
"""
import datetime as dt
import re
import time
from urllib.parse import urlencode

KST = dt.timezone(dt.timedelta(hours=9))
KOREA = re.compile(r"korea|seoul|bundang|pangyo|gyeonggi|incheon|한국|서울|경기|인천|분당|판교|성남", re.I)
MAX_PAGES = 80


class ListingError(ValueError):
    """Unexpected listing shape. Messages are fixed text, safe for public logs."""


def kst_iso(value):
    """'2026.12.31 10:00:00' or '2026-12-31T10:00:00' as aware ISO; bare dates stay dates."""
    text = str(value or "").strip()
    m = re.fullmatch(r"(20\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?)?", text)
    if not m:
        return None
    try:
        day = dt.date(*map(int, m.group(1, 2, 3)))
        if m[4] is None:
            return day.isoformat()
        hour, minute, second = int(m[4]), int(m[5]), int(m[6] or 0)
        if hour == 24 and minute == second == 0:
            day, hour = day + dt.timedelta(days=1), 0
        return dt.datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=KST).isoformat()
    except ValueError:
        return None


def posting(number, title, url, company, deadline, *, status=None, kind="", text="", place="", korea=True, posted="", entry=None):
    return {"_id": str(number), "_entry": entry, "title": str(title or "").strip(), "url": url,
            "validThrough": deadline, "jobStatus": status, "datePosted": posted, "employmentType": kind,
            "identifier": {"value": str(number)}, "hiringOrganization": {"name": company},
            "description": " ; ".join(x for x in (kind, text) if x),
            "jobLocation": {"address": {"addressCountry": "KR" if korea else "OTHER", "addressLocality": place or "미확인"}}}


def items(data, *path):
    for key in path:
        data = data.get(key) if isinstance(data, dict) else None
    if not isinstance(data, list):
        raise ListingError("목록 응답 형식 변경")
    return data


def paged(load, step=1, start=0):
    """load(cursor) -> (records, total). Stops at total, an empty page or repeated records."""
    seen, total = {}, None
    cursor = start
    for _ in range(MAX_PAGES):
        records, total = load(cursor)
        fresh = {k: v for k, v in records if k not in seen}
        seen.update(fresh)
        if not fresh or len(seen) >= total:
            break
        cursor += step
        time.sleep(.2)
    # A popularity-sorted listing shifts while it is read; sweep once more for the few missed.
    if total and .8 * total <= len(seen) < total:
        cursor, received = start, 0
        for _ in range(MAX_PAGES):
            records, total = load(cursor)
            seen.update((k, v) for k, v in records if k not in seen)
            received += len(records)
            if not records or len(seen) >= total or received >= total:
                break
            cursor += step
            time.sleep(.2)
    return list(seen.values()), total is not None and len(seen) == total


def naver(base, affiliate):
    def adapter(get, company):
        def load(first):
            data = get(base + "/rcrt/loadJobList.do?" + urlencode({"annoId": "", "sw": "", "subJobCdArr": "", "sysCompanyCdArr": "",
                       "empTypeCdArr": "", "entTypeCdArr": "", "workAreaCdArr": "", "firstIndex": first}))
            return [(str(x["annoId"]), x) for x in items(data, "list")], int(data["totalSize"])
        records, complete = paged(load, step=10)
        jobs = []
        for x in records:
            if str(x.get("sysCompanyCdNm", "")).strip().upper() != affiliate:
                continue  # The shared portal also carries other group companies.
            career = str(x.get("entTypeCdNm") or "")
            kind = {"정규": "정규직", "계약": "계약직"}.get(x.get("empTypeCdNm"), str(x.get("empTypeCdNm") or ""))
            jobs.append(posting(x["annoId"], x.get("annoSubject"), f"{base}/rcrt/view.do?annoId={x['annoId']}", company,
                kst_iso(x.get("endYmdTime")), status="open" if str(x.get("stateCdNm", "")).startswith("채용진행중") else None,
                kind=kind, text=" ; ".join([career, str(x.get("classCdNm") or ""), str(x.get("subJobCdNm") or "")]),
                posted=(kst_iso(x.get("staYmdTime")) or "")[:10], entry=False if career == "경력" else None))
        return jobs, complete
    return adapter


def kakao(get, company):
    def load(page):
        data = get("https://careers.kakao.com/public/api/job-list?" + urlencode({"skillSet": "", "page": page, "company": "KAKAO",
                   "part": "TECHNOLOGY", "employeeType": "", "keyword": ""}))
        return [(str(x["realId"]), x) for x in items(data, "jobList")], int(data["totalJobCount"])
    records, complete = paged(load, start=1)
    return [posting(x["realId"], x.get("jobOfferTitle"), f"https://careers.kakao.com/jobs/{x['realId']}", company, kst_iso(x.get("endDate")),
                status="closed" if x.get("closeFlag") is True else "open" if x.get("statusCode") == "PROGRESS" else None,
                kind=str(x.get("employeeTypeName") or ""), text=str(x.get("qualification") or ""), place=str(x.get("locationName") or ""),
                posted=str(x.get("regDate") or "")[:10], entry=False if re.search(r"\(경력\)", str(x.get("jobOfferTitle"))) else None)
            for x in records], complete


def woowahan(get, company):
    def load(page):
        data = get("https://career.woowahan.com/w1/recruits?" + urlencode({"category": "jobGroupCodes:BA005001", "recruitCampaignSeq": 0,
                   "jobGroupCodes": "BA005001", "page": page, "size": 21, "sort": "updateDate,desc"}))
        return [(str(x["recruitNumber"]), x) for x in items(data, "data", "list")], int(data["data"]["totalSize"])
    records, complete = paged(load)
    return [posting(x["recruitNumber"], x.get("recruitName"), f"https://career.woowahan.com/recruitment/{x['recruitNumber']}/detail", company,
                None if x.get("isUnlimitedEndDate") else kst_iso(x.get("recruitEndDate")), posted=str(x.get("recruitOpenDate") or "")[:10],
                entry=False if (x.get("careerRestrictionMinYears") or 0) > 0 else None) for x in records], complete


def line(get, company):
    data = get("https://careers.linecorp.com/page-data/ko/jobs/page-data.json")
    listing = data.get("result", {}).get("data", {}).get("allStrapiJobs", {})
    edges = items(listing, "edges")
    jobs = []
    for x in (e["node"] for e in edges):
        if not (x.get("publish") and x.get("is_public")) or not any(c.get("name") == "LINE Plus" for c in x.get("companies") or []):
            continue
        kind = " ".join(k.get("name", "") for k in x.get("employment_type") or [])
        cities = ", ".join(c.get("name", "") for c in x.get("cities") or [])
        jobs.append(posting(x["strapiId"], x.get("title"), f"https://careers.linecorp.com/ko/jobs/{x['strapiId']}", company, x.get("end_date"),
            kind={"Full-time": "정규직", "Intern": "인턴", "Internship": "인턴", "Temporary": "계약직"}.get(kind, kind),
            place=cities, korea=bool(KOREA.search(cities)), posted=str(x.get("start_date") or "")[:10]))
    return jobs, len(edges) == listing.get("totalCount")


def greenhouse(url, key="jobs"):
    def adapter(get, company):
        data = get(url)
        records = items(data, key)
        jobs = []
        for x in records:
            meta = {str(m.get("name")): m.get("value") for m in x.get("metadata") or []}
            def field(part):
                return next((v for k, v in meta.items() if part in k and v not in (None, "", [])), None)
            if field("미노출") is True:
                continue
            deadline = x.get("application_deadline") or kst_iso(field("클로징 일자"))
            clock = re.search(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)", str(field("클로징 시각") or ""))
            if deadline and len(deadline) == 10 and clock:
                deadline = kst_iso(f"{deadline} {clock[1]}:{clock[2]}") or deadline
            place = str((x.get("location") or {}).get("name") or "")
            kind = str(field("Employment_Type") or field("Employment Type") or "")
            career = str(field("Prior Experience") or "")
            jobs.append(posting(x["id"], x.get("title"), x.get("absolute_url"), company, deadline, kind=kind, text=career,
                place=place, korea=bool(KOREA.search(place)), posted=str(x.get("first_published") or "")[:10],
                entry=False if career == "경력" else None))
        total = (data.get("meta") or {}).get("total", len(records))
        return jobs, len(records) == total
    return adapter


def jumpit(get, company):
    def load(page):
        data = get("https://jumpit-api.saramin.co.kr/api/positions?" + urlencode({"sort": "popular", "highlight": "false", "page": page}))
        return [(str(x["id"]), x) for x in items(data, "result", "positions")], int(data["result"]["totalCount"])
    records, complete = paged(load, start=1)
    out = []
    for x in records:
        place = x.get("locations")
        place = ", ".join(map(str, place)) if isinstance(place, list) else str(place or "")
        out.append(posting(x["id"], x.get("title"), f"https://jumpit.saramin.co.kr/position/{x['id']}", str(x.get("companyName") or ""),
            None if x.get("alwaysOpen") else kst_iso(x.get("closedAt")), text="신입 지원 가능" if x.get("newcomer") else "", place=place,
            entry=bool(x.get("newcomer"))))
    return out, complete


GH = "https://boards-api.greenhouse.io/v1/boards/"
# name: (adapter, API hosts, extra public posting hosts, aliases)
LISTINGS = {
    "네이버": (naver("https://recruit.navercorp.com", "NAVER"), {"recruit.navercorp.com"}, set(), ["NAVER"]),
    "네이버클라우드": (naver("https://recruit.navercloudcorp.com", "NAVER CLOUD"), {"recruit.navercloudcorp.com"}, {"recruit.navercorp.com"}, ["NAVER Cloud", "네이버 클라우드"]),
    "카카오": (kakao, {"careers.kakao.com"}, set(), ["Kakao"]),
    "라인플러스": (line, {"careers.linecorp.com"}, set(), ["LINE Plus", "라인 플러스", "LINE플러스"]),
    "우아한형제들": (woowahan, {"career.woowahan.com"}, set(), []),
    "토스": (greenhouse("https://api-public.toss.im/api/v3/ipd-eggnog/career/jobs", "success"), {"api-public.toss.im"}, {"toss.im", "www.toss.family"}, ["비바리퍼블리카", "Toss"]),
    "당근": (greenhouse(GH + "daangn/jobs"), {"boards-api.greenhouse.io"}, {"about.daangn.com", "careers.daangn.com", "team.daangn.com"}, ["당근마켓"]),
    "쿠팡": (greenhouse(GH + "coupang/jobs"), {"boards-api.greenhouse.io"}, {"www.coupang.jobs"}, ["Coupang"]),
    "점핏": (jumpit, {"jumpit-api.saramin.co.kr"}, {"jumpit.saramin.co.kr"}, []),
}
