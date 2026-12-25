import datetime as dt
import unittest
from unittest.mock import Mock, patch
import collector as c
import deep_collector as d
import job_identity as ji
import platform_collector as pc

TODAY = dt.date(2026, 12, 23)
def row(id="", company="A사", number="", title="백엔드 개발자", url="", end="수시", source="", state="", location=""):
    r = [""]*19
    r[0], r[1], r[2], r[3], r[4], r[8], r[9], r[12], r[18] = id, company, number, title, url, end, state, location, source
    return r
def wanted(n, **k): return row(id="wanted-"+n, number=n, source="Python 원티드; https://www.wanted.co.kr/wd/"+n, **k)

def saramin(n, **k): return row(id="saramin-"+n, number=n, source="Python 사람인; https://m.saramin.co.kr/job-search/view?rec_idx="+n, **k)

def serial(day, hour=0):
    return (day-dt.date(1899, 12, 30)).days + hour/24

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
        with patch.object(pc, "now", return_value=dt.datetime.combine(TODAY, dt.time(), ji.KST)):
            platform_kind = pc.match_kind(old, new)
        out.add({"similar": "review"}.get(platform_kind, platform_kind))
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
    def test_same_number_different_board_different_title(self):
        a = saramin("12345", title="서버 개발")
        b = wanted("12345", title="데이터 분석")
        self.assertEqual(self.kinds(a, b), "")
        self.assertEqual(self.kinds(b, a), "")

    def test_unscoped_and_placeholder_numbers_are_not_identity(self):
        for number in ("12345", "", "미확인", "미공개", "없음", "-", "N/A", "unknown"):
            with self.subTest(number=number):
                a = row("a", number=number, title="서버 개발")
                b = row("b", number=number, title="데이터 분석")
                self.assertEqual(self.kinds(a, b), "")
                a[0], b[0] = "wanted-old", "wanted-new"
                if number != "12345":
                    # Platform extra() may also expose an unknown number from the ID prefix.
                    self.assertEqual(self.kinds(a, b), "")

    def test_source_labels_scope_legacy_numbers_without_urls(self):
        a = row("legacy-a", number="12345", title="서버 개발", source="사람인")
        b = row("legacy-b", number="12345", title="데이터 분석", source="원티드")
        self.assertEqual(self.kinds(a, b), "")
        b[18] = "Python 사람인"
        self.assertEqual(ji.classify(a, b, today=TODAY), "duplicate")
        self.assertEqual(ji.classify(a, b, bulk=True, today=TODAY), "")

    def test_unknown_record_id_does_not_promote_placeholder_number(self):
        for fake_id in ("미확인", "wanted-미확인"):
            with self.subTest(fake_id=fake_id):
                a = row(fake_id, number="미확인", title="서버 개발")
                b = row(fake_id, number="미확인", title="데이터 분석")
                self.assertEqual(self.kinds(a, b), "")

    def test_official_number_requires_same_source(self):
        a = row("a", number="12345", title="서버 개발", url="https://careers.example.com/jobs/backend")
        b = row("b", number="12345", title="데이터 분석", url="https://jobs.example.net/jobs/data")
        self.assertEqual(self.kinds(a, b), "")
        b[4] = "https://careers.example.com/jobs/data"
        self.assertEqual(ji.classify(a, b, today=TODAY), "duplicate")
        self.assertEqual(ji.classify(a, b, bulk=True, today=TODAY), "")

    def test_same_board_identity_without_title_match(self):
        a = saramin("12345", title="서버 개발")
        b = row("other", number="12345", title="데이터 분석",
                source="https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=12345")
        self.assertEqual(ji.classify(a, b, today=TODAY), "duplicate")
        self.assertEqual(ji.classify(a, b, bulk=True, today=TODAY), "")

    def test_cross_board_conflicting_location(self):
        for a, b in (("서울", "부산"), ("서울 강남구", "서울 송파구"),
                     ("경기 성남시", "경기도 수원시")):
            with self.subTest(a=a, b=b):
                old, new = saramin("12345", location=a), wanted("12345", location=b)
                self.assertEqual(self.kinds(old, new), "review")
                self.assertEqual(self.kinds(new, old), "review")

    def test_details_conflict_requires_both_sources(self):
        for number in ("", "미확인", "12345"):
            with self.subTest(number=number):
                old = row("legacy", number=number, location="서울",
                          end=serial(TODAY))
                new = row("official", number="30005851", location="부산",
                          url="https://recruit.example.com/view?annoId=30005851",
                          end=serial(TODAY+dt.timedelta(days=1), 18))
                self.assertEqual(self.kinds(old, new), "duplicate")
                self.assertEqual(self.kinds(new, old), "duplicate")

    def test_source_confirmed_by_url_even_without_number(self):
        old = row("legacy", location="서울", source="https://www.saramin.co.kr/jobs/view?rec_idx=12345")
        new = wanted("12345", location="부산")
        self.assertEqual(self.kinds(old, new), "review")
        self.assertEqual(self.kinds(new, old), "review")

    def test_cross_board_compatible_or_unknown_location(self):
        for a, b in (("서울", "서울 강남구"), ("서울특별시 강남구", "서울 강남구"),
                     ("Seoul, Korea", "서울 강남구"), ("경기도 성남시", "경기 성남시 분당구"),
                     ("서울; 부산", "부산 해운대구"), ("광주시", "경기 광주시"), ("미확인", "부산"),
                     ("", "서울"), ("지역무관", "서울")):
            with self.subTest(a=a, b=b):
                self.assertEqual(self.kinds(saramin("12345", location=a), wanted("12345", location=b)), "duplicate")

    def test_comma_separated_districts_inherit_region_and_city(self):
        for a, b, expected in (
            ("서울 영등포구, 구로구, 양천구", "서울 구로구", "duplicate"),
            ("서울 영등포구, 구로구, 양천구", "서울 양천구", "duplicate"),
            ("서울 영등포구, 구로구, 양천구", "서울 강남구", "review"),
            ("서울 영등포구, 구로구, 양천구", "부산 영도구", "review"),
            ("경기 성남시 분당구, 수정구", "경기도 성남시 수정구", "duplicate"),
            ("경기 성남시 분당구, 수정구", "경기 수원시 영통구", "review"),
            ("서울 강남구, 부산 해운대구, 수영구", "부산 수영구", "duplicate"),
            ("서울 강남구, 부산 해운대구, 수영구", "서울 수영구", "review"),
        ):
            with self.subTest(a=a, b=b):
                old, new = saramin("12345", location=a), wanted("12345", location=b)
                self.assertEqual(self.kinds(old, new), expected)
                self.assertEqual(self.kinds(new, old), expected)

    def test_open_ended_location_list_cannot_prove_conflict(self):
        for a, b in (("서울 강남구 외", "서울 구로구"),
                     ("서울 강남구 외", "부산 해운대구"),
                     ("서울 강남구 외 2곳", "경기 성남시"),
                     ("서울 강남구, 기타 지역 외", "서울 송파구")):
            with self.subTest(a=a, b=b):
                old, new = saramin("12345", location=a), wanted("12345", location=b)
                self.assertEqual(self.kinds(old, new), "duplicate")
                self.assertEqual(self.kinds(new, old), "duplicate")

    def test_cross_board_deadline_day_conflict(self):
        day = dt.date(2026, 12, 30)
        old = saramin("12345", end=serial(day, 9))
        new = wanted("12345", end=serial(day+dt.timedelta(days=1), 9))
        self.assertEqual(self.kinds(old, new), "review")
        self.assertEqual(self.kinds(new, old), "review")
        new[8] = "2026-12-31"
        self.assertEqual(self.kinds(old, new), "review")

    def test_cross_board_same_day_regardless_of_time(self):
        day = dt.date(2026, 12, 30)
        for other in (serial(day), serial(day, 23), "2026-12-30", "2026-12-29T15:30:00Z"):
            with self.subTest(other=other):
                self.assertEqual(self.kinds(saramin("12345", end=serial(day, 9)), wanted("12345", end=other)), "duplicate")

    def test_midnight_deadline_tolerance(self):
        day = dt.date(2026, 12, 30)
        next_day = day+dt.timedelta(days=1)
        for a, b, expected in (
            (serial(day, 23+59/60), serial(next_day), "duplicate"),
            ("2026-12-30T23:59:00+09:00", "2026-12-30T15:00:00Z", "duplicate"),
            (dt.datetime(2026, 12, 30, 23, 59, 59), dt.datetime(2026, 12, 31, 0, 0, 59), "duplicate"),
            (serial(day, 23+58/60), serial(next_day), "review"),
            ("2026-12-30T23:58:59", "2026-12-31T00:00:00", "review"),
            ("2026-12-30T23:59:00", "2026-12-31", "review"),
        ):
            with self.subTest(a=a, b=b):
                old, new = saramin("12345", end=a), wanted("12345", end=b)
                self.assertEqual(self.kinds(old, new), expected)
                self.assertEqual(self.kinds(new, old), expected)

    def test_unknown_deadlines_do_not_conflict(self):
        for unknown in ("", "수시", "미공개", "미확인", None):
            with self.subTest(unknown=unknown):
                date = serial(dt.date(2026, 12, 30))
                self.assertEqual(self.kinds(saramin("12345", end=unknown), wanted("12345", end=date)), "duplicate")
                self.assertEqual(self.kinds(saramin("12345", end=date), wanted("12345", end=unknown)), "duplicate")

    def test_known_same_posting_survives_changed_details(self):
        a = wanted("12345", location="서울", end="2026-12-30")
        b = wanted("12345", location="부산", end="2026-12-31")
        self.assertEqual(self.kinds(a, b), "duplicate")

    def test_number_is_not_a_substring(self):
        self.assertEqual(ji.classify(wanted("2222", company="B사", title="다름"), wanted("222"), today=TODAY), "")
    def test_region_tags(self):
        self.assertTrue(ji.same_title("[NAVER CLOUD] 서버 개발 모집", "서버 개발"))
        self.assertFalse(ji.same_title("[서울] 서버 개발", "[부산] 서버 개발"))
    def test_bulk_url_with_other_role(self):
        url = "https://careers.daangn.com/jobs/role/1"
        a, b = row("a", "당근", "1", "서버 개발", url), row("b", "당근", "1", "데이터 분석", url)
        self.assertEqual((ji.classify(a, b, bulk=True, today=TODAY), ji.classify(a, b, today=TODAY)), ("", "duplicate"))

class Save(unittest.TestCase):
    def test_repost_goes_to_history_once(self):
        for cls, kind in ((c.Sheet, True), (d.DeepSheet, True), (pc.PlatformSheet, "similar")):
            tabs = {c.DB: [c.HEAD, wanted("111")], c.HISTORY: []}
            s = cls.__new__(cls)
            s.read = lambda tab, rng: tabs[tab]
            s._append_verified = Mock(side_effect=lambda tab, rng, r: tabs[tab].append(r))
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
