import json
import os
import tempfile
import unittest
from unittest.mock import patch
import collector as c

COMPANY = json.loads((c.ROOT/"sources.json").read_text())[0]["company"]
RESULT = {"company": COMPANY, "status": "부분 확인", "detail_links": 2, "found": 1, "details": 2, "saved": 0,
          "reason": "잠정 후보 1건; detail https://example.com/jobs/77 HTTP Error 404",
          "candidates": [["", COMPANY, "", "Zebra Engineer"]],
          "review": [{"url": "https://example.com/jobs/78", "label": "Giraffe Engineer", "reason": "상세/저장 오류"}]}


class CoreReportTests(unittest.TestCase):
    def report(self, *extra, env=None):
        with tempfile.TemporaryDirectory() as t:
            path = os.path.join(t, "r.json")
            with patch.dict(os.environ, env or {}), patch("sys.argv", ["x", "--source", COMPANY, "--report", path, *extra]), \
                 patch.object(c, "collect", return_value=dict(RESULT)):
                if env is None: os.environ.pop("GITHUB_ACTIONS", None)
                try: c.main()
                except SystemExit: pass
            return open(path, encoding="utf-8").read() if os.path.exists(path) else ""

    def test_report_has_counts_only(self):
        text = self.report(env={"GITHUB_ACTIONS": "true"}); got = json.loads(text)[0]
        self.assertEqual((got["found"], got["detail_links"], got["review_reasons"]), (1, 2, {"상세/저장 오류": 1}))
        for secret in ("Zebra", "Giraffe", "example.com"): self.assertNotIn(secret, text)

    def test_details_are_local_only(self):
        self.assertIn("Zebra", self.report("--show-candidates"))
        self.assertEqual(self.report("--show-candidates", env={"GITHUB_ACTIONS": "true"}), "")


if __name__ == "__main__": unittest.main()
