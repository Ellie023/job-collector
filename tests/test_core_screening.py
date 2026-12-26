"""Titles that do not mention new graduates, misspelt employer tags, and the fit grade."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import collector as c
import deadline_sources as ds

ARGS = SimpleNamespace(browser=False, max_pages=1)
DUTY = "담당업무\n서버 개발과 운영을 맡아요\n" * 12


def job(title, need, company="토스", **kw):
    body = f"{DUTY}\n자격요건\n{need}" if need is not None else ""
    return ds.posting(1, title, "https://toss.im/career/job-detail?gh_jid=1", company, None,
                      **{"kind": "정규직", "place": "서울", "body": body, **kw})


def shell(url):
    page = c.HTML(); page.feed("<div id=root></div>"); return page


class CoreScreening(unittest.TestCase):
    def run_job(self, listed, sheet=None, company="토스"):
        source = {"company": company, "url": "https://example.com/jobs", "detail": r"/jobs/\d+"}
        with patch.object(c, "load_listing", return_value=([listed], True, "")), \
             patch.object(c, "fetch", side_effect=shell) as fetch, patch.object(c.time, "sleep"):
            return c.collect(source, ARGS, sheet), fetch

    def test_posting_that_accepts_new_graduates_is_saved(self):
        for need in ("신입 지원 가능", "신입~8년 미만", "경력 무관"):
            sheet = Mock(); sheet.save.return_value = True
            r, _ = self.run_job(job("Backend Engineer", need), sheet)
            self.assertEqual((r["found"], r["saved"], r["held"]), (1, 1, 0), need)

    def test_unstated_entry_level_is_noted_and_counted_never_saved(self):
        for title in ("ML Backend Engineer", "DevOps Engineer"):
            sheet = Mock()
            r, _ = self.run_job(job(title, "서버를 개발하고 운영해 본 경험이 필요해요"), sheet)
            self.assertEqual((r["status"], r["found"], r["held"]), ("검색 성공", 0, 1), title)
            self.assertIn("신입 여부 판단 보류 1건", r["reason"])
            sheet.save.assert_not_called(); sheet.hold.assert_called_once()

    def test_less_related_work_is_counted_without_a_review_row(self):
        sheet = Mock()
        r, _ = self.run_job(job("Data Analyst", "SQL 활용 능력"), sheet)
        self.assertEqual((r["found"], r["held"]), (0, 1))
        sheet.save.assert_not_called(); sheet.hold.assert_not_called()

    def test_stated_limits_exclude(self):
        for need in ("경력 3년 이상", "3년 이상의 서버 개발 경험", "3+ years of backend experience required", "석사 이상", "신입 지원 불가"):
            sheet = Mock()
            r, _ = self.run_job(job("Backend Engineer", need), sheet)
            self.assertEqual((r["found"], r["held"]), (0, 0), need)
            sheet.save.assert_not_called(); sheet.hold.assert_not_called()

    def test_training_new_hires_is_not_an_invitation(self):
        r, _ = self.run_job(job("Backend Engineer", "코드 리뷰, 신입 개발자 멘토링 및 신입 교육 경험"), Mock())
        self.assertEqual((r["found"], r["held"]), (0, 1))

    def test_listing_text_that_rules_out_saving_needs_no_page(self):
        for need, opened in (("경력 3년 이상", 0), ("서버 개발 경험", 0), ("신입 지원 가능", 1)):
            _, fetch = self.run_job(job("Backend Engineer", need))
            self.assertEqual(fetch.call_count, opened, need)

    def test_unread_posting_is_held_not_dropped(self):
        r, _ = self.run_job(job("Backend Engineer", None), Mock())
        self.assertEqual((r["found"], r["held"]), (0, 1))

    def test_titles_that_need_no_second_look_are_not_opened(self):
        for title in ("Senior Backend Engineer", "백엔드 개발자 (경력)", "Frontend Engineer", "클라우드 영업", "HR Manager", "데이터센터 설비 관리"):
            r, fetch = self.run_job(job(title, "신입 지원 가능"))
            fetch.assert_not_called(); self.assertEqual((r["found"], r["held"]), (0, 0), title)
        for title in ("IDC 운영자 (판교)", "Data Engineer (경력 5년 이하)"):
            self.assertTrue(c.worth_reading(title, "NHN Cloud"), title)

    def test_misspelt_employer_tag_is_still_the_employer(self):
        name = "메가존클라우드"
        r, _ = self.run_job(job("[메기존클라우드] 계약 관리 채용", "신입", name, career="신입"), Mock(), name)
        self.assertEqual((r["found"], r["nontech"]), (0, 1))
        self.assertTrue(c.technical("[클라우드] 운영 담당", name))
        self.assertTrue(c.technical("[메기존클라우드] 데이터 엔지니어", name))

    def test_fit_uses_the_shared_rule(self):
        for title, want in (("[NAVER CLOUD] AX·Cloud 프로젝트 운영 혁신 (체험형 인턴)", "상"), ("백엔드 개발자 신입", "상"),
                            ("데이터 분석 인턴", "중"), ("IT Assistant", "중"), ("Sales Engineer (Junior)", "중"), ("총무 어시스턴트", "하")):
            self.assertEqual(c.fitness(title, "네이버클라우드"), want, title)


if __name__ == "__main__":
    unittest.main()
