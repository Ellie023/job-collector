"""Period strings copied in format from the live official pages (2026-12-23)."""
import datetime as dt, unittest
from training.periods import parse_periods, signals

NOW = dt.datetime(2026, 12, 23, 12, 0)
D = dt.date


def recruit(text, now=NOW):
    return [(p["start"], p["end"]) for p in parse_periods(text, now.date()) if p["kind"] == "recruitment"]


def states(*evidence, now=NOW):
    return [s["state"] for s in signals(list(evidence), now)]


class PeriodTests(unittest.TestCase):
    def test_ksti_detail(self):
        text = "접수 기간: 2026년09월10일(목) 10:00 ~2026년11월11일(수) 10:00 교육 기간: 2026년11월11일(수) ~2026년11월11일(수)"
        self.assertEqual(recruit(text), [(D(2026, 9, 10), D(2026, 11, 11))])
        self.assertEqual(states(text), ["closed"])

    def test_microsoft_irregular_spacing(self):
        text = "수강 기간 2026.12.07 ~ 2027.06.03 모집 기간 얼리버드 전형 : ~ 2026. 11. 01 까지 일반 전형 : 2026 .11 02. ~ 2026. 11. 15."
        self.assertEqual(recruit(text), [(None, D(2026, 11, 1)), (D(2026, 11, 2), D(2026, 11, 15))])
        self.assertEqual(states(text), ["closed", "closed"])

    def test_course_period_is_not_recruitment(self):
        self.assertEqual(states("수강 일정 : 2026.09.07 ~ 2027. 03.05"), [])

    def test_ssafy_year_from_weekday(self):
        self.assertEqual(recruit("지원서 접수 10.26(월) ~ 11.09(월)"), [(D(2026, 10, 26), D(2026, 11, 9))])

    def test_missing_year_without_weekday_is_ignored(self):
        self.assertEqual(states("모집 10.26 ~ 11.09"), [])

    def test_kb_slash_deadline(self):
        text = "모집기간 : 2026/12/20(일) 23:59까지 교육기간 : 2026/12/31(목) - 2027/6/25(금) - 총 960시간"
        self.assertEqual(recruit(text), [(None, D(2026, 12, 20))])
        self.assertEqual(states(text), ["closed"])

    def test_work24_iso_and_short_year(self):
        self.assertEqual(recruit("모집기간: 2026-12-07 ~ 2026-12-16"), [(D(2026, 12, 7), D(2026, 12, 16))])
        self.assertEqual(recruit("모집기간: 26.06.15~06.21"), [(D(2026, 6, 15), D(2026, 6, 21))])

    def test_range_crossing_new_year(self):
        self.assertEqual(recruit("모집 2026.12.20 ~ 1.10"), [(D(2026, 12, 20), D(2027, 1, 10))])

    def test_deadline_day_uses_time(self):
        self.assertEqual(states("모집 2026.12.01 ~ 2026.12.23 10:00"), ["closed"])
        self.assertEqual(states("모집 2026.12.01 ~ 2026.12.23 18:00"), ["closes_today"])
        self.assertEqual(states("모집 2026.12.01 ~ 2026.12.23"), ["closes_today"])

    def test_open_and_upcoming(self):
        self.assertEqual(states("모집 2026.12.01 ~ 2026.12.30"), ["open"])
        self.assertEqual(states("모집 2027.01.04 ~ 2027.01.30"), ["upcoming"])

    def test_start_without_deadline_is_not_open(self):
        self.assertEqual(states("모집 2026.12.01 ~ 선착순 마감"), ["unknown"])

    def test_closed_badge(self):
        self.assertEqual(states("(2026년 11월) 반도체 수율의 이해 접수마감"), ["closed"])
        self.assertEqual(states("모집마감 2026.12.24"), ["open"])
        self.assertEqual(states("접수 마감 시 개별 안내합니다"), [])

    def test_closed_badge_contradicting_dates_needs_review(self):
        self.assertEqual(states("모집 2026.12.01 ~ 2026.12.30", "클라우드 모집마감 모집 기간 안내: 2026.12.01 ~ 2026.12.30"), ["needs_review"])

    def test_headcount_and_invalid_dates(self):
        self.assertEqual(states("모집 2026년 10월 30명", "모집 2026.13.45까지"), [])


if __name__ == "__main__":
    unittest.main()
