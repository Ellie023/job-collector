import json, types, unittest
from unittest.mock import patch
import sheets_quota as q
from collector import COVER, HISTORY, Sheet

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

if __name__=="__main__": unittest.main()
