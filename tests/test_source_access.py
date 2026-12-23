import datetime as dt
import io
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
import deadline_recheck
import job_identity
import platform_collector as pc
import platform_report
import rocketpunch_api as rp
from platform_sources import PAUSED, PAUSED_HOSTS, sources

SRC = next(s for s in sources() if s["name"] == "로켓펀치")
URL = "https://www.rocketpunch.com/jobs/77"
# Shapes follow the public API reference; labels are what these tests assume the code endpoints say.
CODES = {"seniorities": [{"code": "BEGINNER", "displayName": "신입", "description": ""}, {"code": "SENIOR", "displayName": "시니어", "description": ""}],
         "employment-types": [{"code": "FT", "displayName": "정규직", "description": ""}]}

def job(number=77, **changes):
    return {"jobId": number, "status": "published", "hiring": True, "title": "백엔드 개발자", "seniorities": ["BEGINNER"], "employmentTypes": ["FT"],
            "description": "<p>근무지: 서울 강남구</p>", "duty": "API 서버 개발", "minimumQualification": "Python <b>경험</b>", "preferredQualification": "경력 3년 이상",
            "company": {"name": "테스트기업", "size": "SMALL"}, "endAt": "2098-12-31T14:59:00Z", "startAt": "2026-12-20T00:00:00Z", "webUrl": f"https://www.rocketpunch.com/jobs/{number}?x=1", **changes}

class Api:
    """Fake server that also records what each request costs."""
    def __init__(self, jobs=(), fail=None):
        self.jobs, self.fail, self.calls, self.slept, self.time = list(jobs), fail, [], [], dt.datetime(2026, 12, 24, 6, 30, 50, tzinfo=rp.KST)
        self.client = rp.Client("rp_app_SECRET", self.open, lambda: self.time, self.sleep)
    def sleep(self, seconds):
        self.slept.append(seconds); self.time += dt.timedelta(seconds=seconds)
    def open(self, request, timeout):
        parts = urlsplit(request.full_url); self.calls.append((parts.path, parse_qs(parts.query)))
        if self.fail and "/codes/" not in parts.path: raise HTTPError("u", self.fail, "", {}, None)
        name = parts.path.rsplit("/", 1)[-1]
        data = CODES.get(name) or ({"items": self.jobs} if name == "jobs" else next(j for j in self.jobs if str(j["jobId"]) == name))
        return io.BytesIO(json.dumps(data).encode())

def classify(**changes):
    page = pc.Page(); page.feed(rp.detail_html(URL, Api([job(**changes)]).client))
    return pc.classify_detail(SRC, URL, "", page)

class Rocketpunch(unittest.TestCase):
    def test_row(self):
        row, why = classify()
        self.assertEqual(why, "")
        self.assertEqual((row[0], row[1], row[3], row[4], row[10], row[12]), ("rocketpunch-77", "테스트기업", "백엔드 개발자", "미확인", "정규직", "서울 강남구"))
        self.assertAlmostEqual(row[8] % 1, 1439/1440, 5)  # 14:59 UTC is 23:59 KST
        self.assertEqual(job_identity.board_ids(row[18]), {("rocketpunch", "77")})
    def test_not_saved(self):
        for changes in (dict(status="finish"), dict(hiring=False), dict(seniorities=["SENIOR"]), dict(minimumQualification="경력 3년 이상"), dict(title="마케팅 매니저"), dict(endAt="2020-01-01T00:00:00Z")):
            with self.subTest(changes): self.assertIsNone(classify(**changes)[0])
    def test_unknown_workplace_waits_for_review(self):
        row, why = classify(description="좋은 회사")
        self.assertTrue(row); self.assertIn("근무지 미공개", why)
        self.assertEqual(classify(description="좋은 회사", workType="REMOTE")[1], "")
    def test_open_ended(self): self.assertEqual(classify(endAt=None)[0][8], "수시")
    def test_content_cannot_break_out_of_the_page(self):
        row, _ = classify(duty="서버 </script><h1>다른 제목</h1> & 개발")
        self.assertEqual(row[3], "백엔드 개발자")
    def queries(self, api, **k): return rp.queries(SimpleNamespace(max_queries=38), api.client, dt.date(2026, 12, 24))
    def test_daily_budget(self):
        api = Api([job(n) for n in range(1, 11)])
        found, errors, attempts, success = self.queries(api)
        self.assertEqual((len(found), errors, attempts, success), (10, [], 2, 2))
        for n in range(1, 11): rp.detail_html(f"https://www.rocketpunch.com/jobs/{n}", api.client)
        lists = [q for path, q in api.calls if path == "/v1/jobs"]
        self.assertEqual([q["pageSize"] for q in lists], [["10"]]*2); self.assertEqual(lists[0]["seniorities"], ["BEGINNER"])
        self.assertEqual(len(lists)*10+SRC["max_details"], 30)
        self.assertEqual(api.slept, [11, 60])  # ten records per calendar minute
    def test_words_rotate(self):
        used = set()
        for i in range(5):
            api = Api(); rp.queries(SimpleNamespace(max_queries=38), api.client, dt.date(2026, 12, 24)+dt.timedelta(days=i))
            used |= {q["keyword"][0] for path, q in api.calls if path == "/v1/jobs"}
        self.assertEqual(used, set(rp.WORDS))
    def test_failures_are_reported_without_the_key(self):
        for code, text in ((403, "승인 필요"), (401, "HTTP 401"), (429, "HTTP 429")):
            found, errors, _, success = self.queries(Api(fail=code))
            self.assertEqual((found, success), ({}, 0)); self.assertIn(text, errors[0]); self.assertNotIn("SECRET", str(errors))
            self.assertNotEqual(platform_report.error_type(errors[0]), "기타 오류")
        self.assertIn("링크 형식", self.queries(Api([job(webUrl="https://evil.example/jobs/77")]))[1][0])
    def test_no_key_is_partial_not_a_crash(self):
        with patch.dict(os.environ): 
            os.environ.pop("ROCKETPUNCH_API_KEY", None); result = {}
            args = SimpleNamespace(detail_url=None, max_details=2, max_queries=2, max_pages=1, browser=True)
            pc.run_source(SRC, args, None, result, lambda: None, [])
        self.assertEqual((result["status"], result["errors"]), ("목록 미확인", ["로켓펀치 API 키 미등록"]))
    def test_run(self):
        api = Api([job(n) for n in range(1, 11)]); result = {}
        with patch.object(rp, "client", return_value=api.client), patch("platform_collector.time.sleep"):
            pc.run_source(SRC, SimpleNamespace(detail_url=None, max_details=25, max_queries=38, max_pages=1, browser=True), None, result, lambda: None, [])
        self.assertEqual((result["status"], result["details"], result["found"], result["errors"]), ("부분 확인", 10, 10, []))

class Paused(unittest.TestCase):
    def test_hosts_are_never_requested(self):
        with patch("platform_collector.urlopen") as opened, patch("deadline_recheck.open_url") as recheck:
            for host in PAUSED_HOSTS:
                url = f"https://www.{host}/wd/1"
                with self.assertRaises(RuntimeError): pc.fetch_page(url)
                with self.assertRaises(deadline_recheck.AuditError): deadline_recheck.fetch_page(url, {f"www.{host}"})
                with self.assertRaises(deadline_recheck.AuditError): deadline_recheck.BrowserFallback(True).render(url, {f"www.{host}"})
            opened.assert_not_called(); recheck.assert_not_called()
    def test_not_selected(self):
        seen = []
        with tempfile.TemporaryDirectory() as t, patch("builtins.print"), patch("sys.argv", ["x", "--report", t+"/r.json"]), \
             patch.object(pc, "run_source", side_effect=lambda s, a, sh, r, *_: (seen.append(s["name"]), r.update(name=s["name"], status="부분 확인"))):
            pc.main()
        self.assertFalse(set(seen) & set(PAUSED)); self.assertIn("로켓펀치", seen)
        with patch("sys.argv", ["x", "--source", "원티드"]), patch("sys.stderr"), self.assertRaises(SystemExit) as e: pc.main()
        self.assertEqual(e.exception.code, 3)
    def test_matrix_numbers_are_stable(self):
        # Encrypted recovery files are stored by number, so existing sources must not move.
        names = [s["name"] for s in sources()]
        self.assertEqual(names[:5], ["사람인", "잡코리아", "자소설닷컴", "원티드", "잡알리오"]); self.assertEqual(names[-1], "로켓펀치")

if __name__ == "__main__": unittest.main()
