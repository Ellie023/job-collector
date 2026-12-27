"""Public JSON listings that the employers' own career sites (and Jumpit) load.

Each adapter returns (jobs, complete). complete is True only when every record the
listing itself declares was received. Jobs are JobPosting-shaped dicts, with:
  _id     posting number at the source
  _entry  False when the source explicitly says prior experience is required
  _text   the full posting text when the listing itself carries it, else ""
  _career the listing's own career field ("신입", "경력무관", ...), "" when it has none
Naive timestamps are read as KST only here, for Korean employers' own sites.
"""
import datetime as dt
import html
import os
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


def posting(number, title, url, company, deadline, *, status=None, kind="", text="", place="", korea=True, posted="", entry=None, career="", body=""):
    return {"_id": str(number), "_entry": entry, "_career": "경력무관" if career == "무관" else career, "_text": body, "title": str(title or "").strip(), "url": url,
            "validThrough": deadline, "jobStatus": status, "datePosted": posted, "employmentType": kind,
            "identifier": {"value": str(number)}, "hiringOrganization": {"name": company},
            "description": " ; ".join(x for x in (kind, text) if x),
            "jobLocation": {"address": {"addressCountry": "KR" if korea else "OTHER", "addressLocality": place or "미확인"}}}


def plain(text):
    """HTML or escaped HTML as text that keeps its line breaks, which separate requirements."""
    text = re.sub(r"<(?:br|/?(?:p|li|ul|ol|div|h\d))\b[^>]*>", "\n", html.unescape(str(text or "")), flags=re.I)
    return html.unescape(re.sub(r"</?[a-z][^>]*>", " ", text, flags=re.I)).strip()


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
                posted=(kst_iso(x.get("staYmdTime")) or "")[:10], entry=False if career == "경력" else None, career=career))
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
                posted=str(x.get("regDate") or "")[:10], entry=False if re.search(r"\(경력\)", str(x.get("jobOfferTitle"))) else None,
                body="\n".join(f"{head}\n{part}" for head, key in (("담당업무", "workContentDesc"), ("지원자격", "qualification")) if (part := plain(x.get(key)))))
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
                entry=False if career == "경력" else None, career=career,
                body=plain(x.get("content") or field("Job Description"))))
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


SARAMIN_ERRORS = {"1": "API 키 누락", "2": "API 키 무효", "3": "요청 값 오류", "4": "일일 호출 한도 초과"}
SARAMIN_PAGES = 40


def saramin(get, company, today=None):
    """Official Saramin job-search API: IT roles in deadline order, through D+2.

    The key travels in the query string, so callers must never print the URL.
    complete needs the declared ascending order to hold and the window's end to be reached."""
    key = os.getenv("SARAMIN_API_KEY", "").strip()
    if not key:
        raise ListingError("키 미등록")
    today = today or dt.datetime.now(KST).date()
    last = today + dt.timedelta(days=2)
    jobs, previous, received, complete = {}, 0, 0, False
    for page in range(SARAMIN_PAGES):
        data = get("https://oapi.saramin.co.kr/job-search?" + urlencode({"access-key": key, "job_mid_cd": 2, "sort": "da",
                   "fields": "posting-date", "start": page, "count": 110}))
        if isinstance(data, dict) and "jobs" not in data:
            result = data.get("result") if isinstance(data.get("result"), dict) else data
            raise ListingError(SARAMIN_ERRORS.get(str(result.get("code")), "오류 응답"))
        records = items(data, "jobs", "job")
        received += len(records)
        ordered = True
        for x in records:
            stamp = int(x.get("expiration-timestamp") or 0)
            ordered = ordered and stamp >= previous
            previous = max(previous, stamp)
            closes = dt.datetime.fromtimestamp(stamp, KST)
            if not today <= closes.date() <= last:
                continue
            position = x.get("position") or {}
            def name(field):
                value = position.get(field)
                return html.unescape(str(value.get("name") or "")) if isinstance(value, dict) else html.unescape(str(value or ""))
            level = str((position.get("experience-level") or {}).get("code"))
            firm = str((x.get("close-type") or {}).get("code")) == "1"  # Others close when filled.
            detail = (x.get("company") or {}).get("detail") or x.get("company") or {}
            number = str(x["id"])
            job = posting(number, name("title"), f"https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx={number}",
                html.unescape(str(detail.get("name") or "")), closes.isoformat() if firm else None,
                status="open" if str(x.get("active")) == "1" else "closed", kind=name("job-type"), text=name("experience-level"),
                place=name("location"), posted=str(x.get("posting-date") or "")[:10], entry=level in {"0", "1", "3"})
            job["labelOnly"] = True  # No JD in the API: reported for review, never saved from here.
            jobs[number] = job
        if not ordered:
            break
        if received >= int(data["jobs"].get("total") or 0) or (records and dt.datetime.fromtimestamp(previous, KST).date() > last):
            complete = True
            break
        if not records:
            break
        time.sleep(.2)
    return list(jobs.values()), complete


CAREER = {"newcomer": "신입", "irrelevant": "경력무관", "experienced": "경력"}
NINEHIRE_KIND = {"full_time": "정규직", "contractor": "계약직", "intern": "인턴", "part_time": "파트타임", "freelancer": "프리랜서"}

def ninehire(base, company_id, own=None):
    """Career sites built on ninehire (메가존클라우드, 베스핀글로벌), all pages.

    own keeps one employer of a site that also lists its affiliates."""
    def adapter(get, company):
        def load(page):
            data = get(f"{base}/_backend/identity-access/homepage/recruitments?" + urlencode({"companyId": company_id, "page": page, "countPerPage": 10, "order": "created_at_desc"}))
            return [(str(x["addressKey"]), x) for x in items(data, "results")], int(data["count"])
        records, complete = paged(load, start=1)
        out = []
        for x in records:
            if own and not re.search(own, str((x.get("affiliation") or {}).get("title") or "")):
                continue
            career = x.get("career") or {}
            years = career.get("range") or {}
            # "경력 0~8년" does not say prior experience is required, so it is left for review.
            required = career.get("type") == "experienced" and bool(years.get("over"))
            places = [str(p.get("addressName") or p.get("placeName") or "") for p in x.get("jobLocations") or []]
            is_open = x.get("status") == "in_progress" and x.get("jobPostingIsActive") is not False and (x.get("reception") or {}).get("canSubmit") is not False
            out.append(posting(x["addressKey"], x.get("externalTitle") or x.get("title"), f"{base}/job_posting/{x['addressKey']}", company, x.get("endAt"),
                status="open" if is_open else "closed", kind=", ".join(NINEHIRE_KIND.get(k, k) for k in x.get("employmentType") or []),
                text=CAREER.get(career.get("type"), ""), place="; ".join(places), korea=not places or any("대한민국" in p or KOREA.search(p) for p in places),
                posted=str(x.get("createdAt") or "")[:10], entry=False if required else None, career=CAREER.get(career.get("type"), "")))
        return out, complete
    return adapter


RECRUITER_CAREER = {"NEW_CAREER": "신입·경력", "NEW": "신입", "INTERNSHIP": "인턴", "CAREER": "경력"}
RECRUITER_API = "https://api-recruiter.recruiter.co.kr/position/"

def recruiter(site):
    """Career sites on recruiter.co.kr (스마일샤크). The prefix header names the site, as its own page does."""
    def adapter(get, company):
        headers = {"prefix": site}
        def load(page):
            data = get(RECRUITER_API + "v1/jobflex", headers=headers, body={"pageableRq": {"page": page, "size": 50, "sort": ["CREATED_DATE_TIME"]},
                "filter": {"keyword": "", **{k: [] for k in ("tagSnList", "jobGroupSnList", "careerTypeList", "regionSnList", "submissionStatusList", "openStatusList", "resumeLanguageTypeList")}}})
            return [(str(x["positionSn"]), x) for x in items(data, "list")], int(data["pagination"]["totalCount"])
        records, complete = paged(load, start=1)
        out = []
        for x in records:
            number, career = str(x["positionSn"]), RECRUITER_CAREER.get(x.get("careerType"), "")
            is_open = x.get("submissionStatus") == "IN_SUBMISSION" and x.get("openStatus") == "OPEN"
            text = ""
            if is_open and career != "경력":
                try:
                    text = plain(get(RECRUITER_API + "v2/jobflex/" + number, headers=headers).get("jobDescription"))
                except Exception:
                    text = ""  # The collector then reports the posting text as unread.
            out.append(posting(number, x.get("title"), f"https://{site}/career/jobs/{number}", company, kst_iso(x.get("endDateTime")),
                status="open" if is_open else "closed", text=career, posted=str(x.get("startDateTime") or "")[:10],
                entry=False if career == "경력" else None, career=career, body=text))
        return out, complete
    return adapter


NHN = "https://careers.nhn.com"
NHN_CAREER = {"B001": "경력무관", "B002": "신입", "B003": "경력"}

def nhn(get, company):
    """Group career site; the listing carries every affiliate, and company picks one.

    totalCount is only the size of the page, so the end is proven by a page that is not full."""
    seen, received, size, ended = {}, 0, 30, False
    for page in range(MAX_PAGES):
        records = items(get(f"{NHN}/v1/job-postings?" + urlencode({"intensive-recruiting": "", "page": page, "size": size})), "result")
        seen.update((str(x["id"]), x) for x in records)
        received += len(records)
        if len(records) < size:
            ended = True
            break
        time.sleep(.2)
    out = []
    for number, x in seen.items():
        if (x.get("corporation") or {}).get("name") != company:
            continue
        kind, career = str((x.get("employeeType") or {}).get("name") or ""), NHN_CAREER.get((x.get("careerType") or {}).get("cd"), "")
        is_open, end, text = x.get("finishYn") == "N" and x.get("postingYn") == "Y", str(x.get("postingEndDatetime") or ""), ""
        if is_open and career != "경력":
            try:
                parts = get(f"{NHN}/v1/job-postings/{number}")["result"]["jobPostingContentsItems"]
                text = plain("<br>".join(str(t) for p in parts for t in (p.get("title"), *(p.get("contents") or []), p.get("footer")) if t))
            except Exception:
                text = ""  # The collector then reports the posting text as unread.
        out.append(posting(number, x.get("name"), f"{NHN}/recruits/{number}", company, None if end.startswith("2999") else kst_iso(end),
            status="open" if is_open else "closed", kind={"정규": "정규직", "계약": "계약직"}.get(kind, kind),
            text=" ; ".join([career, *dict.fromkeys(str(s.get("name")) for s in x.get("jobSeries") or [])]),
            korea=str((x.get("corporation") or {}).get("regionCd") or "KR").upper() == "KR", posted=str(x.get("postingStaDatetime") or "")[:10],
            entry=False if career == "경력" else None, career=career, body=text))
    # An empty board is not credible for the whole group; repeats mean the pages shifted while read.
    return out, ended and bool(seen) and len(seen) == received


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
    # The site also lists affiliates; sources.json covers 메가존클라우드 itself.
    "메가존클라우드": (ninehire("https://career.megazone.com", "f3b6f7b0-94a2-11ec-990c-a70e6ab23542", r"^메가존클라우드"), {"career.megazone.com"}, set(), ["MegazoneCloud", "Megazone Cloud"]),
    "베스핀글로벌": (ninehire("https://bespinglobalrecruit.ninehire.site", "88c2a790-ac89-11ef-a560-bf5ce29a44e4"), {"bespinglobalrecruit.ninehire.site"}, set(), ["Bespin Global"]),
    "스마일샤크": (recruiter("smileshark.recruiter.co.kr"), {"api-recruiter.recruiter.co.kr"}, {"smileshark.recruiter.co.kr"}, ["SmileShark"]),
    "NHN Cloud": (nhn, {"careers.nhn.com"}, set(), ["NHN클라우드", "엔에이치엔클라우드"]),
    "사람인": (saramin, {"oapi.saramin.co.kr"}, {"www.saramin.co.kr", "m.saramin.co.kr"}, []),
    "점핏": (jumpit, {"jumpit-api.saramin.co.kr"}, {"jumpit.saramin.co.kr"}, []),
}
