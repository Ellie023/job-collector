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
        self.assertEqual(evidence({"jobStatus":"open"},NOW,True)[1],"접수중")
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
