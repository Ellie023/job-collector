"""Public JSON listing adapters for weekday discovery.

Each adapter returns (items, complete). An item is (url, title, info); info may hold
"_detail", a zero-argument callable that loads the job text only for plausible roles.
`complete` is True only when the number of unique records equals the total the API reports
(Ashby reports no total: its board endpoint returns every published job in one response).
Adapters never work around access controls: an HTTP error is raised to the caller.
"""
import datetime as dt
import html
import json
import re
import urllib.parse

import samsung_board

KOREA = re.compile(r"^(?:south korea|korea|republic of korea|korea,? (?:republic of|south)|대한민국|한국)$", re.I)
KOREA_PART = re.compile(r"\b(?:south korea|republic of korea|korea)\b|대한민국|한국", re.I)
MAX_BYTES = 40_000_000


class SchemaError(RuntimeError):
    pass


def text_of(value):
    s = re.sub(r"<\s*(?:br|/p|/li|/div|/h\d|/ul)\b[^>]*>", "\n", html.unescape(str(value or "")), flags=re.I)
    return re.sub(r"<[^>]+>", " ", s)


def get_json(read, url, body=None):
    raw, _ = read(url, "application/json", timeout=40, limit=MAX_BYTES, body=body)
    return json.loads(raw)


def need(value, kind, what):
    if not isinstance(value, kind):
        raise SchemaError("unexpected " + what)
    return value


def ashby(src, api, read):
    jobs = need(get_json(read, "https://api.ashbyhq.com/posting-api/job-board/" + urllib.parse.quote(api["board"], safe="")).get("jobs"), list, "Ashby schema")
    out = []
    for j in jobs:
        if j.get("isListed") is False:
            continue
        places = [j.get("location")] + [(x or {}).get("location") for x in j.get("secondaryLocations") or []]
        out.append((j["jobUrl"], j["title"], dict(
            text=j.get("descriptionPlain") or text_of(j.get("descriptionHtml")), company=src["company"],
            location="; ".join(x for x in places if x), number=j.get("id", ""), posted=(j.get("publishedAt") or "")[:10],
            employment=j.get("employmentType") or "", official=True)))
    return out, bool(out)


def amazon(src, api, read):
    out = {}; total = None; offset = 0; size = 100
    while total is None or offset < total:
        q = urllib.parse.urlencode({"normalized_country_code[]": "KOR", "result_limit": size, "offset": offset, "sort": "recent"})
        d = get_json(read, "https://www.amazon.jobs/en/search.json?" + q)
        jobs = need(d.get("jobs"), list, "amazon.jobs schema"); total = need(d.get("hits"), int, "amazon.jobs total")
        if not jobs:
            break
        for j in jobs:
            if j.get("country_code") not in ("KOR", "KR"):
                continue
            try: posted = dt.datetime.strptime(j.get("posted_date") or "", "%B %d, %Y").date().isoformat()
            except ValueError: posted = ""
            text = "\n".join([text_of(j.get("description")), "Basic Qualifications", text_of(j.get("basic_qualifications")),
                              "Preferred Qualifications", text_of(j.get("preferred_qualifications"))])
            out[j["id_icims"]] = ("https://www.amazon.jobs" + j["job_path"], j["title"], dict(
                text=text, company=src["company"], location="한국 " + (j.get("normalized_location") or j.get("location") or ""),
                number=str(j["id_icims"]), posted=posted, employment=j.get("job_schedule_type") or "", official=True))
        offset += len(jobs)
    return list(out.values()), len(out) == total


def pcsx(src, api, read):
    """Eightfold career site search (Microsoft, Qualcomm). Text comes from the public job page."""
    base = "https://" + api["host"]; out = {}; seen = set(); total = None; start = 0
    while total is None or start < total:
        q = urllib.parse.urlencode({"domain": api["domain"], "query": "", "location": "South Korea", "start": start})
        d = need(get_json(read, base + "/api/pcsx/search?" + q).get("data"), dict, "pcsx schema")
        jobs = need(d.get("positions"), list, "pcsx positions"); total = need(d.get("count"), int, "pcsx count")
        fresh = [j for j in jobs if j["id"] not in seen]
        if not fresh:
            break
        for j in fresh:
            seen.add(j["id"])
            places = (j.get("locations") or []) + ["한국" for x in j.get("standardizedLocations") or [] if re.search(r"(?:^|, )KR$", x)]
            url = base + j["positionUrl"]
            posted = dt.datetime.fromtimestamp(j["postedTs"], dt.timezone(dt.timedelta(hours=9))).date().isoformat() if j.get("postedTs") else ""
            out[j["id"]] = (url, j["name"], dict(text="", company=src["company"], location="; ".join(dict.fromkeys(places)),
                            number=str(j.get("displayJobId") or j["id"]), posted=posted, official=True, _page=True))
        start += len(jobs)
    return list(out.values()), len(seen) == total


def korea_facet(facets):
    """Return (facetParameter, ids): the country facet if there is one, else Korean sites."""
    country = []; sites = {}
    def walk(node, param):
        param = node.get("facetParameter") or param
        for v in node.get("values") or []:
            if "values" in v:
                walk(v, param)
            elif KOREA.match(str(v.get("descriptor", "")).strip()):
                country.append((param, [v["id"]]))
            elif KOREA_PART.search(str(v.get("descriptor", ""))) and "location" in str(param).lower():
                sites.setdefault(param, []).append(v["id"])
    for f in facets or []:
        walk(f, None)
    return country[0] if country else next(iter(sites.items()), None)


def workday(src, api, read):
    root = f"https://{api['host']}/wday/cxs/{api['tenant']}/{api['site']}"
    ask = lambda facets, offset: get_json(read, root + "/jobs", {"appliedFacets": facets, "limit": 20, "offset": offset, "searchText": ""})
    first = ask({}, 0); need(first.get("jobPostings"), list, "Workday schema")
    facet = korea_facet(first.get("facets"))
    if not facet:
        raise SchemaError("no Korea location facet")
    applied = {facet[0]: facet[1]}; out = {}; total = None; offset = 0; seen = 0
    while total is None or offset < total:
        d = ask(applied, offset); jobs = need(d.get("jobPostings"), list, "Workday schema")
        if total is None:  # later pages report total 0
            total = need(d.get("total"), int, "Workday total")
        if not jobs:
            break
        for j in jobs:
            path = j.get("externalPath")
            if not path or not j.get("title"):
                continue
            def load(path=path):
                p = need(get_json(read, root + path).get("jobPostingInfo"), dict, "Workday detail")
                return dict(text=text_of(p.get("jobDescription")), posted=p.get("startDate") or "", employment=p.get("timeType") or "",
                            deadline=p.get("endDate"), number=p.get("jobReqId") or "")
            out[path] = (f"https://{api['host']}/{api['site']}{path}", j["title"], dict(text="", company=src["company"],
                         location="한국 " + (j.get("locationsText") or ""), number=(j.get("bulletFields") or [""])[0], official=True, _detail=load))
        seen += len(jobs); offset += len(jobs)
    return list(out.values()), len(out) == total


def jumpit(src, api, read):
    """Entry-level positions only (career=0)."""
    root = "https://jumpit-api.saramin.co.kr/api/"; out = {}; seen = set(); total = None; page = 1
    while total is None or len(seen) < total:
        d = need(get_json(read, f"{root}positions?page={page}&sort=reg_dt&career=0").get("result"), dict, "jumpit schema")
        jobs = need(d.get("positions"), list, "jumpit positions"); total = need(d.get("totalCount"), int, "jumpit total")
        fresh = [j for j in jobs if j["id"] not in seen]
        if not fresh:
            break
        for j in fresh:
            seen.add(j["id"])
            def load(i=j["id"], listed="; ".join(j.get("locations") or [])):
                p = need(get_json(read, f"{root}position/{i}").get("result"), dict, "jumpit detail")
                part = lambda k: text_of(p.get(k))
                return dict(text="\n".join(["담당업무", part("responsibilities"), "자격요건", part("qualifications"), str(p.get("educationName") or ""),
                                            "우대사항", part("preferredRequirements")]),
                            posted=str(p.get("publishedAt") or "")[:10], location=p.get("location") or listed)
            out[j["id"]] = (f"https://jumpit.saramin.co.kr/position/{j['id']}", j["title"], dict(
                text="", company=j["companyName"], location="; ".join(j.get("locations") or []), number=str(j["id"]),
                deadline="수시" if j.get("alwaysOpen") else j.get("closedAt"), official=False, _detail=load))
        page += 1
    return list(out.values()), len(seen) == total


def oracle(src, api, read):
    """Oracle Recruiting Cloud: pick the Korea value of the location facet, then page."""
    base = f"https://{api['host']}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations,flexFieldsFacet.values&finder=findReqs;siteNumber={api['site']},"
    def ask(rest):
        items = need(get_json(read, base + rest).get("items"), list, "Oracle schema")
        return need(items[0] if items else None, dict, "Oracle result")
    # The unfiltered facet lists only the largest locations, so narrow it by keyword first.
    first = ask("facetsList=LOCATIONS,limit=1,keyword=%22Korea%22,sortBy=RELEVANCY")
    places = need(first.get("locationsFacet"), list, "Oracle location facet")
    ids = [str(p["Id"]) for p in places if KOREA.match(str(p.get("Name", "")).strip())]
    if not ids:
        raise SchemaError("no Korea location facet: " + ", ".join(str(p.get("Name")) for p in places[:12]))
    out = {}; total = None; offset = 0
    while total is None or offset < total:
        d = ask(f"facetsList=LOCATIONS,limit=25,offset={offset},sortBy=POSTING_DATES_DESC,selectedLocationsFacet={ids[0]}")
        jobs = need(d.get("requisitionList"), list, "Oracle requisitions"); total = need(d.get("TotalJobsCount"), int, "Oracle total")
        if not jobs:
            break
        for j in jobs:
            places = [j.get("PrimaryLocation")] + [x.get("Name") for x in j.get("secondaryLocations") or []]
            out[str(j["Id"])] = (api["page"] + str(j["Id"]) + "/", j["Title"], dict(text="", company=src["company"],
                                 location="한국 " + "; ".join(x for x in places if x), number=str(j["Id"]), posted=j.get("PostedDate") or "", official=True, _page=True))
        offset += len(jobs)
    return list(out.values()), len(out) == total


def ncsoft(src, api, read):
    out = {}; total = None; page = 1
    while total is None or len(out) < total:
        d = need(get_json(read, "https://careers.ncsoft.com/interface/apply/list", f"order_type=ORDER_ETC&order_direction=desc&page={page}&pagesize=20&channelCds=&keywords=&job_group_cd=&search_text=&job_type_cd=&companyIds=").get("result"), dict, "NC schema")
        d = need(d.get("data"), dict, "NC data"); jobs = need(d.get("record"), list, "NC records"); total = need(d.get("record_count"), int, "NC total")
        fresh = [j for j in jobs if j["jopenId"] not in out]
        if not fresh:
            break
        for j in fresh:
            out[j["jopenId"]] = (f"https://careers.ncsoft.com/apply/view/{j['jopenId']}?companyId={j['regOpId']}", j["jopenNm"], dict(
                text="", company=src["company"], number=j.get("jopenNo") or "", posted=(j.get("startDt") or "").replace(".", "-"),
                deadline=(j.get("endDt") or "").replace(".", "-") or None, official=True, _page=True, _experienced=j.get("channelNm") == "경력"))
        page += 1
    return list(out.values()), len(out) == total


def smilegate(src, api, read):
    out = {}; total = None; page = 1
    while total is None or len(out) < total:
        d = get_json(read, "https://careers.smilegate.com/api/apply/announce/guest", {"careerTypeCd": [], "companyCd": [], "gameGenreCd": [], "hireTypeCd": [],
                     "jobDtlCd": [], "jobMainCd": [], "pageIndex": page, "pageSize": 20, "projectSeq": None, "usreId": None})
        jobs = need(d.get("announce"), list, "Smilegate schema"); total = need(d.get("announceCount"), int, "Smilegate total")
        fresh = [j for j in jobs if j["announceSeq"] not in out]
        if not fresh:
            break
        for j in fresh:
            end = str(j.get("endDate") or "")
            out[j["announceSeq"]] = (f"https://careers.smilegate.com/apply/announce/view?seq={j['announceSeq']}", j["title"], dict(
                text="", company=src["company"], number=str(j["announceSeq"]), employment=j.get("hireTypeNm") or "",
                deadline=f"{end[:4]}-{end[4:6]}-{end[6:]}" if re.fullmatch(r"\d{8}", end) else None, official=True, _page=True, _experienced=j.get("careerTypeNm") == "경력"))
        page += 1
    return list(out.values()), len(out) == total


def hanwha(src, api, read):
    """Group portal. Its detail address is not known, so rows point at the official list."""
    out = {}; page = 0; more = True
    while more and page < 60:
        d = need(get_json(read, "https://hwadm.hanwhain.com/new-backend/portal/api/rcRecruit/search-rcrt", {"langCd": "ko", "searchText": "", "sdSeqList": None,
                 "rtNrcrtYn": "", "rtCarrYn": "", "rtIntnYn": "", "rtPermanentWorkYn": "", "rtTempWorkYn": "", "djSeqList": None, "rjSeqList": None, "page": page, "size": 20}).get("data"), dict, "Hanwha schema")
        jobs = need(d.get("list"), list, "Hanwha list"); more = need(d.get("hasNext"), bool, "Hanwha paging") and bool(jobs)
        for j in jobs:
            if re.sub(r"\s", "", str(j.get("sdNm"))) != "한화시스템/ICT":
                continue
            out[j["rtSeq"]] = (src["url"], j["rtNm"], dict(text=j["rtNm"], company=src["company"], number=str(j["rtSeq"]),
                               posted=(j.get("rtAcptStrtDttm") or "")[:10].replace(".", "-"),
                               deadline=(j.get("rtAcptEndDttm") or "").replace(".", "-").replace(" ", "T") or None, official=True))
        page += 1
    return list(out.values()), not more


def kakaobank(src, api, read):
    """The posting page renders its text later, so read the public notice data instead.

    ONGOING leaves out closed notices, which the unfiltered search still returns."""
    root = "https://recruit.kakaobank.com/api/notices/"; out = {}; total = None; page = 1
    while total is None or len(out) < total:
        d = get_json(read, root + "search", {"receiptFilterType": "ONGOING", "pageNumber": page, "pageSize": 20})
        jobs = need(d.get("list"), list, "Kakao Bank schema"); total = need(need(d.get("paging"), dict, "Kakao Bank paging").get("totalElements"), int, "Kakao Bank total")
        fresh = [j for j in jobs if j["recruitNoticeSn"] not in out]
        if not fresh:
            break
        for j in fresh:
            number = j["recruitNoticeSn"]
            def load(number=number):
                text = text_of(re.sub(r"(?is)<(style|script)\b.*?</\1>", " ", str(get_json(read, root + str(number)).get("contents") or "")))
                kind = re.search(r"근무형태\s*[:：]\s*([^\n·]{1,40})", text)
                place = re.search(r"근무지\s*[:：]\s*([^\n]{1,120})", text)
                return dict(text=text, employment=kind[1].strip() if kind else "", location=re.sub(r"\s+", " ", place[1]).strip() if place else "")
            out[number] = (f"https://recruit.kakaobank.com/jobs/{number}", j["recruitNoticeName"], dict(
                text="", company=src["company"], number=str(number), posted=str(j.get("receiveStartDatetime") or "")[:10],
                deadline=str(j.get("receiveEndDatetime") or "").replace(" ", "T") or None, official=True, _detail=load))
        page += 1
    return list(out.values()), len(out) == total


def gsneotek(src, api, read):
    """Recruitment board (newest first) whose postings are images, so nothing on them can be graded.

    Old calls stay listed without a status. A call is over once a screening-result notice
    is posted after it. Whatever is left goes to the review queue, never straight to the DB."""
    raw, _ = read(src["url"], "text/html", timeout=20)
    posts = {}
    for href, label in re.findall(r"""<a\b[^>]*?href=["']([^"']*)["'][^>]*>(.*?)</a>""", raw, re.I | re.S):
        number = re.search(r"[?&]idx=(\d+)", html.unescape(href)); title = re.sub(r"\s+", " ", text_of(label)).strip()
        if number and re.search(r"채용|모집|합격자", title) and len(title) > len(posts.get(int(number[1]), "")):
            posts[int(number[1])] = title
    if not posts:
        raise SchemaError("no GS Neotek board posts")
    results = [i for i, title in posts.items() if re.search(r"합격자|결과\s*발표", title)]
    calls = {i: t for i, t in posts.items() if i not in results and i > max(results, default=0)}
    out = [(f"{src['url'].rstrip('/')}/?bmode=view&idx={i}", t, dict(text="", company=src["company"], number=str(i), official=True,
            _review="공고 본문이 이미지: 모집 직무·신입 여부·마감 직접 확인")) for i, t in sorted(calls.items(), reverse=True)]
    return out, bool(results)


def samsung(src, api, read):
    """Group career site; one list for every affiliate. Postings go to the review queue."""
    rows, complete = samsung_board.openings(lambda url, form: read(url, "text/html", timeout=20, body=form)[0], src["company"])
    return [(r["url"], r["title"], dict(text="", company=src["company"], number=r["number"], posted=r["posted"], deadline=r["deadline"] or None,
             official=True, _review=samsung_board.note(r), _experienced=samsung_board.experienced_only(r))) for r in rows], complete


ADAPTERS = {"samsung": samsung, "gsneotek": gsneotek, "kakaobank": kakaobank, "ncsoft": ncsoft, "smilegate": smilegate, "hanwha": hanwha, "oracle": oracle, "ashby": ashby, "amazon": amazon, "pcsx": pcsx, "workday": workday, "jumpit": jumpit}


def fetch(src, read):
    return ADAPTERS[src["api"]["type"]](src, src["api"], read)
