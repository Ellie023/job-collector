import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import deep_collector as d
SOURCES=json.loads((d.ROOT/"deep_sources.json").read_text())
def src(name):
    return next(s for s in SOURCES if s["company"]==name)
class DeepTests(unittest.TestCase):
    def test_scope(self):
        self.assertEqual(len({s["group"] for s in SOURCES}),43)
        self.assertEqual([len({s["group"] for s in d.select_sources(SOURCES,x)}) for x in d.DAYS],[25,3,6,4,5])
        self.assertFalse(any(d.excluded_core(s["company"]) for s in SOURCES))
        for x in ("NAVER Cloud","주식회사 비바리퍼블리카","토스페이먼츠"): self.assertTrue(d.excluded_core(x))
        self.assertEqual(d.select_sources(SOURCES,"mon",["몰로코"])[0]["day"],3)
    def test_qualification_location(self):
        m=src("몰로코"); args=(m,"https://job-boards.greenhouse.io/moloco/jobs/1","Software Engineer Intern")
        row,_=d.row_for(*args,"Build server systems in Go and Docker. Bachelor degree.",location="Seoul, Korea")
        self.assertEqual(len(row),19)
        self.assertEqual((row[7],row[9],row[14],row[15]),("","미확인","상","미확인"))
        self.assertIsNone(d.row_for(*args,"Build server systems",location="US")[0])
        self.assertIsNone(d.row_for(*args,"Basic Qualifications\n2+ years of hands-on software development experience",location="Korea")[0])
        self.assertIsNone(d.row_for(*args,"2–5 years working experience",location="Korea")[0])
        self.assertIsNone(d.row_for(*args,"Basic Qualifications\nMS or Ph.D. degree in Computer Science",location="Korea")[0])
        self.assertIsNotNone(d.row_for(*args,"Basic Qualifications\nBS degree\nPreferred Qualifications\n3+ years of experience",location="Korea")[0])
        self.assertIsNone(d.row_for(m,args[1],"Frontend Engineer Intern","Build UI",location="Korea")[0])
    def test_portal(self):
        p=src("링커리어"); kw=dict(location="서울",official=False)
        self.assertIsNone(d.row_for(p,"https://linkareer.com/activity/1","백엔드 개발 인턴","",**kw)[0])
        self.assertIsNone(d.row_for(p,"https://linkareer.com/activity/1","백엔드 개발 인턴","",company="당근",**kw)[0])
        row,_=d.row_for(p,"https://linkareer.com/activity/1","백엔드 개발 인턴","서버",company="새회사",**kw)
        self.assertEqual(row[4],""); self.assertIn("linkareer.com",row[18])
        # Outside the capital area: small employers are dropped, unknown sizes wait for review.
        self.assertIsNone(d.row_for(p,"https://linkareer.com/activity/2","백엔드 개발 인턴","서버\n기업규모: 중소기업",company="새회사",location="부산")[0])
        for size,held in (("",True),("기업규모: 중견기업",False)):
            self.assertEqual(bool(d.region_check(p,"새회사","부산",size)[0]),held)
    def test_webtoon(self):
        h=d.ListingHTML(src("네이버웹툰")["url"])
        h.feed("""<a href="#n" onclick="show('30001')">백엔드 개발 인턴</a>""")
        self.assertEqual(d.links(src("네이버웹툰"),h.links),[("https://recruit.webtoonscorp.com/rcrt/view.do?annoId=30001","백엔드 개발 인턴")])
    def test_duplicate_preservation(self):
        a=["old","Moloco","1","Backend Engineer Intern","https://job-boards.greenhouse.io/moloco/jobs/1","2026-11-01"]+[""]*9+["지원완료","","",""]
        b=["new","몰로코","1","Backend Engineer Intern",a[4]+"?utm_source=test"]
        self.assertTrue(d.same_or_suspect(a,b))
        self.assertFalse(d.same_or_suspect(a,["new","몰로코","1","Data Engineer Intern",a[4]]))
        sheet=d.DeepSheet.__new__(d.DeepSheet); sheet.read=Mock(return_value=[d.HEAD,a]);sheet.append_verified=Mock()
        self.assertFalse(sheet.save(b)); sheet.append_verified.assert_not_called(); self.assertEqual(a[15],"지원완료")
        c=["new","몰로코","2","Data Engineer Intern","https://job-boards.greenhouse.io/moloco/jobs/2"]
        self.assertTrue(sheet.save(c)); sheet.append_verified.assert_called_once_with(d.DB,"A:S",c)
    def test_coverage_separate(self):
        cov=[[""] for _ in range(28)]
        cov[26]=["잡알리오","","","검색 성공",0,1,1,"","매일 필수","매일"]
        cov[27]=["잡알리오 (심층)","","prev","미실행","","","","","요일별 심층","목"]
        obj=d.DeepSheet.__new__(d.DeepSheet); obj.api=Mock(); obj.id="test"; obj.append_verified=Mock()
        r={"company":"잡알리오","status":"부분 확인","found":1,"details":1,"saved":1,"duplicates":0,"reason":"테스트"}
        obj.read=Mock(side_effect=[cov,[["잡알리오 (심층)","ts","prev","부분 확인","미확인",1,1,"실행 범위 1/1; 잡알리오: 부분 확인, 발견 1, 저장 1; 테스트"]]])
        with patch.object(d,"stamp",return_value="ts"): obj.record_source(src("잡알리오"),r,[r],1)
        self.assertEqual([x["range"] for x in obj.api.values.return_value.batchUpdate.call_args.kwargs["body"]["data"]],["'검색 커버리지'!B28","'검색 커버리지'!D28:H28"])
        self.assertEqual(obj.append_verified.call_args.args[0],d.HISTORY)
    def test_greenhouse_and_no_false_empty(self):
        fake={"jobs":[{"id":1,"title":"Software Engineer Intern","absolute_url":"https://job-boards.greenhouse.io/moloco/jobs/1","location":{"name":"Seoul, Korea"},"content":"<p>Server systems</p>"}],"meta":{"total":1}}
        with patch.object(d,"read_http",return_value=(json.dumps(fake),"x")):
            jobs,complete=d.greenhouse_jobs(src("몰로코"))
            self.assertTrue(complete);self.assertEqual(jobs[0][2]["location"],"Seoul, Korea")
        with patch.object(d,"source_listing",return_value=([],False,[],True)):
            r=d.collect_source(src("슈퍼루키"),SimpleNamespace(max_details=100))
            self.assertEqual((r["status"],r["found"]),("부분 확인","미확인"))
    def test_api_details_not_truncated(self):
        item=("https://job-boards.greenhouse.io/moloco/jobs/1","Software Engineer Intern",dict(text="server development",location="Seoul",company="몰로코"))
        with patch.object(d,"source_listing",return_value=([item,item],True,[],True)):
            r=d.collect_source(src("몰로코"),SimpleNamespace(max_details=1))
        self.assertEqual((r["status"],r["details"]),("검색 성공",2))
    def test_immediate_save_uncertain_write(self):
        sheet=Mock();sheet.read.return_value=[d.HEAD];sheet.save.return_value=True
        a=SimpleNamespace(max_details=10)
        item=("https://job-boards.greenhouse.io/moloco/jobs/1","Software Engineer Intern",dict(text="server development",location="Seoul",company="몰로코"))
        with patch.object(d,"source_listing",return_value=([item],True,[],True)):
            r=d.collect_source(src("몰로코"),a,sheet)
        self.assertEqual(r["saved"],1);sheet.save.assert_called_once()
        sheet.save.side_effect=RuntimeError("timeout")
        with patch.object(d,"source_listing",return_value=([item,item],True,[],True)):
            r=d.collect_source(src("몰로코"),a,sheet)
        self.assertTrue(r["store_error"]); self.assertEqual(r["saved"],0); self.assertEqual(r["status"],"부분 확인")
if __name__=="__main__": unittest.main()
