"""Public Korean career boards added to daily collection. No generic group-board fallback."""
import json
import re
import datetime as dt
import urllib.parse
import urllib.request

import deep_adapters
import job_fit
from deadline_sources import KST, ListingError, items, kst_iso, paged, plain, posting

AX = re.compile(r"SK\s*(?:주식회사|inc\.?)\s*\(AX\)", re.I)
TECH = re.compile(r"전산|정보보호|정보통신|(?<![a-z])(?:IT|ICT|DX|SRE|DevSecOps|MLOps|S/W|QA|DBA)(?![a-z])|보안|인프라|데이터|백엔드|클라우드", re.I)
SECTIONS = re.compile(r"자격\s*(?:요건|사항|조건)|(?:지원|필수)\s*(?:자격|조건|경험|요건)|주요\s*업무|담당\s*(?:업무|직무)|이런\s*분|필요\s*역량|우대\s*사항|requirements?|qualifications?", re.I)


def technical_role(job):
    title = job_fit.without_company(job["title"],job["hiringOrganization"]["name"])
    if re.search(r"인재\s*(?:풀|DB|등록)|talent pool|인재 상시등록",title,re.I): return False
    return bool((job_fit.TECH.search(title) or TECH.search(title) or re.search(r"신입.{0,20}(?:공채|공개\s*채용|사원\s*모집|채용)",title)) and not job_fit.excluded(title))


def public(url, form=None):
    """Public HTML/JSONP or the SK board's form-encoded, read-only search."""
    headers = {"User-Agent": "CareerMonitor/1.0 (public job links; low frequency)", "Accept-Language": "ko-KR"}
    data = urllib.parse.urlencode(form).encode() if form is not None else None
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=20) as r:
        if urllib.parse.urlsplit(r.geturl()).netloc != urllib.parse.urlsplit(url).netloc:
            raise ListingError("목록 도메인 변경")
        raw = r.read(8_000_001)
        if len(raw) > 8_000_000:
            raise ListingError("목록 크기 초과")
        return raw.decode(r.headers.get_content_charset() or "utf-8")


def offer(company, number, title, url, *, career="", end=None, **fields):
    if not str(number or "").strip() or not str(title or "").strip():
        raise ListingError("공고 번호/제목 누락")
    job = posting(number, title, url, company, kst_iso(end), career=career,
                  entry=False if career in ("경력", "경력사원", "경력직", "전문경력", "Experienced", "EXPERIENCED") else None,
                  **fields)
    if job["validThrough"] and job["validThrough"][:10] < dt.datetime.now(KST).date().isoformat():
        job["jobStatus"] = "closed"
    return job


def posco(src, get):
    root = "https://recruit.posco.com/h22a01-recruit/H22A1000/"
    def load(page):
        query = urllib.parse.urlencode(dict(rowCount=10, pageSize=10, currPage=page, offset=(page-1)*10,
            SEARCH_TYPE="", SEARCH_ORDER="s1", SEARCH_KEYWORD="", SEARCH_COMP="", SEARCH_VALUE=""))
        data = get(root+"list?"+query)
        return [(str(x["HR_AFTC_MRG_ADOP_NTIC_ID"]), x) for x in items(data, "recuList")], int(data["summary"][0]["TOT_CNT"])
    rows, complete = paged(load, start=1)
    jobs = []
    for x in rows:
        if re.sub(r"\s", "", x["COMPANY_NAME"]).upper() != "포스코DX":
            continue
        n = str(x["HR_AFTC_MRG_ADOP_NTIC_ID"])
        def detail(n=n):
            d = get(root+"find?GCS_COMP_CODE=&HR_AFTC_MRG_ADOP_NTIC_ID="+n+"&CURURL=")
            if d.get("COMPANY_NAME") != "포스코DX": raise ListingError("상세 법인 불일치")
            return plain(d.get("DOC_CONT"))  # Image-only notices remain unread, never prove eligibility.
        job = offer(src["company"], n, x["HR_AFTC_MRG_ADOP_NTIC_SUJX"], src["url"].replace("1000.html", "1001.html?id=")+n,
                    career=x["HR_AFTC_MRG_ADOP_CLTA_TP_TP_NM"], end=x.get("END_ACTIVE_DATE"))
        job["_detail"] = detail
        jobs.append(job)
    return jobs, complete


def lotte(src, get):
    # The affiliate filter can show a group-wide count. Match every group card, then filter by its employer.
    raw = public(src["url"])
    total = re.search(r"전체\s*\(\s*(\d+)\s*\)", raw)
    cards = re.split(r'class="job-card-group"', raw)[1:]
    jobs = []
    seen = set()
    for card in cards:
        card = card.split("</li>", 1)[0]
        employer = re.search(r'class="cmp-name"[^>]*>([^<]+)', card)
        anchor = re.search(r'href="(/apply/announcement/detail/(\d+))"[^>]*>(.*?)</a>', card, re.S)
        if not employer or not anchor: raise ListingError("롯데 공고 카드 형식")
        seen.add(anchor[2])
        if employer[1].strip() != src["company"]: continue
        kind = re.search(r'class="ico-bage-anncmtype">([^<]+)', card)
        end = re.search(r"~\s*(20\d\d\.\d\d\.\d\d)", card)
        jobs.append(offer(src["company"], anchor[2], plain(anchor[3]), urllib.parse.urljoin(src["url"], anchor[1]),
                          career=kind[1].strip() if kind else "", end=end[1] if end else None))
    if not cards and not (total and int(total[1])==0 and "no-data-container" in raw):
        raise ListingError("롯데 목록 미확인")
    return jobs, bool(total and int(total[1]) == len(seen) == len(cards))


def shinsegae(src, get):
    base = "https://job.shinsegae.com/api/rcrut"
    data = get(base+"?coCd=IC0")
    if data.get("resultCode") != "0000": raise ListingError("신세계 목록 응답")
    rows = items(data, "body")
    jobs = []
    for x in rows:
        if x["coCd"] != "IC0": continue
        n = str(x["pbancBscNo"])
        def detail(n=n):
            row = get(base+"/"+n)["body"]
            if row["coCd"] != "IC0" or str(row["pbancBscNo"]) != n:
                raise ListingError("신세계 상세 소속 불일치")
            return "\n".join(plain(row.get(k)) for k in ("rcrtSectCn", "dutyInfoCn"))
        job = offer(src["company"], n, x["pbancNm"], src["url"]+"/detail/"+n,
                    career=x.get("rcrutSeNm") or "", end=x.get("rcptEndDt"))
        job["_detail"] = detail
        jobs.append(job)
    # A zero header is a placeholder even when the board returns posts.
    total = data.get("header", {}).get("totalRecords")
    return jobs, bool(total and len(rows) == int(total) and len(jobs) == len(rows))


def kt(src, get):
    data = get("https://recruit.kt.com/api/recruit?currentPage=1&pageSize=200&isInProgress=true&isContainsContents=true")
    if data.get("isSuccess") is not True: raise ListingError("KT 공식 검색 실패")
    jobs = []
    for x in items(data, "data"):
        if re.sub(r"\s", "", x["company"]).lower() != "ktds": continue
        n = str(x["recruitNoticeSn"])
        jobs.append(offer(src["company"], n, x["recruitNoticeName"], src["url"]+"/"+n,
                          career=x.get("recruitClassName") or "", end=x.get("receiveEndDatetime"),
                          body=plain(x.get("contents")), status="closed" if x.get("isTimeOver") else None))
    return jobs, False  # the site publishes one capped list, no overall count


def cj(src, get):
    url = "https://recruit.cj.net/recruit/ko/common/common/jobListInfo.fo?"
    def load(page):
        query = urllib.parse.urlencode(dict(COMPANY="E10", BUSINESS_UNIT="E10BU", ZZ_TARGET_1="",
                                            ROWNO=10, PAGENO=page, TOTAL_COUNT=total[0], ZZ_TITLE=""))
        raw = public(url+query).strip()
        # JSONP without a callback on the corporate board. Never evaluate JavaScript.
        m = re.fullmatch(r"null\((\[.*\])\);?", raw, re.S)
        if not m: raise ListingError("CJ 목록 형식")
        rows = json.loads(m[1])
        if not rows: raise ListingError("CJ 전체 건수 미확인")
        total[0] = int(rows[0]["TOTAL_COUNT"])
        if total[0] == 0: return [], 0
        return [(str(x["ZZ_JO_NUM"]), x) for x in rows], total[0]
    total = [1]
    rows, complete = paged(load, start=1)
    jobs = []
    for x in rows:
        if x["COMPANY"] != "E10": continue
        n = str(x["ZZ_JO_NUM"])
        name = "detail" if n.isdigit() else "bestDetail"
        link = f"https://recruit.cj.net/recruit/ko/recruit/recruit/{name}.fo?zz_jo_num={n}"
        career = {"A":"신입","B":"경력","C":"인턴","E":"신입·경력"}.get(x.get("ZZ_TARGET_1"), "")
        jobs.append(offer(src["company"], n, x["ZZ_TITLE"], link, career=career, end=x.get("ZZ_END_DT")))
    return jobs, complete


def sk(src, get):
    # SK Careers returns all notices in one search, then reveals twenty at a time in the UI.
    data = json.loads(public(src["url"]+"/GetRecruitList", dict(sort=2, searchText="", corpCode="",
                              jobRole="", recruitType="", workingType="", workingRegion="")))
    if data.get("success") is not True: raise ListingError("SK Careers 응답 실패")
    rows = items(data, "list")
    jobs = []
    for x in rows:
        name = plain(x["corpName"]).strip()
        if not name: raise ListingError("SK 채용 법인 누락")
        if AX.fullmatch(name): name = "SK AX"
        n = str(x["noticeID"])
        if not re.fullmatch(r"[A-Za-z0-9_-]+", n): raise ListingError("SK 공고 번호")
        career = {"무관":"경력무관","Entry-Level":"신입","Any Experience Level":"경력무관"}.get(x["recruitType"], x["recruitType"])
        end = re.sub(r"(\d+)년\s*(\d+)월\s*(\d+)일.*", r"\1-\2-\3", x["end"])
        title = plain(x["title"])
        role = plain(x.get("jobRole") or "").strip()
        if role and not job_fit.TECH.search(title) and not TECH.search(title) and re.match(r"^(?:IT|ICT|SW|AI|Data|데이터|정보통신|보안|인프라)(?:/|$)",role,re.I):
            title = f"[{role}] {title}"
        jobs.append(offer(name, n, title, src["url"]+"/Detail/"+n, career=career, end=end,
                          place=x.get("workingArea") or "", kind=x.get("workingType") or ""))
    return jobs, len({j["url"] for j in jobs}) == int(data["totalCount"]) == len(rows)


def autoever(src, get):
    raw = public(src["url"])
    match = re.search(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', raw, re.S)
    if not match: raise ListingError("현대오토에버 공고 목록 미확인")
    queries = json.loads(match[1])["props"]["pageProps"]["dehydratedState"]["queries"]
    rows = next(q["state"]["data"] for q in queries if q["queryKey"] == ["openings"] and q["state"]["status"] == "success")
    jobs = []
    for x in rows:
        n = str(x["openingId"])
        roles = x["openingJobPosition"]["openingJobPositions"]
        careers = {r["jobPositionCareer"]["careerType"] for r in roles if r.get("jobPositionCareer")}
        career = "경력" if roles and len(roles) == len([r for r in roles if r.get("jobPositionCareer")]) and careers == {"EXPERIENCED"} else ""
        if "NEW" in careers: career = "신입"
        jobs.append(offer(src["company"], n, x["title"], urllib.parse.urljoin(src["url"], "/ko/o/"+n),
                          career=career, end=x.get("dueDate")))
    links = set(re.findall(r'href="/ko/o/(\d+)"', raw))
    return jobs, bool(rows and len(links)==len(jobs) and {j["_id"] for j in jobs} == links)


def dunamu(src, get):
    raw = public(src["url"])
    # Cross-check visible links with the board's own embedded inventory, not menu links.
    links = set(re.findall(r'href="/detail/(\d+)"', raw))
    marker = '"jobNoticeResponses":'
    data = raw.replace('\\"', '"')
    if marker not in data: raise ListingError("두나무 목록 미확인")
    rows, _ = json.JSONDecoder().raw_decode(data.split(marker, 1)[1].lstrip())
    jobs = []
    for x in rows:
        n = str(x["id"])
        if not n.isdigit(): raise ListingError("두나무 공고 번호")
        career = {"EXPERIENCED":"경력","NEW":"신입","INTERN":"인턴"}.get(x.get("experienceLevel"), "")
        if x.get("employmentType") == "INTERN": career = "인턴"
        jobs.append(offer(src["company"], n, x["name"], src["url"]+"detail/"+n, career=career))
    return jobs, bool(rows and len(links)==len(jobs) and {j["_id"] for j in jobs} == links)


def bank(src, get):
    def read(url, accept="", timeout=20, limit=None, body=None):
        return json.dumps(get(url, timeout=timeout, body=body)), url
    items_, complete = deep_adapters.kakaobank(src, {}, read)
    jobs = []
    for url, title, info in items_:
        job = offer(src["company"], info["number"], title, url, end=info["deadline"], posted=info["posted"])
        job["_detail"] = info["_detail"]
        jobs.append(job)
    return jobs, complete


BOARDS = {"포스코DX": posco, "롯데이노베이트": lotte, "신세계I&C": shinsegae, "KT DS": kt,
          "현대오토에버": autoever, "CJ올리브네트웍스": cj, "두나무": dunamu, "카카오뱅크": bank, "SK그룹": sk}


NAMES = frozenset(BOARDS)


def listing(src, request):
    hosts = {urllib.parse.urlsplit(src["url"]).hostname, *src.get("hosts", [])}
    jobs, complete = BOARDS[src["company"]](src, lambda url, **kw: request(url, hosts, **kw))
    for job in jobs:
        if not re.fullmatch(r"[A-Za-z0-9_-]+",job["_id"]): raise ListingError("상세 식별자 형식")
        parsed = urllib.parse.urlsplit(job["url"])
        if (parsed.scheme != "https" or parsed.netloc not in hosts or not re.search(src["detail"], job["url"])
            or not job["title"] or (src["company"] != "SK그룹" and job["hiringOrganization"]["name"] != src["company"])):
            raise ListingError("공식 채용사/상세 링크 불일치")
    return jobs, complete


def description(job, browser, fetch, render):
    """Do not mistake generic menus or image-only ads for readable requirements."""
    text = job["_text"]
    if job.get("_detail"):
        more = job["_detail"]()
        if isinstance(more, dict):
            text = more["text"]
            if more.get("location"): job["jobLocation"]["address"]["addressLocality"] = more["location"]
            if more.get("employment"): job["employmentType"] = more["employment"]
        else:
            text = more
    if not job.get("_detail") and (not text or len(text)<100 or not SECTIONS.search(text)):
        text = article(job,fetch(job["url"]))
        if browser and not text:
            text = article(job,render(job["url"]))
    text = str(text or "").strip()
    return text if len(text) >= 100 and SECTIONS.search(text) else ""


def article(job, page):
    """Keep only this posting. Menu links, other roles and consent text are not qualifications."""
    lines = [re.sub(r"\s+", " ", line).strip() for line in page.body if line.strip()]
    host = urllib.parse.urlsplit(job["url"]).hostname
    title = re.sub(r"\s+", "", job["title"]).casefold()
    def matches(line):
        return title in re.sub(r"\s+", "", line).casefold()
    if host == "www.skcareers.com":
        # The actual job is above the title, followed by unrelated cards.
        if not any(matches(line) for line in lines): return ""
        employer = job["hiringOrganization"]["name"]
        actual = next((lines[i+1] for i,t in enumerate(lines[:-1]) if t in ("회사","Company","채용 회사")), "")
        if AX.fullmatch(actual): actual = "SK AX"
        if not actual: return ""
        if re.sub(r"\s","",actual).casefold() != re.sub(r"\s","",employer).casefold(): return ""
        start = next((i+1 for i,t in enumerate(lines) if t in ("About the job","직무 소개","직무소개")), None)
        if start is None: return ""
        end = next((i for i in range(start,len(lines)) if matches(lines[i]) or lines[i] in ("기타사항","같은 지역 공고 더 보기","Recruiting Process")),len(lines))
        lines = lines[start:end]
    else:
        start = next((i for i,t in enumerate(lines) if matches(t)), None)
        if start is None: return ""
        lines = lines[start:]
        if host == "recruit.cj.net" and "CJ올리브네트웍스" not in " ".join(lines[:10]): return ""
        if host == "recruit.lotte.co.kr" and "롯데이노베이트" not in " ".join(lines[:3]): return ""
        if host in ("recruit.cj.net","recruit.lotte.co.kr") and "마감" in lines[:6]: return ""
        end = next((i for i,t in enumerate(lines) if re.match("개인정보 수집|개인정보처리방침|채용공고 목록|다른 공고 보기|추천 공고|지원서 작성 방법|같은 지역 공고",t)),len(lines))
        lines = lines[:end]
    text = "\n".join(lines)
    return text if SECTIONS.search(text) else ""
