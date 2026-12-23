import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError
import collector as c
import deadline_recheck
import deep_collector
import platform_collector
import platform_report
from test_platform_collector import URL, posting, source

ROOT = Path(__file__).resolve().parents[1]

def html(text):
    page = c.HTML(); page.feed(text); return page

class ExitCode(unittest.TestCase):
    def code(self, *statuses, **extra):
        return c.exit_code([dict(status=s, **extra) for s in statuses])
    def test_table(self):
        self.assertEqual(self.code("검색 성공", "검색 성공"), 0)
        self.assertEqual(self.code("검색 성공", "부분 확인"), 2)
        self.assertEqual(self.code("부분 확인", "접근 실패"), 2)
        self.assertEqual(self.code("접근 실패", "접근 실패"), 3)
        self.assertEqual(self.code("검색 성공", "실행 오류"), 3)
        self.assertEqual(self.code("부분 확인", store_error=True), 3)
        self.assertEqual(self.code(), 0)

class Core(unittest.TestCase):
    def run_main(self, sheet, *argv, detail="<h1>백엔드 개발자 신입</h1><p>정규직</p>"):
        listing = html('<a href="/jobs/role/1">백엔드 개발자 신입</a>')
        fetch = lambda url: listing if not url.endswith("/role/1") else html(detail)
        with tempfile.TemporaryDirectory() as d, patch.object(c, "fetch", fetch), patch.object(c, "Sheet", sheet), \
             patch("sys.argv", ["collector.py", "--source", "당근", "--report", d+"/r.json", *argv]), patch("builtins.print"):
            return c.main()
    def sheet(self, **methods):
        base = dict(save=lambda row: True, hold=lambda row, why: True, record=lambda *a: None)
        return lambda: SimpleNamespace(**{**base, **methods})
    def broken(self, *a):
        raise RuntimeError("down")
    def test_partial(self):
        self.assertEqual(self.run_main(None), 2)
        self.assertEqual(self.run_main(self.sheet(), "--write"), 2)
    def test_db_errors(self):
        self.assertEqual(self.run_main(self.broken, "--write"), 3)
        self.assertEqual(self.run_main(self.sheet(save=self.broken), "--write"), 3)
        self.assertEqual(self.run_main(self.sheet(record=self.broken), "--write"), 3)
        doubtful = "<h1>백엔드 개발자 신입</h1><p>지원자격: 2026년 8월 졸업예정자</p>"
        self.assertEqual(self.run_main(self.sheet(hold=self.broken), "--write", detail=doubtful), 3)

class Platform(unittest.TestCase):
    def run_main(self, *argv, **patches):
        with tempfile.TemporaryDirectory() as t, patch("sys.argv", ["x", "--report", t+"/r.json", *argv]), patch("builtins.print"), \
             patch("platform_collector.time.sleep"), patch.multiple(platform_collector, **{"PAUSED": {}, **patches}):
            return platform_collector.main()
    def test_failed_review_note_is_a_db_error(self):
        page = posting(description="신입 백엔드 서버 개발<br>2026년 8월 졸업자"); page.final_url = URL
        for error, code in ((RuntimeError("down"), 3), (None, 2)):
            sheet = Mock(); sheet.hold.side_effect = error; sheet.verify_candidates.return_value = []
            self.assertEqual(self.run_main("--source", "원티드", "--write", "--detail-url", URL, load_key=lambda **k: None,
                                           PlatformSheet=lambda: sheet, fetch_page=lambda u: (page, "")), code)
    def test_every_source_blocked(self):
        def deny(url, *a): raise HTTPError(url, 403, "", {}, None)
        self.assertEqual(self.run_main(fetch_page=deny), 3)
        self.assertEqual(self.run_main("--source", "원티드", fetch_page=deny), 2)
    def test_confirmed_empty_list_is_reached(self):
        result, args = {}, SimpleNamespace(detail_url=None, max_details=2)
        for success, status in ((1, "부분 확인"), (0, "접근 실패")):
            with patch.object(platform_collector, "discover", return_value=({}, ["목록 HTTPError HTTP 403"], 2, success)):
                platform_collector.run_source(source("한국장애인고용공단"), args, None, result, lambda: None, [])
            self.assertEqual(result["status"], status)
    def verify(self, statuses, planned=None):
        """statuses go through the same summarize() that each matrix job runs."""
        matrix = json.dumps({"include": [{"id": i, "name": "x"} for i in range(planned or len(statuses))]})
        with tempfile.TemporaryDirectory() as t, patch("builtins.print"), patch.dict("os.environ"):
            os.environ.pop("GITHUB_STEP_SUMMARY", None)
            for i, status in enumerate(statuses):
                report = Path(t, f"report-{i}")
                if status: report.write_text(json.dumps([{"status": status}]), encoding="utf-8")
                platform_report.summarize(report, "원티드", f"{t}/platform-status-{i}.json")
            return platform_report.verify(t, matrix)
    def test_workflow_verify(self):
        for statuses, code in ((["접근 실패", "부분 확인"], 0), (["접근 실패", "목록 미확인"], 3), (["실행 오류"], 3),
                               (["저장 미완료"], 3), (["알 수 없는 상태"], 3), ([None], 3)):
            with self.subTest(statuses): self.assertEqual(self.verify(statuses), code)
        self.assertEqual(self.verify(["부분 확인"], planned=11), 3)

class Usage(unittest.TestCase):
    def test_bad_arguments_are_not_partial(self):
        for module in (c, deep_collector, platform_collector, deadline_recheck):
            with patch("sys.argv", ["x", "--no-such-option"]), patch("sys.stderr"), self.assertRaises(SystemExit) as e:
                module.main()
            self.assertEqual(e.exception.code, 3, module.__name__)

class Queue(unittest.TestCase):
    def test_no_waiting_run_is_replaced(self):
        found = 0
        for path in (ROOT/".github/workflows").glob("*.yml"):
            text = path.read_text(encoding="utf-8")
            if "core-job-collector" in text:
                found += 1
                self.assertRegex(text, r"cancel-in-progress: false\n  queue: max\b", path.name)
        self.assertEqual(found, 5)

if __name__ == "__main__": unittest.main()
