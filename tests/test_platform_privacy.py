import contextlib, io, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.fernet import Fernet
import platform_collector as pc
from platform_report import load_key, write_recovery, read_recovery, summarize, ReportError, main as report_main
from test_platform_collector import source, posting

class LocationTests(unittest.TestCase):
    src=source("잡코리아")
    url="https://www.jobkorea.co.kr/Recruit/GI_Read/12345"
    def p(self,addresses=None,visible="",company_address="서울 강남구 가상로 1"):
        job={"@type":"JobPosting","title":"백엔드 신입 개발자","hiringOrganization":{"name":"테스트기업","address":{"streetAddress":company_address}},"description":"API 개발","experienceRequirements":"신입"}
        if addresses is not None:job["jobLocation"]=addresses
        page=pc.Page();page.feed('<script type="application/ld+json">'+json.dumps(job,ensure_ascii=False)+'</script>'+visible)
        return page
    def addr(self,value):return {"@type":"Place","address":{"@type":"PostalAddress","streetAddress":value}}
    def classify(self,p):return pc.classify_detail(self.src,self.url,"",p)
    def test_capital_street_only(self):
        r,e=self.classify(self.p(self.addr("서울 송파구 가상로 12")))
        self.assertFalse(e);self.assertEqual(r[12],"서울 송파구 가상로 12")
    def test_province_excluded(self):
        r,e=self.classify(self.p(self.addr("부산 해운대구 가상로 12")))
        self.assertTrue(r);self.assertIn("기업 규모 확인",e) # held for review, not saved
    def test_province_by_company_size(self):
        for size,saved,reason in (("중소기업, 주식회사",False,"중소기업"),("중견기업, 주식회사",True,""),("대기업",True,"")):
            r,e=self.classify(self.p(self.addr("부산 해운대구 가상로 12"),"<dl><dt>기업형태</dt><dd>"+size+"</dd></dl>"))
            self.assertEqual(bool(r),saved,size);self.assertIn(reason,e);self.assertEqual(bool(e),not saved)
    def test_multiple_work_locations(self):
        r,e=self.classify(self.p([self.addr("부산 해운대구 가상로 12"),self.addr("경기 성남시 가상로 1"),self.addr("경기 성남시 가상로 1")]))
        self.assertFalse(e);self.assertEqual(r[12],"부산 해운대구 가상로 12; 경기 성남시 가상로 1")
    def test_missing_and_company_address_ignored(self):
        html='<div data-sentry-component="RecruitmentItem"><span class="min-w-[80px]">기업주소</span><span class="text-[#222222]">서울 강남구 가상로 1</span></div>'
        r,e=self.classify(self.p(visible=html))
        self.assertFalse(e);self.assertEqual(r[12],"미확인")
    def test_visible_explicit_workplace(self):
        html='<div data-sentry-component="RecruitmentItem"><span class="min-w-[80px]">근무지주소</span><div><div><span class="text-[#222222]">인천 남동구 가상로 1</span><button><span>지도보기</span></button></div></div></div>'
        r,e=self.classify(self.p(visible=html))
        self.assertFalse(e);self.assertEqual(r[12],"인천 남동구 가상로 1")

class RecoveryPrivacyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"checkpoint.enc"
        self.report=Path(self.tmp.name)/"report.json"
        self.url="https://www.wanted.co.kr/wd/12345"
        self.row=pc.classify_detail(source("원티드"),self.url,"",posting())[0]
        self.record={"name":"원티드","write_enabled":True,"pending":[self.row],"seen":{self.url:"2099-01-01"},"candidates":[self.row],"review":[{"title":"PRIVATE_TITLE","url":"https://example.invalid/private"}],"errors":["RuntimeError SECRET_PRIVATE_CONTENT"]}
        self.key=Fernet(Fernet.generate_key())
    def test_encryption_roundtrip_minimal(self):
        write_recovery(self.path,[self.record],self.key)
        token=self.path.read_bytes()
        for value in (self.url,"PRIVATE_TITLE","테스트기업","SECRET_PRIVATE_CONTENT","pending"):
            self.assertNotIn(value.encode(),token)
        r=read_recovery(self.path,self.key)[0]
        self.assertEqual(set(r),{"name","write_enabled","pending","seen"})
        self.assertEqual(r["pending"],[self.row]);self.assertEqual(r["seen"],self.record["seen"])
    def test_wrong_key_tamper_and_plaintext_rejected(self):
        write_recovery(self.path,[self.record],self.key)
        with self.assertRaises(ReportError):read_recovery(self.path,Fernet(Fernet.generate_key()))
        data=bytearray(self.path.read_bytes());data[30]=ord("A") if data[30]!=ord("A") else ord("B");self.path.write_bytes(data)
        with self.assertRaises(ReportError):read_recovery(self.path,self.key)
        self.path.write_text(json.dumps([self.record]))
        with self.assertRaises(ReportError):read_recovery(self.path,self.key)
    def test_no_key_no_sheet_initialization(self):
        argv=["x","--source","원티드","--write","--report",str(self.report),"--recovery-out",str(self.path)]
        for value in ("","invalid"):
            with patch.dict(os.environ,{"REPORT_ENCRYPTION_KEY":value}),patch.object(sys,"argv",argv),patch.object(pc,"PAUSED",{}),patch.object(pc,"PlatformSheet") as sheet:
                self.assertEqual(pc.main(),3);sheet.assert_not_called();self.assertFalse(self.path.exists())
    def test_dry_run_without_key_no_artifact(self):
        argv=["x","--source","원티드","--report",str(self.report),"--recovery-out",str(self.path)]
        with patch.dict(os.environ,{"REPORT_ENCRYPTION_KEY":""}),patch.object(sys,"argv",argv),patch.object(pc,"PAUSED",{}),patch.object(pc,"PlatformSheet") as sheet,patch.object(pc,"run_source",side_effect=lambda s,a,sh,r,*_:r.update(self.record,write_enabled=False)):
            self.assertEqual(pc.main(),2);sheet.assert_not_called();self.assertFalse(self.path.exists())
    def test_recovery_passed_to_collector(self):
        key=Fernet.generate_key()
        with patch.dict(os.environ,{"REPORT_ENCRYPTION_KEY":key.decode()}):
            write_recovery(self.path,[self.record],load_key())
            argv=["x","--source","원티드","--write","--recover",str(self.path),"--report",str(self.report),"--recovery-out",str(Path(self.tmp.name)/"next.enc")]
            def runner(s,a,sh,r,checkpoint,pending,seen):
                self.assertEqual(pending,[self.row]);self.assertEqual(seen,self.record["seen"])
                r.update(self.record);checkpoint()
            with patch.object(sys,"argv",argv),patch.object(pc,"PAUSED",{}),patch.object(pc,"PlatformSheet") as sheet,patch.object(pc,"run_source",side_effect=runner):
                sheet.return_value.verify_candidates.return_value=[]
                self.assertEqual(pc.main(),2)
    def test_summary_counts_only(self):
        self.report.write_text(json.dumps([self.record],ensure_ascii=False))
        out=io.StringIO()
        summary=Path(self.tmp.name)/"summary.md"
        with patch.dict(os.environ,{"GITHUB_STEP_SUMMARY":str(summary)}),contextlib.redirect_stdout(out):
            summarize(self.report,"원티드")
        result=out.getvalue()+summary.read_text()
        for v in ("PRIVATE_TITLE","SECRET_PRIVATE_CONTENT",self.url,"테스트기업","CANDIDATE","REVIEW"):
            self.assertNotIn(v,result)
        self.assertIn("RuntimeError",result);self.assertIn("원티드",result)
    def test_check_dry_checkpoint_skipped(self):
        key=Fernet.generate_key()
        with patch.dict(os.environ,{"REPORT_ENCRYPTION_KEY":key.decode()}):
            write_recovery(self.path,[dict(self.record,write_enabled=False)],load_key())
            with patch.object(sys,"argv",["x","check","--path",str(self.path),"--source","원티드"]):
                self.assertEqual(report_main(),2)

if __name__=="__main__":unittest.main()
