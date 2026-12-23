import unittest, urllib.error
from training.collector import extract, visit, collect, retry_fetch, expand, exit_code, summary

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
    def test_transient_retry(self):
        calls=[]
        def getter(u):
            calls.append(u)
            if len(calls)==1: raise urllib.error.HTTPError(u,503,"unavailable",None,None)
            return "ok"
        self.assertEqual(retry_fetch("https://example.com",getter,sleep=lambda _:None),"ok")
        self.assertEqual(len(calls),2)
    def test_forbidden_not_retried(self):
        calls=[]
        def getter(u):
            calls.append(u)
            raise urllib.error.HTTPError(u,403,"forbidden",None,None)
        with self.assertRaises(urllib.error.HTTPError):
            retry_fetch("https://example.com",getter,sleep=lambda _:None)
        self.assertEqual(len(calls),1)
    def test_forbidden_no_browser_bypass(self):
        def bad(u): raise urllib.error.HTTPError(u,403,"forbidden",None,None)
        def browser(u): self.fail("browser must not run after forbidden")
        r=visit("https://example.com",bad,browser)
        self.assertEqual(r["http_status"],403)
    def test_browser_error_does_not_hide_http_status(self):
        def bad(u): raise urllib.error.HTTPError(u,503,"unavailable",None,None)
        def browser(u): raise TimeoutError()
        r=visit("https://example.com",bad,browser)
        self.assertEqual(r["http_status"],503)
        self.assertEqual(len(r["attempt_errors"]),2)
    def test_fallback_not_primary(self):
        def getter(u):
            if u.endswith("/portal"): raise urllib.error.HTTPError(u,503,"unavailable",None,None)
            return "<p>일경험 모집 2027.1.15 개발 프로젝트</p>"
        primary="https://example.com/portal"; alternate="https://example.com/operator"
        r=collect({"id":"t","kind":"experience","urls":[primary,alternate],
            "url_roles":{alternate:"operator_fallback"}},getter)
        self.assertEqual(r["primary_status"],"unverified")
        self.assertEqual(r["primary_gaps"],[primary])
        self.assertGreater(r["fallback_evidence"],0)
    def test_identity_not_primary(self):
        url="https://example.com/identity"
        r=collect({"id":"t","kind":"semiconductor","urls":[url],
            "url_roles":{url:"identity_only"}},lambda u:"<p>반도체 교육 모집 2027.1.15</p>")
        self.assertEqual(r["primary_status"],"unverified")
        self.assertEqual(r["fallback_evidence"],0)
    def test_ksti_detail_links(self):
        _,links=extract('<a href="/info">교육과정</a><a href="/bbs/board.php?bo_table=reqclass&amp;mode=view&amp;rm_ix=397">자세히보기</a>',"https://ksti.co.kr/bbs/board.php?bo_table=reqclass")
        self.assertIn("rm_ix=397",links[0])
    def test_source_groups(self):
        import json
        from training.collector import SOURCES
        src=json.loads(SOURCES.read_text())
        self.assertEqual(len({s["id"] for s in src}),len(src))
        self.assertEqual({s["kind"] for s in src},{"bootcamp","semiconductor","experience","career"})
    def test_www_redirect_is_same_site(self):
        _,links=extract('<a href="https://www.example.com/course/1">교육과정 모집</a>',"https://example.com/")
        self.assertEqual(links,["https://www.example.com/course/1"])
    def test_password_page_reported_not_rendered(self):
        r=visit("https://example.com/ai",lambda u:"<div>비공개 페이지 입니다. 비밀번호를 입력해 주세요.</div>",
                lambda u:self.fail("browser must not run on a protected page"))
        self.assertEqual(r["status"],"restricted")
    def test_login_form_alone_is_not_restricted(self):
        r=visit("https://example.com/",lambda u:"<div>비밀번호를 입력해 주세요</div>",
                lambda u:"<p>클라우드 교육 모집 2026.12.03 ~ 2026.12.30</p>")
        self.assertEqual((r["status"],r["method"]),("evidence","browser"))
    def test_undated_menu_text_triggers_browser(self):
        r=visit("https://example.com/",lambda u:"<div>모집중인 과정 SW AI 빅데이터</div>",
                lambda u:"<p>클라우드 교육 모집 2026.12.03 ~ 2026.12.30</p>")
        self.assertEqual(r["method"],"browser")
    def test_links_found_only_by_browser_are_kept(self):
        r=visit("https://example.com/",lambda u:"<div>app</div>",lambda u:'<a href="/view?wr_id=7">상세</a>')
        self.assertEqual(r["links"],["https://example.com/view?wr_id=7"])
    def test_retry_after_and_limit(self):
        waits=[]
        def getter(u): raise urllib.error.HTTPError(u,503,"unavailable",{"Retry-After":"60"},None)
        with self.assertRaises(urllib.error.HTTPError): retry_fetch("https://example.com",getter,sleep=waits.append)
        self.assertEqual(waits,[15,15])
    def test_expand_dates(self):
        import datetime as dt
        self.assertEqual(expand("a={today}&b={today+10}",dt.date(2026,12,23)),"a=2026-12-23&b=2027-01-02")
    def test_exit_code_and_summary(self):
        def getter(u):
            if u.endswith("/bad"): raise urllib.error.HTTPError(u,503,"unavailable",None,None)
            return "<p>반도체 교육 모집 2020.01.01 ~ 2099.12.31</p>"
        src=lambda *u: {"id":"t","kind":"experience","urls":["https://example.com/"+x for x in u]}
        mixed=[collect(src("bad","good"),getter)]; dead=[collect(src("bad"),getter)]
        self.assertEqual((exit_code(mixed),exit_code(mixed,True),exit_code(dead)),(0,2,1))
        text=summary(mixed)
        self.assertIn("access_error 503",text); self.assertIn("`open`",text)
if __name__=="__main__": unittest.main()
