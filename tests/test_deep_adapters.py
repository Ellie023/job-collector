import json
import os
import threading
import unittest
import urllib.error
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest.mock import Mock, patch
import deep_adapters as a
import deep_collector as d

SOURCES = json.loads((d.ROOT/"deep_sources.json").read_text())
def src(name):
    return next(s for s in SOURCES if s["company"] == name)


def bank_fixture():
    # Keep the generic parser tests independent of core employer exclusions.
    return dict(company="테스트은행",url="https://recruit.kakaobank.com/jobs",detail=r"/jobs/[0-9]+",
                named=True,card_title=True,api={"type":"kakaobank"},group="테스트은행",day=3)
def args(**k): return SimpleNamespace(**{"max_details": 100, "max_pages": 3, "browser": False, **k})
def reader(fn):
    calls = []
    def read(url, accept="", timeout=0, limit=0, body=None):
        calls.append((url, body)); return json.dumps(fn(url, body)), url
    read.calls = calls; return read
def query(url): return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


class AdapterTests(unittest.TestCase):
    def test_config_is_consistent(self):
        for s in SOURCES:
            if "api" in s: self.assertIn(s["api"]["type"], a.ADAPTERS)
            self.assertFalse("api" in s and "greenhouse" in s)

    def test_amazon_pages_and_qualifications(self):
        def job(i, basic): return {"id_icims": str(i), "job_path": f"/en/jobs/{i}/x", "title": "Cloud Support Engineer", "country_code": "KOR",
            "normalized_location": "Seoul, KOR", "posted_date": "November 3, 2026", "description": "Linux network", "basic_qualifications": basic,
            "preferred_qualifications": "- 5+ years of cloud experience"}
        jobs = [job(1, "- 2+ years of support experience<br/>- Linux"), job(2, "- Bachelor degree<br/>- Linux")]
        read = reader(lambda u, b: {"hits": 2, "jobs": jobs[int(query(u)["offset"]):][:1]})
        items, complete = a.fetch(src("AWS 한국"), read)
        self.assertTrue(complete); self.assertEqual(len(items), 2); self.assertEqual(items[0][2]["posted"], "2026-11-03")
        rows = [d.row_for(src("AWS 한국"), u, t, **i)[0] for u, t, i in items]
        self.assertIsNone(rows[0]); self.assertIsNotNone(rows[1])  # preferred years do not exclude
        self.assertFalse(a.fetch(src("AWS 한국"), reader(lambda u, b: {"hits": 3, "jobs": jobs[int(query(u)["offset"]):]}))[1])

    def test_pcsx_overlapping_pages(self):
        def pos(i): return {"id": i, "name": "Software Engineer", "locations": ["Korea, Seoul"], "standardizedLocations": ["Seoul, KR"], "postedTs": 1794441600, "positionUrl": f"/careers/job/{i}", "displayJobId": str(i)}
        read = reader(lambda u, b: {"data": {"count": 5, "positions": [pos(i) for i in range(5)][int(query(u)["start"]):][:2]}})
        items, complete = a.fetch(src("Qualcomm"), read)
        self.assertTrue(complete); self.assertEqual(len(items), 5)
        self.assertEqual(items[0][0], "https://careers.qualcomm.com/careers/job/0")
        # A server that repeats page 1 ends the loop and is not complete.
        self.assertFalse(a.fetch(src("Qualcomm"), reader(lambda u, b: {"data": {"count": 5, "positions": [pos(0)]}}))[1])

    def test_workday_facet_total_and_detail(self):
        facets = [{"facetParameter": "locationMainGroup", "values": [
            {"facetParameter": "locations", "values": [{"descriptor": "Korea, Seoul", "id": "s"}]},
            {"facetParameter": "locationHierarchy1", "values": [{"descriptor": "Japan", "id": "j"}, {"descriptor": "Korea, Republic of", "id": "k"}]}]}]
        self.assertEqual(a.korea_facet(facets), ("locationHierarchy1", ["k"]))
        def serve(u, body):
            if "/job/" in u: return {"jobPostingInfo": {"title": "x", "jobDescription": "<p>Build cloud servers</p>", "startDate": "2026-12-01", "jobReqId": "R1"}}
            if not body["appliedFacets"]: return {"total": 900, "jobPostings": [], "facets": facets}
            o = body["offset"]
            return {"total": 21 if o == 0 else 0, "jobPostings": [{"title": "Cloud Engineer Intern", "externalPath": f"/job/Seoul/x_{i}", "locationsText": "2 Locations"} for i in range(21)][o:o+20]}
        read = reader(serve); items, complete = a.fetch(src("NVIDIA"), read)
        self.assertTrue(complete); self.assertEqual(len(items), 21)
        self.assertEqual(read.calls[1][1]["appliedFacets"], {"locationHierarchy1": ["k"]})
        with patch.object(d, "read_http", read):
            r = d.collect_source(src("NVIDIA"), args())
        self.assertEqual((r["status"], r["found"], r["details"]), ("검색 성공", 21, 21))
        with self.assertRaises(a.SchemaError): a.fetch(src("NVIDIA"), reader(lambda u, b: {"total": 9, "jobPostings": [], "facets": []}))

    def test_jumpit_loads_own_detail_only_for_plausible(self):
        def pos(i, title, co): return {"id": i, "title": title, "companyName": co, "locations": ["서울 강남구"], "alwaysOpen": i == 1, "closedAt": "2099-01-21T23:59:59"}
        ps = [pos(1, "백엔드 개발자(신입)", "가회사"), pos(2, "프론트엔드 개발자", "나회사"), pos(3, "서버 개발자", "다회사")]
        def serve(u, b):
            if "/position/" in u:
                i = u.rsplit("/", 1)[1]
                return {"result": {"responsibilities": "서버 개발 " + i, "qualifications": "3년 이상의 서버 개발 경험" if i == "3" else "경력 무관", "location": None}}
            return {"result": {"totalCount": 3, "positions": ps[(int(query(u)["page"])-1)*2:][:2]}}
        read = reader(serve)
        with patch.object(d, "read_http", read): r = d.collect_source(src("점핏"), args())
        self.assertEqual(r["status"], "검색 성공"); self.assertEqual([c[1] for c in r["candidates"]], ["가회사"])
        row = r["candidates"][0]
        self.assertEqual((row[4], row[8], row[12]), ("", "수시", "서울 강남구")); self.assertIn("jumpit.saramin.co.kr/position/1", row[18])
        self.assertFalse(any(u.endswith("/position/2") for u, _ in read.calls))

    def test_ashby(self):
        j = {"id": "1", "title": "Software Engineer Intern", "jobUrl": "https://jobs.ashbyhq.com/snowflake/1", "location": "Berlin", "secondaryLocations": [{"location": "Seoul, South Korea"}], "descriptionPlain": "server"}
        items, complete = a.fetch(src("Snowflake"), reader(lambda u, b: {"jobs": [j, {**j, "isListed": False}]}))
        self.assertTrue(complete); self.assertEqual(len(items), 1); self.assertIn("Seoul", items[0][2]["location"])
        self.assertEqual(a.fetch(src("Snowflake"), reader(lambda u, b: {"jobs": []})), ([], False))


    def test_oracle_uses_country_facet(self):
        def serve(u, b):
            if "limit=1," in u: return {"items": [{"locationsFacet": [{"Id": 7, "Name": "Japan"}, {"Id": 9, "Name": "South Korea"}]}]}
            assert "selectedLocationsFacet=9" in u
            o = int(u.split("offset=")[1].split(",")[0]); jobs = [{"Id": str(i), "Title": "Cloud Engineer", "PrimaryLocation": "Seoul"} for i in range(26)]
            return {"items": [{"TotalJobsCount": 26, "requisitionList": jobs[o:o+25]}]}
        items, complete = a.fetch(src("오라클 한국"), reader(serve))
        self.assertTrue(complete); self.assertEqual(len(items), 26); self.assertTrue(items[0][2]["_page"])


    def test_company_portals(self):
        nc = [{"jopenId": i, "jopenNo": f"2026-{i}", "regOpId": "NCH", "jopenNm": n, "startDt": "2026.12.21", "endDt": "2099.02.20", "channelNm": ch} for i, n, ch in
              ((1, "게임 서버 프로그래머 모집", "경력"), (2, "[계약직] 서버 시스템 엔지니어 모집", "경력"), (3, "서버 개발 인턴", "신입"))]
        read = reader(lambda u, b: {"result": {"data": {"record_count": 3, "record": nc[(int(b.split("page=")[1].split("&")[0])-1)*2:][:2]}}})
        page = d.ListingHTML("https://careers.ncsoft.com/"); page.feed("담당업무 서버 시스템 운영 우대사항 Linux " * 15)
        with patch.object(d, "read_http", read), patch.object(d, "get_page", return_value=page), patch.object(d.time, "sleep"):
            r = d.collect_source(src("엔씨소프트"), args())
        self.assertEqual(r["status"], "검색 성공"); self.assertEqual([c[3] for c in r["candidates"]], [nc[1]["jopenNm"], nc[2]["jopenNm"]])
        self.assertEqual(r["candidates"][0][4], "https://careers.ncsoft.com/apply/view/2?companyId=NCH")
        sg = [{"announceSeq": 9, "title": "Test Engineer 담당 (계약직)", "careerTypeNm": "경력무관", "hireTypeNm": "계약직", "endDate": "20991231"}]
        items, complete = a.fetch(src("스마일게이트"), reader(lambda u, b: {"announceCount": 1, "announce": sg}))
        self.assertTrue(complete); self.assertEqual(items[0][2]["deadline"], "2099-12-31")
        hw = [[{"sdNm": "한화시스템/ICT", "rtNm": "클라우드 엔지니어 신입 채용", "rtSeq": 1, "rtAcptEndDttm": "2099.12.27 15:00"}], [{"sdNm": "한화시스템/방산", "rtNm": "서버", "rtSeq": 2}]]
        items, complete = a.fetch(src("한화시스템 ICT"), reader(lambda u, b: {"data": {"hasNext": b["page"] == 0, "list": hw[b["page"]]}}))
        self.assertTrue(complete); self.assertEqual([i[2]["deadline"] for i in items], ["2099-12-27T15:00"])


    def test_kakaobank_reads_open_notices_and_their_text(self):
        need_years = "<style>.a{}</style><p>담당할 업무</p><p>· Kubernetes 운영</p><p>필수 경험과 역량</p><p>· 관련 경력이 3년 이상인 분</p><p>우대사항</p><p>· Linux</p>"
        intern = "<p>담당할 업무</p><p>· 데이터센터 운영</p><p>필수 경험과 역량</p><p>· IT 인프라 이해</p><p>우대사항</p><p>· Linux</p><p>· 근무형태 : 정규직 전환형 인턴</p><p>· 근무지 : 판교오피스 (경기도 성남시)</p>"
        notices = [dict(recruitNoticeSn=i, recruitNoticeName=n, receiveStartDatetime="2098-12-01 00:00:00", receiveEndDatetime="2099-01-04 23:59:59")
                   for i, n in ((1, "플랫폼 엔지니어 - Kubernetes"), (2, "데이터센터 서버 운영 (채용연계형 인턴)"))]
        def serve(u, body):
            if u.endswith("/search"):
                self.assertEqual(body["receiptFilterType"], "ONGOING"); p = body["pageNumber"]
                return {"paging": {"totalElements": 2}, "list": notices[p-1:p]}
            return {"contents": need_years if u.endswith("/1") else intern}
        read = reader(serve); s = bank_fixture(); items, complete = a.fetch(s, read)
        self.assertTrue(complete); self.assertEqual(items[1][0], "https://recruit.kakaobank.com/jobs/2")
        with patch.object(d, "source_listing", return_value=(items, True, [], True)):
            r = d.collect_source(s, args())
        self.assertEqual([c[2] for c in r["candidates"]], ["2"]); row = r["candidates"][0]
        self.assertEqual(row[10], "인턴"); self.assertIn("경기도", row[12]); self.assertIn("데이터센터 운영", row[13])
        self.assertEqual(r["review"][0]["reason"], "경력/학위 필수 또는 경력 전용")

    def test_gsneotek_holds_only_calls_newer_than_the_last_result(self):
        def board(*posts):
            page = "".join(f'<a href="/job_openings/?q=x&amp;bmode=view&amp;idx={i}&amp;t=board"><span>{t}</span></a><a href="?idx={i}">3</a>' for i, t in posts)
            return lambda u, *a, **k: (page, u)
        old = [(20, "2026년 상반기 경력/신입사원 채용 서류전형 합격자 발표"), (10, "2026년 상반기 경력.신입사원 채용")]
        s = src("GS네오텍")
        self.assertEqual(a.fetch(s, board(*old)), ([], True))
        with self.assertRaises(a.SchemaError): a.fetch(s, board())
        self.assertFalse(a.fetch(s, board(old[1]))[1])  # no result notice: cannot tell what is over
        sheet = Mock(); sheet.read.return_value = [[]]
        with patch.object(d, "read_http", board((40, "2027년 IT 경력사원 채용"), (30, "2027년 상반기 경력.신입사원 채용"), *old)):
            r = d.collect_source(s, args(), sheet)
        self.assertEqual((r["status"], r["found"], r["saved"], r["candidates"]), ("검색 성공", 0, 0, []))
        sheet.save.assert_not_called(); sheet.hold.assert_called_once()
        row = sheet.hold.call_args.args[0]
        self.assertEqual((len(row), row[1], row[4]), (19, "GS네오텍", "https://www.gsneotek.com/job_openings/?bmode=view&idx=30"))

    def test_greeting_boards(self):
        for name, base in (("이노그리드", "https://innogridhr.career.greetinghr.com"), ("오케스트로", "https://career.okestro.com")):
            s = src(name); h = d.ListingHTML(s["url"]); h.final = s["url"]
            h.feed('<a href="/ko/o/1"><b>클라우드 엔지니어</b><i>경력 무관</i><i>정규직</i></a><a href="/ko/o/2"><b>DevOps 엔지니어</b><i>경력 7년 이상</i></a><a href="/ko/faq">FAQ</a>')
            page = d.ListingHTML(s["url"]); page.feed("<p>담당업무 클라우드 서버 운영 Kubernetes Linux</p><p>자격요건 네트워크 이해</p>" * 10)
            with patch.object(d, "get_page", lambda u: h if u == s["url"] else page):
                r = d.collect_source(s, args())
            self.assertEqual([(c[1], c[3], c[4]) for c in r["candidates"]], [(name, "클라우드 엔지니어", base + "/ko/o/1")])


class ListingTests(unittest.TestCase):
    def test_menu_only_page_is_held_not_graded(self):
        s = {k: v for k, v in bank_fixture().items() if k != "api"}
        menu = "인재영입 일 진행 중 공고 일하는 방식 복리후생 지원 가이드 내 지원 현황 필터 초기화 직군 사원구분 직무 지원서 작성 About Us 공식 홈페이지 기술 블로그 개인정보처리방침 " * 3
        h = d.ListingHTML(s["url"]); h.final = "x"
        h.feed('<a href="/jobs/1"><b>수신업무 서버 개발자 신입</b><i>D-9</i><i>~ 2099.01.04 (23:59)</i></a>')
        page = d.ListingHTML(s["url"]); page.feed("<p>수신업무 서버 개발자 신입</p>" + menu)
        class Fake:
            held = []; saved = []
            def read(self, *a): return [[]]
            def hold(self, row, why): self.held.append((row[3], why)); return True
            def save(self, row): self.saved.append(row); return True
        with patch.object(d, "get_page", lambda u: page if u.endswith("/1") else h):
            r = d.collect_source(s, args(), Fake())
        self.assertEqual(Fake.saved, []); self.assertEqual(r["candidates"], []); self.assertEqual(r["status"], "부분 확인")
        self.assertEqual([x[0] for x in Fake.held], ["수신업무 서버 개발자 신입"]); self.assertIn("본문 미확인", Fake.held[0][1])

    def test_menu_only_page_is_rendered_before_giving_up(self):
        s = src("애플코리아"); url = "https://jobs.apple.com/ko-kr/details/1"
        menu = d.ListingHTML(url); menu.feed("<h1>Test Engineer</h1>" + "Apple 스토어 Mac iPad iPhone Watch " * 30)
        full = d.ListingHTML(url); full.feed("<h1>Test Engineer</h1>" + "최소 자격 요건 Linux server experience " * 10)
        with patch.object(d, "get_page", return_value=menu), patch.object(d, "browser_page", return_value=full) as rendered:
            _, f = d.detail_fields(s, url, "Test Engineer", args(browser=True))
            self.assertIn("server experience", f["text"]); self.assertEqual(rendered.call_count, 1)
            rendered.return_value = menu
            with self.assertRaises(d.EmptyBody): d.detail_fields(s, url, "Test Engineer", args(browser=True))

    def test_card_title_deadline_and_closed(self):
        s = {k: v for k, v in bank_fixture().items() if k != "api"}
        self.assertEqual(d.card(s, "백엔드 엔지니어 (채용연계형 인턴)\nD-12\nInfra\n~ 2027.01.04 (23:59)")[0::2], ("백엔드 엔지니어 (채용연계형 인턴)", "2027-01-04T23:59"))
        self.assertTrue(d.card(s, "DevOps 엔지니어\n마감\nEngineering\n~ 2026.11.25 (23:59)")[3])
        body = "담당업무 서버 운영 우대사항 Linux " * 20
        h = d.ListingHTML(s["url"]); h.final = "x"
        h.feed('<a href="/jobs/1"><b>DevOps 엔지니어</b><i>마감</i><i>~ 2099.11.25 (23:59)</i></a><a href="/jobs/2"><b>서버 엔지니어</b><i>D-9</i><i>~ 2099.01.04 (23:59)</i></a>'
               '<a href="/jobs/3"><b>서버 개발자</b><i>경력 5년 이상</i></a>')
        page = d.ListingHTML(s["url"]); page.feed("<h1>공통 제목</h1>" + body)
        with patch.object(d, "get_page", lambda u: page if u.endswith(("1", "2", "3")) else h):
            r = d.collect_source(s, args())
        self.assertEqual([c[3] for c in r["candidates"]], ["서버 엔지니어"]); self.assertIsInstance(r["candidates"][0][8], float)
        self.assertEqual({x["reason"] for x in r["review"]}, {"마감 표시", "경력/학위 필수 또는 경력 전용"})

    def test_country_filtered_list_supplies_missing_location(self):
        s = src("애플코리아"); h = d.ListingHTML(s["url"]); h.feed("<h1>Test Engineer</h1>" + "Responsibilities: build server systems. Qualifications: Linux. " * 10)
        with patch.object(d, "get_page", return_value=h):
            title, f = d.detail_fields(s, "https://jobs.apple.com/ko-kr/details/1", "Test Engineer", args())
        self.assertIsNotNone(d.row_for(s, "https://jobs.apple.com/ko-kr/details/1", title, **f)[0])
        self.assertIsNotNone(d.row_for(bank_fixture(), "https://recruit.kakaobank.com/jobs/1", "어플리케이션 보안 담당자 (계약직)", "")[0])

    def test_time_limit_is_reported_as_partial(self):
        item = ("https://job-boards.greenhouse.io/moloco/jobs/1", "Software Engineer Intern", dict(text="server development", location="Seoul", company="몰로코"))
        with patch.object(d, "source_listing", return_value=([item, item], True, [], True)):
            r = d.collect_source(src("몰로코"), args(source_seconds=-1))
        self.assertEqual(r["status"], "부분 확인"); self.assertIn("시간 한도", r["reason"])

    def test_title_filters(self):
        k = src("크래프톤"); row = lambda t: d.row_for(k, "https://job-boards.greenhouse.io/krafton/jobs/1", t, "server", location="Seoul")[0]
        for t in ("Research Engineer (2년 이상 / 인턴)", "위협 대응 엔지니어 (5~8년)", "인재개발(HRD) 운영 담당자", "신인개발 (인턴/신입)", "Postdoctoral Researcher - LLMs"): self.assertIsNone(row(t), t)
        for t in ("ML Infrastructure Engineer (5년 이하)", "IT Engineer (경력 무관 / 계약직)", "시스템 운영 (신입~3년)"): self.assertIsNotNone(row(t), t)

    def page(self, ids, body=""):
        h = d.ListingHTML("https://linkareer.com/"); h.final = "x"
        h.feed(body + "".join(f'<a href="/activity/{i}">서버 개발 {i}</a>' for i in ids)); return h

    def test_numbered_pages_end_rules(self):
        s = src("링커리어"); n = lambda u: int(query(u).get("page", 1))
        with patch.object(d.time, "sleep"):
            with patch.object(d, "get_page", lambda u: self.page({1: [100, 101], 2: [102]}.get(n(u), []))):
                items, complete, errors, _ = d.source_listing(s, args()); self.assertEqual((len(items), complete, errors), (3, True, []))
            with patch.object(d, "get_page", lambda u: self.page([100, 101])):
                items, complete, *_ = d.source_listing(s, args()); self.assertEqual((len(items), complete), (2, False))
            with patch.object(d, "get_page", lambda u: self.page([100 + n(u)])):
                items, complete, *_ = d.source_listing(s, args()); self.assertEqual((len(items), complete), (15, False))

    def test_wording_never_means_zero(self):
        # KakaoBank shows "no openings" until its script loads the real list.
        s = {k: v for k, v in bank_fixture().items() if k != "api"}; h = d.ListingHTML(s["url"]); h.final = "x"
        h.feed('채용 중인 공고가 없습니다.<a href="/jobs/203574">인재풀 등록하기</a>')
        with patch.object(d, "get_page", return_value=h): r = d.collect_source(s, args())
        self.assertEqual(r["status"], "부분 확인")

    def test_only_429_is_retried(self):
        def fail(code, headers=None): return urllib.error.HTTPError("https://x", code, "x", headers or {}, None)
        for err, calls in ((fail(429), 3), (fail(403), 1), (fail(429, {"Retry-After": "600"}), 1)):
            with patch.object(d.time, "sleep"), patch.object(d.urllib.request, "urlopen", side_effect=err) as op:
                with self.assertRaises(urllib.error.HTTPError): d.read_http("https://x")
            self.assertEqual(op.call_count, calls)

    def test_korean_experience_order(self):
        m = src("크래프톤"); row = lambda t, x: d.row_for(m, "https://job-boards.greenhouse.io/krafton/jobs/1", t, x, location="Seoul")[0]
        self.assertIsNone(row("Backend Engineer", "자격요건\n3년 이상의 백엔드 개발 경험"))
        self.assertIsNone(row("AI Platform Engineer (5년 이상)", "server"))
        self.assertIsNotNone(row("Backend Engineer", "자격요건\n신입 또는 3년 이상의 개발 경력"))
        self.assertIsNotNone(row("Backend Engineer", "자격요건\n서버 개발\n우대사항\n3년 이상의 개발 경험"))

    def test_api_failure_falls_back_and_stays_partial(self):
        s = src("센드버드"); h = d.ListingHTML(s["url"]); h.final = "x"
        h.feed('<a href="/careers?gh_jid=82766">Backend Engineer</a>')
        with patch.object(d, "greenhouse_jobs", side_effect=RuntimeError("x")), patch.object(d, "get_page", return_value=h):
            items, complete, errors, loaded = d.source_listing(s, args())
        self.assertEqual((len(items), complete, loaded), (1, False, True)); self.assertTrue(errors)


class PublicOutputTests(unittest.TestCase):
    def run_main(self, *extra, env=None):
        import contextlib, io, tempfile
        item = ("https://job-boards.greenhouse.io/moloco/jobs/77", "Zebra Software Engineer Intern", dict(text="server development", location="Seoul", company="몰로코"))
        skipped = ("https://job-boards.greenhouse.io/moloco/jobs/78", "Giraffe Account Manager", dict(text="sales", location="Seoul", company="몰로코"))
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as t:
            path = os.path.join(t, "r.json")
            with patch.dict(os.environ, env or {}), patch("sys.argv", ["x", "--source", "몰로코", "--report", path, *extra]), \
                 patch.object(d, "source_listing", return_value=([item, skipped], True, [], True)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                try: code = d.main()
                except SystemExit as exc: code = exc.code
            report = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
        return code, out.getvalue(), report

    def test_default_output_has_counts_only(self):
        code, out, report = self.run_main()
        self.assertEqual(code, 0); self.assertIn("found 1", out); self.assertEqual(json.loads(report)[0]["candidate_count"], 1)
        for secret in ("Zebra", "Giraffe", "/jobs/7"): self.assertNotIn(secret, out + report)

    def test_details_are_local_only(self):
        with patch.dict(os.environ): 
            os.environ.pop("GITHUB_ACTIONS", None); code, out, report = self.run_main("--show-candidates")
        self.assertIn("Zebra", out); self.assertIn("Zebra", report)
        code, out, report = self.run_main("--show-candidates", env={"GITHUB_ACTIONS": "true"})
        self.assertEqual((code, report), (3, "")); self.assertNotIn("Zebra", out)


class SmokeTests(unittest.TestCase):
    def test_storage_smoke_saves_once_and_caps(self):
        import db_smoke
        class DB:  # no record_source: the smoke test must not use it
            rows = [d.HEAD] if hasattr(d, "HEAD") else [[""] * 19]
            def __init__(self): self.rows = list(self.rows)
            def read(self, tab, rng): return self.rows
            def save(self, row):
                if any(d.same_or_suspect(r, row) for r in self.rows[1:]): return False
                self.rows.append(row); return True
        s = src("몰로코")
        def items(n): return [(f"https://job-boards.greenhouse.io/moloco/jobs/{i}", f"Software Engineer Intern {'abcdefghijklmnop'[i]*4}", dict(text="server development", location="Seoul", company="몰로코", number=str(i))) for i in range(n)]
        with patch.object(d, "source_listing", return_value=(items(1), True, [], True)):
            db = DB(); self.assertEqual(db_smoke.run(s, args(), db), 0); self.assertEqual(len(db.rows), 2)
        with patch.object(d, "source_listing", return_value=(items(11), True, [], True)):
            db = DB(); self.assertEqual(db_smoke.run(s, args(), db), 1); self.assertEqual(len(db.rows), 1)


@unittest.skipUnless(os.getenv("CHROMIUM_PATH"), "real browser test; set CHROMIUM_PATH")
class BrowserTests(unittest.TestCase):
    def test_script_rendered_numbered_pager(self):
        html = """<meta charset=utf-8><div id=l></div><a href="#" onclick="go(1)">1</a><a href="#" onclick="go(2)">2</a><a href="#" onclick="go(3)">3</a>
<script>function go(n){fetch('/api').then(r=>r.json()).then(()=>{l.innerHTML=`<li><h3>전산 ${n}</h3><a href="/recruitview.do?idx=${n}"></a></li>`})};setTimeout(()=>go(1),1200)</script>"""
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                js = self.path == "/api"; self.send_response(200); self.send_header("Content-Type", "application/json" if js else "text/html"); self.end_headers()
                self.wfile.write(b"{}" if js else html.encode())
            def log_message(self, *a): pass
        srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            trace = {}; h = d.browser_page(f"http://127.0.0.1:{srv.server_port}/", 3, trace)
        finally: srv.shutdown()
        self.assertEqual(sorted({u[-1] for u, _ in h.links if "idx=" in u}), ["1", "2", "3"])
        self.assertIn("전산 2", [t for _, t in h.links])  # empty overlay link takes the card heading
        self.assertTrue(any(k.endswith("/api") for k in trace["json"]))


if __name__ == "__main__": unittest.main()
