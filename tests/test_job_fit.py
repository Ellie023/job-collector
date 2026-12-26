"""Titles that were stored by mistake, or must never be lost. Employers are invented."""
import unittest
import job_fit
import platform_collector as pc
import deep_collector as d
from test_platform_collector import source, posting, URL
from test_deep_collector import src

HIGH=("백엔드 개발자 채용 (신입/경력)","서버/리눅스/시스템 엔지니어 모집 (신입, 경력)","IDC 클라우드 신입 엔지니어 채용","IT 인프라 엔지니어 신입 채용 (백업·서버·스토리지)",
      "클라우드 SA(솔루션 아키텍트) 신입&경력 채용","기술팀 플랫폼 개발 신입·경력 채용","IT 인프라 및 정보보안 운영 담당자 모집","ML Backend Engineer","마케팅 플랫폼 백엔드 개발자","백엔드 개발 및 유지보수 신입","네트워크 엔지니어(신입)","DevOps Engineer Intern")
MIDDLE=("웹(Full stack)개발자 채용 (신입/경력)","Data Engineer","펌웨어 개발 신입 채용","서버운영자(OP근무) 신입","서버(H/W) 시스템 엔지니어 신입","EndPoint 보안솔루션 엔지니어 신입","Robot System Engineer (신입)",
        "영업관리 시스템 개발자 (신입)","생산관리 시스템(MES) 개발자","회계 시스템 개발 및 유지보수","머신러닝/기계학습 엔지니어","2027 신입 공채 (개발 / 영업 / 디자인)","Tech 직무 인턴 채용","AI 건강 비서 풀스택 개발자")
OUT=("홀서빙 서버 서비스 - 경력직/신입","서버·시스템·스토리지 기술영업 신입 모집","IT총판(서버/스토리지 등)영업 신입","서버 영업/ 견적 지원 담당 신입","AWS Cloud Game Sales(신입,경력)","서버 스토리지 Pre-sales 엔지니어 신입","금융 클라우드 사업기획 및 B2B 마케팅 지원",
     "토목 인프라 공무 신입","현장 서비스 엔지니어 3상 UPS(AI 데이터센터)","자동화 설비 PLC 제어 (신입·경력)","액체로켓엔진 연소기 개발 연구원","디지털 회로설계(RTL) 엔지니어 [신입]","센서 & 물질 개발자 채용","출동 보안직 공채","전산입력 사무직 채용","데이터 라벨링 업무 보조","신입·경력 수시채용 | 연구개발·생산·품질·구매·경영지원",
     "자동화 설비 개발·조립·셋팅 엔지니어 모집 (신입·경력)","Packaging Assembly Engineer","Product Quality Engineer, Display/Component","Associate Account Strategist")

class Titles(unittest.TestCase):
    def test_fit(self):
        for want,titles in (("상",HIGH),("중",MIDDLE),(None,OUT)):
            for t in titles:
                with self.subTest(t): self.assertEqual(job_fit.judge(t)[0],want)
    def test_company_name_is_not_evidence(self):
        for company,title in (("㈜가나시스템","[가나시스템] 수입육 유통 채용공고 (신입)"),("다라 엔지니어링","[다라엔지니어링] 2027년 신입사원 공개채용"),("(주)마바클라우드","마바클라우드 신입 채용")):
            self.assertEqual(job_fit.judge(title,company),(None,job_fit.NO_EVIDENCE))
        self.assertEqual(job_fit.judge("[마바클라우드] 클라우드 엔지니어","마바클라우드")[0],"상")
    def test_general_title_needs_two_signals_in_the_body(self):
        self.assertEqual(job_fit.judge("2026년 하반기 수시채용","","백엔드 서버 개발")[0],"중")
        self.assertIsNone(job_fit.judge("2026년 하반기 수시채용","","서버")[0])

class Collectors(unittest.TestCase):
    def test_platform(self):
        def check(title,**k): return pc.classify_detail(source("원티드"),URL,"",posting(title=title,**k))
        row,_=check("백엔드 개발자 신입");self.assertEqual(row[14],"상")
        self.assertEqual(check("홀서빙 서버 신입"),(None,"비기술 업무: 외식·매장"))
        self.assertEqual(check("서버 기술영업 신입"),(None,"비기술 업무: 영업·마케팅"))
        self.assertNotIn("비기술 업무: 영업·마케팅",pc.UNREAD_REASONS)
    def test_deep(self):
        def check(title): return d.row_for(src("몰로코"),"https://job-boards.greenhouse.io/moloco/jobs/1",title,"서버 클라우드 신입",location="Seoul, Korea")
        self.assertEqual(check("백엔드 개발자 신입")[0][14],"상")
        self.assertEqual(check("발사체 하네스 개발 신입"),(None,"비기술 업무: 토목·설비·생산"))

class EntryEvidence(unittest.TestCase):
    """Only postings that say a new graduate may apply are stored; the rest wait for review."""
    URL="https://job-boards.greenhouse.io/moloco/jobs/1"
    def collect(self,title,text,**listing):
        from types import SimpleNamespace
        from unittest.mock import Mock,patch
        sheet=Mock(); sheet.read.return_value=[[]]; sheet.save.return_value=True
        info={"text":text,"location":"Seoul, Korea",**listing}
        with patch.object(d,"source_listing",return_value=([(self.URL,title,info)],True,[],True)):
            r=d.collect_source(src("몰로코"),SimpleNamespace(max_details=9,source_seconds=240),sheet)
        return r,sheet
    def test_no_entry_evidence_goes_to_review(self):
        r,sheet=self.collect("플랫폼 엔지니어 - Kubernetes","담당업무: 클라우드 서버 운영")
        sheet.save.assert_not_called(); self.assertEqual(sheet.hold.call_args[0][1],"신입 지원 가능 여부 미확인"); self.assertEqual(r["found"],0)
    def test_entry_level_is_stored(self):
        for title,text in (("데이터센터 운영 엔지니어 (채용연계형 인턴)","서버 운영"),("플랫폼 엔지니어","지원자격: 경력 무관"),("Associate Platform Engineer","Build cloud servers")):
            r,sheet=self.collect(title,text); sheet.save.assert_called_once(); sheet.hold.assert_not_called(); self.assertEqual(r["saved"],1)
    def test_entry_only_list_is_evidence(self):
        r,sheet=self.collect("DevOps 엔지니어","AWS 클라우드 구축 경험",_entry=True); sheet.save.assert_called_once()
    def test_contradicting_years_go_to_review(self):
        r,sheet=self.collect("빅데이터 엔지니어 신입 모집","자격요건\n• 경력 : 8 ~ 10년\n• 학력무관")
        sheet.save.assert_not_called(); self.assertEqual(sheet.hold.call_args[0][1],"신입 표기와 경력 요건 상충")
        for text in ("• 경력 : 신입 ~ 2년","• 경력 : 무관","우대사항\n• 경력 : 3년"): self.assertEqual(d.entry_check("엔지니어 신입",text),("",""))
    def test_senior_pool_and_military_titles(self):
        def row(title): return d.row_for(src("몰로코"),self.URL,title,"신입 가능 클라우드 서버",location="Seoul, Korea")[0]
        for t in ("Expert Cloud Architecture Engineer","Cloud Engineer 2 (Web Platform)","Software Engineer II","AI 엔지니어 인재Pool 등록","DevOps Engineer [산업기능요원]"): self.assertIsNone(row(t),t)
        for t in ("Cloud Engineer (Web 2 Platform)","ML Systems Engineer [신입/병특]","DevOps Engineer [신입/산업기능요원]"): self.assertIsNotNone(row(t),t)

if __name__=="__main__": unittest.main()
