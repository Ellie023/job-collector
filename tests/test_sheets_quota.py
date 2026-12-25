import json, types, unittest
from unittest.mock import patch
import collector
import platform_collector as pc
import sheets_quota as q
from collector import COVER, DB, HEAD, HISTORY, Sheet

class Clock:
    def __init__(self): self.t=1000.0
    def monotonic(self): return self.t
    def sleep(self,s): self.t+=s

class Refused(Exception):
    def __init__(self,status): self.resp=types.SimpleNamespace(status=status)

class QuotaTests(unittest.TestCase):
    def setUp(self):
        self.clock=Clock(); p=patch.object(q,"time",self.clock); p.start(); self.addCleanup(p.stop)
        self.quota=q.Quota()
    def test_never_more_than_limit_in_any_minute(self):
        times=[]
        for _ in range(230): q.run(lambda:times.append(self.clock.t),"read",self.quota); self.clock.t+=.2
        for t in times: self.assertLessEqual(sum(t<=x<t+60 for x in times),q.LIMIT)
        self.assertGreater(self.quota.waited,0)
    def test_reads_and_writes_are_separate(self):
        for _ in range(q.LIMIT): self.quota.take("read"); self.quota.take("write")
        self.assertEqual(self.quota.waited,0)
    def test_429_waits_a_minute_then_repeats_once(self):
        calls=[]
        def call():
            calls.append(self.clock.t)
            if len(calls)==1: raise Refused(429)
            return "ok"
        self.assertEqual(q.run(call,"write",self.quota),"ok")
        self.assertEqual(len(calls),2); self.assertGreaterEqual(calls[1]-calls[0],60)
    def test_uncertain_failures_are_never_repeated(self):
        for error in (Refused(500),Refused(503),TimeoutError()):
            calls=[]
            def call(): calls.append(1); raise error
            with self.assertRaises(type(error)): q.run(call,"write",self.quota)
            self.assertEqual(len(calls),1)
    def test_lasting_429_is_still_reported(self):
        def call(): raise Refused(429)
        with self.assertRaises(Refused): q.run(call,"write",self.quota)

class ClientTests(unittest.TestCase):
    def test_real_client_append_retries_only_429(self):
        from googleapiclient.discovery import build
        from googleapiclient.errors import HttpError
        from googleapiclient.http import HttpMockSequence
        def append(*answers):
            http=HttpMockSequence([({"status":s},json.dumps(b)) for s,b in answers])
            api=build("sheets","v4",http=http,cache_discovery=False,requestBuilder=q.request_builder()).spreadsheets()
            return api.values().append(spreadsheetId="x",range="A:S",valueInputOption="RAW",body={"values":[["a"]]}).execute(num_retries=0),http
        clock=Clock()
        with patch.object(q,"time",clock),patch.object(q,"QUOTA",q.Quota()):
            out,http=append(("429",{}),("200",{"updates":{}}))
            self.assertEqual(out,{"updates":{}}); self.assertEqual(len(http.request_sequence),2)
            with self.assertRaises(HttpError): append(("500",{}),("200",{"updates":{}}))

class RecordTests(unittest.TestCase):
    def test_core_coverage_is_one_write(self):
        cov=[["출처"],["토스","","","부분 확인",3,0,0,""]]; writes=[]; history=[]
        class Values:
            def batchUpdate(self,**kw):
                writes.append(kw["body"]["data"])
                for d in kw["body"]["data"]:
                    cell=d["range"].split("!")[1]; cov[int(cell[1:])-1][ord(cell[0])-65]=d["values"][0][0]
                return types.SimpleNamespace(execute=lambda **k:{})
        s=Sheet.__new__(Sheet); s.id="x"; s.api=types.SimpleNamespace(values=Values)
        s.read=lambda tab,r:cov if r=="A1:H27" else [cov[1]]
        s.append_verified=lambda tab,r,row:history.append((tab,row))
        s.record("토스","검색 성공",3,18,"이유",0)
        self.assertEqual(len(writes),1); self.assertEqual(cov[1][3:],["검색 성공",0,3,18,"이유"])
        self.assertEqual(history[0][0],HISTORY)

class KeptRowsTests(unittest.TestCase):
    """Duplicate checks read the whole sheet once per few minutes, not once per posting."""
    def setUp(self):
        self.clock=Clock(); p=patch.object(collector,"time",self.clock); p.start(); self.addCleanup(p.stop)
        self.tabs={DB:[HEAD],HISTORY:[["실행 KST"]]}; self.reads=[]; self.broken=False
        s=self.sheet=pc.PlatformSheet.__new__(pc.PlatformSheet)
        def read(tab,rng): self.reads.append(tab); return [list(r) for r in self.tabs[tab]]
        def append(tab,rng,row):
            if self.broken: raise TimeoutError()
            self.tabs[tab].append(list(row)); return "x"
        s.read=read; s._append_verified=append
    def row(self,n): return [f"wanted-{n}",f"회사{n}",str(n),f"백엔드 개발자{n}","미확인","","","","수시"]+[""]*9+[f"Python 원티드; https://www.wanted.co.kr/wd/{n}"]
    def test_one_read_for_many_saves(self):
        self.assertEqual([self.sheet.save(self.row(n)) for n in range(1,41)],["saved"]*40)
        self.assertEqual(self.reads,[DB]); self.assertEqual(len(self.tabs[DB]),41)
    def test_own_save_is_known_without_reading_again(self):
        self.sheet.save(self.row(1)); self.assertEqual(self.sheet.save(self.row(1)),"duplicate"); self.assertEqual(self.reads,[DB])
    def test_outside_edit_is_seen_after_three_minutes(self):
        self.sheet.save(self.row(1)); self.tabs[DB].append(self.row(2)); self.clock.t+=181
        self.assertEqual(self.sheet.save(self.row(2)),"duplicate")
    def test_uncertain_append_forces_a_new_read(self):
        self.sheet.save(self.row(1)); self.broken=True
        with self.assertRaises(TimeoutError): self.sheet.save(self.row(2))
        self.broken=False; self.tabs[DB].append(self.row(2)) # It had been written after all.
        self.assertEqual(self.sheet.save(self.row(2)),"duplicate")
    def test_review_notes_stay_once_per_url(self):
        self.assertTrue(self.sheet.note_review(self.row(1))); self.assertFalse(self.sheet.note_review(self.row(1)))
        self.assertEqual(self.reads,[HISTORY])

if __name__=="__main__": unittest.main()
