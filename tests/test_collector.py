import unittest
from collector import HTML, canonical, deadline_serial, links, screen, classify, same, HEAD
class CollectorTests(unittest.TestCase):
    def test_links(self):
        src={"company":"당근","url":"https://careers.daangn.com/jobs/","detail":"/jobs/role/[^/?#]+"}
        self.assertEqual(len(links(src,[("/jobs/role/123","Backend Engineer 인턴"),("https://evil.com/jobs/role/3","인턴"),("/jobs/","Jobs"),("/jobs/role/123?utm_source=test","duplicate")])),1)
    def test_screen(self):
        self.assertTrue(screen("Backend Engineer (인턴)"))
        self.assertFalse(screen("Frontend Engineer 인턴"))
        self.assertFalse(screen("Senior Network Engineer 경력"))
        self.assertTrue(screen("운영지원 어시스턴트"))
        self.assertFalse(screen("마케팅 인턴"))
    def test_deadline(self):
        self.assertEqual(deadline_serial("수시")[0],"수시")
        self.assertEqual(deadline_serial("2026-12-27")[0],46383)
        self.assertIn("시각 미공개",deadline_serial("2026-12-27")[1])
    def test_duplicate(self):
        a=["a","당근","123","인턴","https://careers.daangn.com/jobs/role/123/"]
        b=["b","당근","","인턴","https://careers.daangn.com/jobs/role/123?utm_source=x"]
        self.assertTrue(same(a,b))
        self.assertFalse(same(a,["c","당근","456","다른 팀 인턴","https://careers.daangn.com/jobs/role/456"]))
    def test_row(self):
        src={"company":"당근","url":"https://careers.daangn.com/jobs/"}
        h=HTML();h.feed('<h1>Backend Engineer 인턴</h1><p>지원하기 장애인 우대</p><script type="application/ld+json">{"@type":"JobPosting","title":"Backend Engineer 인턴","validThrough":"2099-12-31"}</script>')
        row=classify(src,"https://careers.daangn.com/jobs/role/123","Backend Engineer 인턴",h)
        self.assertEqual(len(row),len(HEAD));self.assertEqual(row[15],"미확인");self.assertEqual(row[9],"미확인")
    def test_closed(self):
        h=HTML();h.feed("<h1>Backend 인턴</h1><p>마감된 공고</p>")
        self.assertIsNone(classify({"company":"당근","url":"https://careers.daangn.com/jobs/"},"https://careers.daangn.com/jobs/role/1","Backend 인턴",h))
if __name__=="__main__": unittest.main()
