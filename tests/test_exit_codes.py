import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import collector as c
import deadline_recheck
import deep_collector
import platform_collector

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
