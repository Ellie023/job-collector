import unittest, urllib.error
from training.collector import extract, visit, collect

class CollectorTests(unittest.TestCase):
    def test_scope_and_links(self):
        html='<nav>모집 12/30</nav><article><h2>클라우드 교육</h2><p>모집 2026.12.03~12.30</p><a href="/course/1">교육과정 모집</a><a href="https://evil.example/apply">모집 신청</a><p>연락처 test@example.com</p></article>'
        evidence,links=extract(html,"https://example.com/list")
        self.assertTrue(any("2026.12.03" in s for s in evidence))
        self.assertNotIn("https://evil.example/apply",links)
        self.assertIn("https://example.com/course/1",links)
        self.assertFalse(any("test@example.com" in s for s in evidence))
    def test_error_and_independent_followup(self):
        def getter(u):
            if u.endswith("/bad"): raise urllib.error.HTTPError(u,503,"unavailable",None,None)
            return "<p>반도체 교육 모집 2027.01.11</p>"
        report=collect({"id":"t","kind":"semiconductor","urls":["https://example.com/bad","https://example.com/good"]},getter)
        self.assertEqual([p["status"] for p in report["pages"]],["access_error","evidence"])
        self.assertEqual(report["coverage"],"partial")
    def test_empty_not_success(self):
        self.assertEqual(visit("https://example.com",lambda u:"<script>app</script>")["status"],"partial")
    def test_closed_evidence_not_open(self):
        r=visit("https://example.com",lambda u:"<p>반도체 교육 모집마감 2026.12.24</p>")
        self.assertIn("모집마감",r["evidence"][0])
        self.assertNotIn("open",r)
    def test_source_groups(self):
        import json
        from training.collector import SOURCES
        src=json.loads(SOURCES.read_text())
        self.assertEqual(len({s["id"] for s in src}),len(src))
        self.assertEqual({s["kind"] for s in src},{"bootcamp","semiconductor","experience"})
if __name__=="__main__": unittest.main()
