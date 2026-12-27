import json, unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import collector as c
import deadline_recheck as dr
import deadline_sources as ds

def record(n, **kw):
    return {"addressKey": f"id{n}", "externalTitle": f"클라우드 엔지니어 {n}", "status": "in_progress", "jobPostingIsActive": True, "reception": {"canSubmit": True},
            "career": {"type": "newcomer", "range": None}, "employmentType": ["full_time"], "endAt": None, "createdAt": "2026-12-01T00:00:00.000Z",
            "jobLocations": [{"addressName": "대한민국 경기도 과천시"}], "affiliation": {"title": "메가존클라우드(주)"}, **kw}

class Ninehire(unittest.TestCase):
    def setUp(self):
        p = patch.object(ds.time, "sleep"); p.start(); self.addCleanup(p.stop)
    def load(self, records, total=None, name="메가존클라우드"):
        self.pages = []
        def get(url):
            page = int(parse_qs(urlsplit(url).query)["page"][0]); self.pages.append(page)
            return {"count": len(records) if total is None else total, "results": records[(page - 1) * 10:page * 10]}
        return ds.LISTINGS[name][0](get, name)
    def test_reads_every_page(self):
        jobs, complete = self.load([record(n) for n in range(157)])
        self.assertEqual((len(jobs), complete, self.pages), (157, True, list(range(1, 17))))
        self.assertEqual(jobs[156]["url"], "https://career.megazone.com/job_posting/id156")
    def test_missing_records_are_not_complete(self):
        self.assertFalse(self.load([record(n) for n in range(12)], total=40)[1])
    def test_affiliates_are_left_out_but_still_counted_as_received(self):
        jobs, complete = self.load([record(1), record(2, affiliation={"title": "쿠버릭스(주)"}), record(3, affiliation={"title": "메가존소프트(주)"})])
        self.assertEqual(([j["_id"] for j in jobs], complete), (["id1"], True))
        self.assertEqual(len(self.load([record(1, affiliation={"title": "SRE 4팀"})], name="베스핀글로벌")[0]), 1)
    def test_career(self):
        def one(kind, over=0): j = self.load([record(1, career={"type": kind, "range": {"over": over, "below": 8}})])[0][0]; return j["_career"], j["_entry"]
        self.assertEqual(one("newcomer"), ("신입", None)); self.assertEqual(one("irrelevant"), ("경력무관", None))
        self.assertEqual(one("experienced", 3), ("경력", False)); self.assertEqual(one("experienced", 0), ("경력", None))
        self.assertEqual(self.load([record(1, career=None)])[0][0]["_career"], "")
    def test_closed(self):
        for kw in ({"status": "disabled"}, {"jobPostingIsActive": False}, {"reception": {"canSubmit": False}}):
            self.assertEqual(self.load([record(1, **kw)])[0][0]["jobStatus"], "closed")

class Recruiter(unittest.TestCase):
    TITLES = {1: ("AWS 클라우드 엔지니어 계약직", "NEW_CAREER"), 2: ("AWS 클라우드 세일즈 인턴", "INTERNSHIP"), 3: ("AWS 클라우드 엔지니어 (경력)", "CAREER")}
    def get(self, url, headers=None, body=None):
        self.assertEqual(headers, {"prefix": "smileshark.recruiter.co.kr"}); self.calls.append(url)
        if body is None: return {"jobDescription": "<div>주요업무</div><p>" + "AWS 인프라 구축과 운영 지원 " * 20 + "</p>"}
        return {"pagination": {"totalCount": 3}, "list": [{"positionSn": n, "title": t, "careerType": k, "submissionStatus": "IN_SUBMISSION", "openStatus": "OPEN", "startDateTime": "2026-11-04T10:00:00", "endDateTime": None} for n, (t, k) in self.TITLES.items()]}
    def test_collects_the_engineer_only(self):
        self.calls = []
        jobs, complete = ds.LISTINGS["스마일샤크"][0](self.get, "스마일샤크")
        self.assertTrue(complete); self.assertEqual([j["_entry"] for j in jobs], [None, None, False])
        self.assertFalse(any(u.endswith("/3") for u in self.calls)) # No detail request for experienced hires.
        src = next(s for s in json.loads((c.ROOT/"sources.json").read_text()) if s["company"] == "스마일샤크")
        with patch.object(c, "load_listing", return_value=(jobs, True, "")), patch.object(c, "fetch", side_effect=lambda u: c.HTML()), patch.object(c.time, "sleep"):
            r = c.collect(src, SimpleNamespace(browser=False, max_pages=1), None)
        self.assertEqual((r["status"], r["found"], r["nontech"]), ("검색 성공", 1, 1))
        self.assertEqual(r["candidates"][0][4], "https://smileshark.recruiter.co.kr/career/jobs/1")

class Nhn(unittest.TestCase):
    def setUp(self):
        p = patch.object(ds.time, "sleep"); p.start(); self.addCleanup(p.stop)
    def job(self, n, name, career, corp="NHN Cloud", end="2999-12-31T23:59:00"):
        return {"id": str(n), "corporation": {"name": corp, "regionCd": "KR"}, "name": name, "finishYn": "N", "postingYn": "Y", "postingStaDatetime": "2026-10-27T00:00:00",
                "postingEndDatetime": end, "careerType": {"cd": career}, "employeeType": {"name": "정규"}, "jobSeries": [{"name": "Infra Engineering"}]}
    def load(self, records):
        self.calls = []
        def get(url):
            self.calls.append(url); parts = urlsplit(url)
            if parts.path != "/v1/job-postings":
                return {"result": {"jobPostingContentsItems": [{"title": "주요 업무", "contents": ["클라우드 서버 운영 " * 15]}, {"title": "자격 요건", "contents": ["Linux와 네트워크 이해"], "footer": ""}]}}
            page = int(parse_qs(parts.query)["page"][0]); rows = records[page * 30:page * 30 + 30]
            return {"result": rows, "totalCount": len(rows)}
        return ds.LISTINGS["NHN Cloud"][0](get, "NHN Cloud")
    def test_keeps_one_affiliate_and_stores_only_new_graduate_work(self):
        others = [self.job(100 + n, "게임 서버 개발", "B002", corp="NHN") for n in range(30)]
        jobs, complete = self.load(others + [self.job(1, "클라우드 시스템 엔지니어", "B002", end="2099-01-03T23:59:00"), self.job(2, "스토리지 엔진 개발", "B003"), self.job(3, "회계", "B001")])
        self.assertTrue(complete); self.assertEqual([(j["_id"], j["_career"], j["_entry"]) for j in jobs], [("1", "신입", None), ("2", "경력", False), ("3", "경력무관", None)])
        self.assertEqual((jobs[0]["validThrough"], jobs[1]["validThrough"]), ("2099-01-03T23:59:00+09:00", None))
        self.assertFalse(any(u.endswith("/2") for u in self.calls))  # No detail request for experienced hires.
        src = next(s for s in json.loads((c.ROOT/"sources.json").read_text()) if s["company"] == "NHN Cloud")
        with patch.object(c, "load_listing", return_value=(jobs, True, "")), patch.object(c, "fetch", side_effect=lambda u: c.HTML()):
            r = c.collect(src, SimpleNamespace(browser=False, max_pages=1), None)
        self.assertEqual((r["status"], [x[4] for x in r["candidates"]]), ("검색 성공", ["https://careers.nhn.com/recruits/1"]))
    def test_a_full_last_page_needs_one_more_and_an_empty_board_is_not_complete(self):
        self.assertTrue(self.load([self.job(n, "법무", "B003") for n in range(30)])[1]); self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.load([]), ([], False))

class Requests(unittest.TestCase):
    def test_body_makes_a_json_post_in_both_loaders(self):
        class Reply:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def geturl(self): return "https://api.example/x"
            def read(self, n): return b"{}"
        sent = []
        with patch.object(c.urllib.request, "urlopen", side_effect=lambda r, timeout: sent.append(r) or Reply()):
            c.fetch_json("https://api.example/x", {"api.example"}, headers={"prefix": "p"}, body={"a": 1}); c.fetch_json("https://api.example/x", {"api.example"})
        with patch.object(dr, "open_url", side_effect=lambda o, r, t: sent.append(r) or Reply()):
            dr.fetch_json("https://api.example/x", {"api.example"}, headers={"prefix": "p"}, body={"a": 1})
        self.assertEqual([r.get_method() for r in sent], ["POST", "GET", "POST"])
        self.assertEqual((sent[2].data, sent[2].get_header("Prefix"), sent[2].get_header("Content-type")), (b'{"a": 1}', "p", "application/json"))

if __name__ == "__main__": unittest.main()
