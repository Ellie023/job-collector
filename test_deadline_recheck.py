import unittest
import datetime as dt
from unittest.mock import patch
from deadline_recheck import *

NOW = dt.datetime(2026,12,23,12,tzinfo=KST)

class AuditTests(unittest.TestCase):
    def test_dates(self):
        self.assertTrue(date_in_window(parse_deadline("2026-12-25")[0],NOW.date()))
        self.assertFalse(date_in_window("2026-12-26",NOW.date()))
        self.assertIsNone(parse_deadline("2026-12-23T10:00:00"))
        self.assertEqual(parse_deadline("2026-12-22T15:00:00Z")[1].date(),NOW.date())
    def test_status_evidence(self):
        self.assertEqual(evidence({"validThrough":"2026-12-23"},NOW,True)[1],None)
        self.assertEqual(evidence({"validThrough":"2026-12-23T11:00:00+09:00"},NOW,True)[1],"마감됨")
        self.assertIsNone(evidence({"jobStatus":"closed"},NOW,False)[1])
        self.assertIsNone(evidence({"validThrough":"2026-12-23T11:00:00+09:00","jobStatus":"open"},NOW,True)[1])
        self.assertEqual(evidence({"jobStatus":"open"},NOW,True)[1],"접수 중")
    def test_identity(self):
        p=HTML(); p.jsonld=[{"@type":"JobPosting","title":"Backend Intern","url":"https://example.org/jobs/1"}]
        self.assertIsNotNone(exact_job(p,"https://example.org/jobs/1","Backend Intern"))
        self.assertIsNone(exact_job(p,"https://example.org/jobs/2","Backend Intern"))
        self.assertIsNone(exact_job(p,"https://example.org/jobs/1","Other title"))
        p.jsonld*=2
        self.assertIsNone(exact_job(p,"https://example.org/jobs/1","Backend Intern"))
    def test_sparse_patch(self):
        row=pad(["id","corp","1","Backend Intern","https://example.org/jobs/1","2026-12-01"])
        row[8]=parse_deadline("2026-12-23")[0]; row[15]="지원완료"; row[18]="history"
        changes=proposed(row,{"validThrough":"2026-12-24T17:00:00+09:00","jobStatus":"open"},NOW)
        self.assertEqual(set(changes),{"H","I","J","R","S"})
        self.assertIn("history",changes["S"])
        self.assertEqual(row[15],"지원완료")
        self.assertNotIn("J",proposed(row,{"validThrough":"2026-12-23"},NOW))
    def test_morning(self):
        history=[["2026-12-23 06:00:00","핵심 기업 채용 수집","A","검색 성공"],
                 ["2026-12-23 06:01:00","핵심 기업 채용 수집","A","부분 확인"],
                 ["2026-12-22 06:00:00","핵심 기업 채용 수집","B","검색 성공"],
                 ["2026-12-23 06:00:00","핵심 기업 채용 수집","C","검색 성공"]]
        self.assertEqual(morning_done(history,NOW.date()),{"C"})
    def test_platform_isolation(self):
        def broken(url,hosts): raise TimeoutError()
        src=dict(company="test",url="https://example.org/list",detail="/job/")
        found,report=source_search(src,NOW,True,fetch=broken)
        self.assertEqual(found,[])
        self.assertEqual(report["status"],"접근 실패")
        self.assertIn("API 미설정",report["reason"])
    def test_auxiliary_revisit_only_trusted_exact_details(self):
        row=pad(["id","카이트로닉스","50428756","소프트웨어 신입 개발자"])
        row[18]="https://www.jobkorea.co.kr/Recruit/GI_Read/50428756 ; https://evil.example/job/1"
        self.assertEqual(len(auxiliary_urls(row)),1)
        def fetch(url,hosts):
            page=HTML();page.feed("<h1>소프트웨어 신입 개발자 모집</h1><p>카이트로닉스</p><dt>마감일</dt><dd>2026.12.25(금)</dd>")
            return url,page
        attempts,confirmed=revisit_auxiliary(row,fetch)
        self.assertEqual(attempts,1)
        self.assertEqual(confirmed[0][1][0],parse_deadline("2026-12-25")[0])
        self.assertIsNone(evidence({"jobStatus":"closed"},NOW,False)[1])
    def test_preserve_precise_time_and_conflicting_evidence(self):
        row=pad(["id","corp","1","Backend Intern"])
        row[8]=parse_deadline("2026-12-23T16:00:00+09:00")[0]
        self.assertNotIn("I",proposed(row,{"validThrough":"2026-12-23"},NOW))
        changes=proposed(row,{"validThrough":"2026-12-23T10:00:00+09:00","jobStatus":"open"},NOW)
        self.assertNotIn("I",changes); self.assertNotIn("J",changes)
    def test_rendered_heading_and_platform_identity(self):
        p=AuditHTML()
        p.feed("<h1>채용</h1><h2>소프트웨어 신입 개발자 모집</h2><p>카이트로닉스</p><dt>마감일</dt><dd>2026.12.25(금)</dd>")
        row=pad(["id","카이트로닉스","123","소프트웨어 신입 개발자"])
        self.assertEqual(auxiliary_deadline(p,"https://www.jobkorea.co.kr/Recruit/GI_Read/123",row)[0],46381)
        self.assertEqual(platform_identity("사람인","https://m.saramin.co.kr/job-search/view?rec_idx=123&ref=x"),
                         platform_identity("사람인","https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=123"))
        self.assertNotEqual(platform_identity("잡코리아","https://www.jobkorea.co.kr/Recruit/GI_Read/123"),
                            platform_identity("잡코리아","https://www.jobkorea.co.kr/Recruit/GI_Read/124"))
    def test_board_label_adapter(self):
        p=AuditHTML()
        p.feed("<title>카이트로닉스 채용 - 소프트웨어 신입 개발자 모집 | 잡코리아</title><h2>소프트웨어 신입 개발자 모집</h2><p>카이트로닉스</p><dt>마감일</dt><dd>2026.12.25(금)</dd><dt>경력</dt><dd>신입</dd><dt>고용형태</dt><dd>정규직</dd><dt>근무지주소</dt><dd>서울 금천구</dd>")
        job=board_detail(p,"잡코리아","https://www.jobkorea.co.kr/Recruit/GI_Read/123")
        self.assertEqual(job["hiringOrganization"]["name"],"카이트로닉스")
        self.assertTrue(job["labelOnly"])
        self.assertEqual(job["validThrough"],"2026-12-25")
    def test_official_label_only_date_and_status(self):
        p=AuditHTML();p.feed("<h2>Backend Intern</h2><p>Example Corp</p><dt>마감일</dt><dd>2026.12.25</dd><dt>접수 상태</dt><dd>접수 중</dd>")
        row=pad(["id","Example Corp","1","Backend Intern"])
        job=official_detail(p,"https://example.org/job/1",row,{"company":"Example Corp"})
        self.assertEqual(evidence(job,NOW,True)[1],"접수 중")
        self.assertIsNone(evidence(job,NOW,False)[1])
        self.assertIsNone(official_detail(p,"https://example.org/job/1",row,{"company":"Different Corp"}))
    def test_no_browser_after_http_denial(self):
        class Browser:
            enabled=True
            def render(self,*a): self.fail=True;raise AssertionError("must not render denied page")
        b=Browser()
        def denied(url,hosts): raise urllib.error.HTTPError(url,403,"denied",{},None)
        src={"company":"test","url":"https://example.org/list","detail":"/job/"}
        source_search(src,NOW,True,fetch=denied,browser=b)
        self.assertFalse(hasattr(b,"fail"))
    def test_unsafe_redirect(self):
        self.assertFalse(authorized("https://example.org.evil.net/job",{"example.org"}))
        self.assertFalse(authorized("http://example.org/job",{"example.org"}))
    def test_write_readback_and_formula(self):
        class Operation:
            def __init__(self,fn): self.fn=fn
            def execute(self,**kw): return self.fn()
        class Fake:
            id="fake"
            def __init__(self):
                self.row=pad(["id","corp","1","Backend Intern","url","first"])
                self.row[15]="지원완료"; self.row[13]="=1+1"; self.api=self; self.writes=0
            def read(self,*a): return [self.row.copy()]
            def values(self): return self
            def get(self,**kw): return Operation(lambda:{"values":[self.row.copy()]})
            def batchUpdate(self,**kw):
                def apply():
                    for item in kw["body"]["data"]:
                        col=item["range"].split("!")[-1][0]
                        self.row[ord(col)-65]=item["values"][0][0]
                        self.writes+=1
                    return {}
                return Operation(apply)
        f=Fake()
        self.assertTrue(verified_patch(f,2,f.row.copy(),{"I":46380,"J":"접수중"}))
        self.assertEqual(f.row[5],"first"); self.assertEqual(f.row[15],"지원완료")
        self.assertEqual(f.row[13],"=1+1"); self.assertEqual(f.writes,2)
        with self.assertRaises(ValueError): verified_patch(f,2,f.row.copy(),{"P":"미지원"})
        f.row[8]="=TODAY()"
        with self.assertRaises(RuntimeError): verified_patch(f,2,f.row.copy(),{"I":46381})
        self.assertEqual(f.writes,2)

if __name__=="__main__":
    unittest.main()
