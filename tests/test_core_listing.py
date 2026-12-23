import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import collector as c
import deadline_sources as ds

ARGS = SimpleNamespace(browser=False, max_pages=1)
BODY = "담당업무 서버 개발과 운영 " * 30

def html(text):
    page = c.HTML(); page.feed(text); return page

def source(name):
    return {"company": name, "url": "https://example.com/jobs", "detail": r"/jobs/\d+"}

def job(n=1, title="백엔드 개발자", company="토스", **kw):
    return ds.posting(n, title, f"https://toss.im/career/job-detail?gh_jid={n}", company, None, **{"career": "신입", "kind": "정규직", "place": "서울", **kw})

class CoreListing(unittest.TestCase):
    def run_source(self, jobs, complete=True, error="", detail=None, sheet=None, company="토스", args=ARGS, render=c.render):
        page = lambda url: html(detail if detail is not None else f"<h1>백엔드 개발자</h1><p>{BODY}</p>")
        with patch.object(c, "load_listing", return_value=(jobs, complete, error)), patch.object(c, "fetch", side_effect=page), \
             patch.object(c.time, "sleep"), patch.object(c, "render", render):
            return c.collect(source(company), args, sheet)

    def test_career_field_supplies_the_junior_evidence(self):
        r = self.run_source([job()])
        self.assertEqual((r["status"], r["detail_links"], r["found"]), ("검색 성공", 1, 1))
        row = r["candidates"][0]
        self.assertEqual((row[2], row[3], row[10], row[12]), ("1", "백엔드 개발자", "정규직", "서울"))
        self.assertIn("서버 개발과 운영", row[13])

    def test_experienced_closed_and_foreign_jobs_are_not_candidates(self):
        r = self.run_source([job(1, career="경력", entry=False), job(2, status="closed"), job(3, korea=False)])
        self.assertEqual((r["detail_links"], r["found"]), (3, 0))

    def test_unknown_career_goes_to_review(self):
        r = self.run_source([job(career="")])
        self.assertEqual((r["found"], len(r["review"])), (0, 1))

    def test_company_name_does_not_make_a_job_technical(self):
        self.assertEqual(self.run_source([job(title="마케팅 담당", company="네이버클라우드")], company="네이버클라우드")["found"], 0)

    def test_affiliate_check_accepts_a_page_without_the_company_name(self):
        for name in ("네이버", "네이버클라우드"):
            self.assertEqual(self.run_source([job(company=name)], company=name)["found"], 1)

    def test_unread_detail_is_held_not_saved(self):
        sheet = Mock()
        r = self.run_source([job()], detail="<title>백엔드 개발자</title><div id=root></div>", sheet=sheet)
        sheet.save.assert_not_called(); sheet.hold.assert_called_once()
        self.assertEqual((r["status"], r["found"]), ("부분 확인", 0))

    def test_shell_page_is_rendered_in_browser_mode(self):
        r = self.run_source([job()], detail="<div id=root></div>", args=SimpleNamespace(browser=True, max_pages=1),
                            render=lambda url: html(f"<h1>백엔드 개발자</h1><p>{BODY}</p>"))
        self.assertEqual((r["status"], r["found"]), ("검색 성공", 1))

    def test_graduation_limit_still_applies(self):
        r = self.run_source([job()], detail=f"<h1>백엔드 개발자</h1><p>{BODY}</p><p>지원자격: 2026년 8월 졸업예정자</p>")
        self.assertEqual(r["found"], 0)

    def test_nontechnical_assistant_is_counted_not_stored(self):
        for title in ("토스쇼핑 셀러 정책 검토 지원 어시스턴트", "세일즈 어시스턴트", "클라우드 마케팅 어시스턴트", "Executive Assistant"):
            for detail in (f"<h1>{title}</h1><p>{BODY}</p>", "<div id=root></div>"):
                sheet = Mock()
                r = self.run_source([job(title=title, career="", kind="계약직")], detail=detail, sheet=sheet)
                self.assertEqual((r["status"], r["found"], r["nontech"]), ("검색 성공", 0, 1), title)
                self.assertIn("비기술 제외 1건", r["reason"])
                sheet.save.assert_not_called(); sheet.hold.assert_not_called()

    def test_it_assistant_is_kept(self):
        for title in ("IDC Assistant (단기계약직)", "IT Assistant (단기계약직)", "App Testing Assistant (Japan)"):
            r = self.run_source([job(title=title, career="", kind="계약직")], detail=f"<h1>{title}</h1><p>{BODY}</p>")
            self.assertEqual((r["found"], r["nontech"], r["candidates"][0][14]), (1, 0, "중"), title)

    def test_technical_ignores_the_company_name(self):
        for title in ("[메가존클라우드] Multi Billing (계약직)", "[NAVER CLOUD] 총무 어시스턴트", "Recruiting Assistant", "Visual Design Assistant (Product)", "Edit it Assistant"):
            self.assertFalse(c.technical(title), title)
        for title in ("[NAVER CLOUD] 실시간 음성 대화 모델 기술 연구 (체험형 인턴)", "[NAVER CLOUD] AX·Cloud 프로젝트 운영 혁신 (체험형 인턴)",
                      "[NAVER CLOUD] AI Factory(MLOps) 플랫폼 서비스 기획 (체험형 인턴)", "LLM Research Engineer (신입/경력)", "IT운영 어시스턴트", "NHN Cloud 신입 공채"):
            self.assertTrue(c.technical(title), title)

    def test_business_titles(self):
        for title in ("[NAVER CLOUD] 금융 클라우드 사업기획 및 B2B 마케팅 지원 (체험형 인턴)", "클라우드 영업 신입", "AI 사업 개발 인턴",
                      "Cloud Sales Intern", "데이터 마케팅 운영 인턴", "Cloud Business Development Intern"):
            self.assertTrue(c.business_only(title), title)
        for title in ("[NAVER CLOUD] AX·Cloud 프로젝트 운영 혁신 (체험형 인턴)", "[NAVER CLOUD] AI Factory(MLOps) 플랫폼 서비스 기획 (체험형 인턴)",
                      "마케팅 플랫폼 백엔드 개발자 신입", "Sales Engineer (Junior)", "세일즈 엔지니어 신입", "마케팅 데이터 분석 인턴",
                      "영업 시스템 개발 신입", "Marketing Data Engineer Intern", "[쿠팡로지스틱스서비스] 물류 데이터 분석 담당자 (신입 가능)"):
            self.assertFalse(c.business_only(title), title)

    def test_business_job_is_counted_not_stored(self):
        title = "금융 클라우드 사업기획 및 B2B 마케팅 지원"; sheet = Mock()
        r = self.run_source([job(title=title, kind="인턴")], detail=f"<h1>{title}</h1><p>{BODY}</p>", sheet=sheet)
        self.assertEqual((r["found"], r["nontech"]), (0, 1))
        sheet.save.assert_not_called(); sheet.hold.assert_not_called()

    def test_technical_assistant_is_kept(self):
        r = self.run_source([job(title="백엔드 개발자 어시스턴트", career="", kind="계약직")], detail=f"<h1>백엔드 개발자 어시스턴트</h1><p>{BODY}</p>")
        self.assertEqual((r["found"], r["nontech"]), (1, 0))

    def test_nontechnical_rule_covers_html_sources(self):
        listing = html('<a href="/jobs/1">운영지원 어시스턴트</a>')
        with patch.object(c, "fetch", side_effect=[listing, html("<h1>운영지원 어시스턴트</h1>")]), patch.object(c.time, "sleep"):
            r = c.collect(source("가비아"), ARGS, None)
        self.assertEqual((r["found"], r["nontech"]), (0, 1))

    def test_page_footer_is_not_the_posting(self):
        footer = "지원하기 자주 묻는 질문 고객센터 사업자 등록번호 통신판매업 신고번호 이용약관 개인정보 처리방침 " * 12
        sheet = Mock()
        r = self.run_source([job()], detail=f"<h1>백엔드 개발자</h1><p>{footer}</p>", sheet=sheet)
        self.assertEqual((r["status"], r["found"]), ("부분 확인", 0))
        sheet.save.assert_not_called(); sheet.hold.assert_called_once()

    def test_text_is_the_posting_and_not_the_related_list(self):
        page = html(f"<p>백엔드 개발자</p><p>담당업무 {BODY}</p><p>지원자격 졸업예정자</p><p>다른 공고 보기</p><p>백엔드 개발자</p><p>{BODY}</p>")
        text = c.job_text(page, "백엔드 개발자")
        self.assertIn("지원자격", text); self.assertNotIn("다른 공고", text); self.assertEqual(text.count("백엔드 개발자"), 1)

    def test_listing_text_is_preferred(self):
        r = self.run_source([job(body="담당업무\n결제 서버를 개발합니다. " * 10)], detail="<h1>백엔드 개발자</h1><p>회사 정보</p>")
        self.assertEqual((r["status"], r["found"]), ("검색 성공", 1))
        self.assertIn("결제 서버", r["candidates"][0][13])

    def test_graduate_degree(self):
        for need, held in (("석사 이상 또는 이에 준하는 프로젝트 경험을 보유하신 분", 1), ("석사 이상", 0)):
            sheet = Mock()
            r = self.run_source([job(body=f"담당업무\n{BODY}\n지원자격\n{need}")], sheet=sheet)
            self.assertEqual((r["found"], sheet.hold.call_count), (0, held), need); sheet.save.assert_not_called()
        for fine in ("학사 또는 석사 이상", "석사 이상 우대"):
            self.assertEqual(self.run_source([job(body=f"담당업무\n{BODY}\n지원자격\n{fine}")])["found"], 1, fine)

    def test_adapters_carry_the_posting_text(self):
        row = {"id": 1, "title": "IDC Assistant", "absolute_url": "https://toss.im/career/job-detail?gh_jid=1", "location": {"name": "Seoul"},
               "metadata": [{"name": "(채용홈페이지) Job Description을 작성해 주세요.", "value": "# 합류하면 함께할 업무예요\n- 데이터센터 운영"}]}
        jobs, _ = ds.greenhouse("https://x", "success")(lambda url: {"success": [row]}, "토스")
        self.assertIn("데이터센터 운영", jobs[0]["_text"])
        offer = {"realId": "P-1", "jobOfferTitle": "LLM (신입/경력)", "workContentDesc": "모델 학습<br/>평가", "qualification": "석사 이상 &lt;필수&gt;"}
        jobs, _ = ds.kakao(lambda url: {"jobList": [offer], "totalJobCount": 1}, "카카오")
        self.assertEqual(jobs[0]["_text"], "담당업무\n모델 학습\n평가\n지원자격\n석사 이상 <필수>")

    def test_statuses(self):
        self.assertEqual(self.run_source([], True)["status"], "검색 성공")
        self.assertEqual(self.run_source([job()], False)["status"], "부분 확인")
        self.assertEqual(self.run_source([], False)["status"], "접근 실패")

    def test_api_failure_falls_back_to_html(self):
        r = self.run_source([], False, "목록 API HTTP 500", detail='<a href="/jobs/1">백엔드 개발자 신입</a>')
        self.assertEqual((r["status"], r["detail_links"]), ("부분 확인", 1))
        self.assertIn("HTTP 500", r["reason"])

    def test_no_html_links_is_access_failure(self):
        sheet = Mock(); r = self.run_source([], detail="<p>loading</p>", company="가비아", sheet=sheet)
        self.assertEqual(r["status"], "접근 실패")
        self.assertEqual(sheet.record.call_args[0][1:3], ("접근 실패", "미확인"))

    def test_loader_errors_never_carry_the_url(self):
        with patch.object(c, "fetch_json", side_effect=OSError("https://secret.example")):
            self.assertEqual(c.load_listing("토스"), ([], False, "목록 API OSError"))

    def test_sources_have_adapters(self):
        self.assertLessEqual(c.API_SOURCES, set(ds.LISTINGS))

    def test_korean_path_is_encoded(self):
        self.assertEqual(c.ascii_url("https://a.kr/쿠팡/?x=1%20"), "https://a.kr/%EC%BF%A0%ED%8C%A1/?x=1%20")

if __name__ == "__main__": unittest.main()
