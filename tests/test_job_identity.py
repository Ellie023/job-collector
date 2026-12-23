import datetime as dt
import unittest
from unittest.mock import Mock
import collector as c
import deep_collector as d
import job_identity as ji
import platform_collector as pc

TODAY = dt.date(2026, 12, 23)
def row(id="", company="A사", number="", title="백엔드 개발자", url="", end="수시", source="", state=""):
    r = [""]*19
    r[0], r[1], r[2], r[3], r[4], r[8], r[9], r[18] = id, company, number, title, url, end, state, source
    return r
def wanted(n, **k): return row(id="wanted-"+n, number=n, source="Python 원티드; https://www.wanted.co.kr/wd/"+n, **k)

class Employer(unittest.TestCase):
    def test_same(self):
        for a, b in (("네이버클라우드", "NAVER Cloud"), ("비바리퍼블리카", "토스"), ("(주)에이컴퍼니", "에이컴퍼니(ACOMPANY)"),
                     ("(재)에이재단", "에이재단"), ("에스에이피(SAP)", "SAP Korea"), ("몰로코", "Moloco Inc.")):
            self.assertTrue(ji.same_employer(a, b), (a, b)); self.assertTrue(ji.same_employer(b, a), (b, a))
    def test_different(self):
        for a, b in (("네이버", "네이버클라우드"), ("A전자(DS)", "B전자(DS)"), ("카이트", "카이트로닉스"), ("", ""), ("토스", "토스뱅크")):
            self.assertFalse(ji.same_employer(a, b), (a, b))

class Classify(unittest.TestCase):
    def kinds(self, old, new):
        """All collectors must agree on certain duplicates and reposts."""
        out = {ji.classify(old, new, today=TODAY), ji.classify(old, new, bulk=True, today=TODAY)}
        out.add({"similar": "review"}.get(pc.match_kind(old, new), pc.match_kind(old, new)))
        self.assertEqual(len(out), 1, out)
        return out.pop()
    def test_alias_duplicate(self):
        self.assertEqual(self.kinds(row("x", "네이버클라우드"), wanted("222", company="NAVER Cloud")), "duplicate")
    def test_repost_is_reviewed(self):
        self.assertEqual(self.kinds(wanted("111"), wanted("222")), "review")
        self.assertEqual(self.kinds(row("saramin-9", number="9", end=40000.0), wanted("222")), "review")
        self.assertEqual(self.kinds(row("saramin-9", number="9", state="마감됨"), wanted("222")), "review")
    def test_other_board_is_duplicate(self):
        self.assertEqual(self.kinds(row("saramin-9", number="9"), wanted("222")), "duplicate")
    def test_official_numbers(self):
        a, b = (row(n, "당근", n, url="https://careers.daangn.com/jobs/role/"+n) for n in ("101", "102"))
        self.assertEqual(self.kinds(a, b), "review")
        self.assertEqual(self.kinds(a, [*b[:4], a[4]+"/?utm_source=x", *b[5:]]), "duplicate")
    def test_number_is_not_a_substring(self):
        self.assertEqual(ji.classify(wanted("2222", company="B사", title="다름"), wanted("222")), "")
    def test_region_tags(self):
        self.assertTrue(ji.same_title("[NAVER CLOUD] 서버 개발 모집", "서버 개발"))
        self.assertFalse(ji.same_title("[서울] 서버 개발", "[부산] 서버 개발"))
    def test_bulk_url_with_other_role(self):
        url = "https://careers.daangn.com/jobs/role/1"
        a, b = row("a", "당근", "1", "서버 개발", url), row("b", "당근", "1", "데이터 분석", url)
        self.assertEqual((ji.classify(a, b, bulk=True), ji.classify(a, b)), ("", "duplicate"))

class Save(unittest.TestCase):
    def test_repost_goes_to_history_once(self):
        for cls, kind in ((c.Sheet, True), (d.DeepSheet, True), (pc.PlatformSheet, "similar")):
            tabs = {c.DB: [c.HEAD, wanted("111")], c.HISTORY: []}
            s = cls.__new__(cls)
            s.read = lambda tab, rng: tabs[tab]
            s.append_verified = Mock(side_effect=lambda tab, rng, r: tabs[tab].append(r))
            for _ in range(2): self.assertIn(s.save(wanted("222")), (False, "similar"))
            self.assertEqual(len(tabs[c.DB]), 2, cls)
            self.assertEqual([(h[1], h[3], h[8]) for h in tabs[c.HISTORY]], [(c.REVIEW_TASK, "검토 필요", "백엔드 개발자 | https://www.wanted.co.kr/wd/222")])

class Jasoseol(unittest.TestCase):
    def test_utc_clock(self):
        body = "코스콤 2026년 9월 7일 00:00 ~ 2026년 9월 21일 08:00 (1일 남음)"
        self.assertEqual(ji.jasoseol_deadline(body), "2026-09-21T17:00:00+09:00")
        self.assertEqual(ji.jasoseol_deadline("2026년 12월 10일 15:00 ~ 2026년 12월 31일 14:59(8일 남음)"), "2026-12-31T23:59:00+09:00")
    def test_unproven_clock_keeps_only_the_date(self):
        self.assertEqual(ji.jasoseol_deadline("2026년 12월 10일 00:00 ~ 2026년 12월 31일 23:59"), "2026-12-31")
        self.assertEqual(ji.jasoseol_clock("2026-12-31T18:00"), "2026-12-31")
        self.assertEqual(ji.jasoseol_clock("2026-12-31"), "2026-12-31")
        self.assertIsNone(ji.jasoseol_deadline("2026년 1월 1일 00:00 ~ 2026년 1월 2일 08:00 추천 2026년 1월 1일 00:00 ~ 2026년 1월 9일 08:00"))
    def test_platform_row(self):
        from test_platform_collector import posting, source
        page = posting(body="2098년 12월 10일 15:00 ~ 2098년 12월 31일 14:59(8일 남음)")
        r, why = pc.classify_detail(source("자소설닷컴"), "https://jasoseol.com/recruit/1", "", page)
        self.assertFalse(why); self.assertAlmostEqual(r[8] % 1, 1439/1440, 5)

if __name__ == "__main__": unittest.main()
