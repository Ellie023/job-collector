import json, unittest, tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from platform_collector import (Page, classify_detail, sources, canonical_detail, collect_links,
                                duplicate, date_from, run_source, PlatformSheet, HEAD)
from collector import deadline_serial

def source(name):return next(s for s in sources() if s["name"]==name)
def posting(title="백엔드 엔지니어(신입)", company="테스트기업", body="주요업무 API 개발 자격요건 Java 프로젝트 마감일 상시채용 근무지역 서울", **kw):
    job={"@type":"JobPosting","title":title,"hiringOrganization":{"name":company},
         "description":"백엔드 API 개발 및 Docker 배포",
         "jobLocation":{"address":{"addressCountry":"KR","addressRegion":"서울","addressLocality":"강남구"}},
         "experienceRequirements":["신입"],"employmentType":"FULL_TIME",**kw}
    p=Page();p.feed(f'<h1>{title}</h1><p>{body}</p><script type="application/ld+json">{json.dumps(job,ensure_ascii=False)}</script>');return p
URL="https://www.wanted.co.kr/wd/12345"
class PlatformTests(unittest.TestCase):
    def test_all_sources(self):
        self.assertEqual(len(sources()),11)
        self.assertEqual(sum(s["disability"] for s in sources()),6)
    def test_tracking_and_security(self):
        s=source("사람인")
        self.assertEqual(canonical_detail(s,"https://www.saramin.co.kr/zf_user/jobs/view?rec_idx=12&utm=x"), "https://m.saramin.co.kr/job-search/view?rec_idx=12")
        self.assertIsNone(canonical_detail(s,"https://evil.example/?rec_idx=12"))
    def test_kead_onclick(self):
        s=source("한국장애인고용공단")
        raw='<a href="javascript:void(0)" onclick="javascript:fn_bbsView(\'218389\');">개발자 신입</a>'
        p=Page();p.feed(raw)
        self.assertIn("https://www.kead.or.kr/bbs/jobinfo/bbsView.do?bbsCnId=218389&bbsCode=jobinfo&menuId=MENU2201",collect_links(s,s["urls"][0],p,raw))
    def test_actual_schema(self):
        row,why=classify_detail(source("원티드"),URL,"",posting())
        self.assertFalse(why);self.assertEqual(len(row),len(HEAD));self.assertEqual(row[1],"테스트기업")
        self.assertEqual(row[4],"미확인");self.assertEqual(row[15],"미확인");self.assertEqual(row[8],"수시")
    def test_disability_filter(self):
        s=source("인크루트 장애인채용")
        url="https://job.incruit.com/jobdb_info/jobpost.asp?job=2612160000548"
        self.assertIsNone(classify_detail(s,url,"",posting())[0])
        row,_=classify_detail(s,url,"",posting(title="장애인 신입 채용 백엔드 개발자"))
        self.assertEqual(row[16],"전용")
    def test_front_and_expired(self):
        s=source("원티드")
        self.assertIsNone(classify_detail(s,URL,"",posting(title="Frontend 인턴"))[0])
        self.assertIsNone(classify_detail(s,URL,"",posting(validThrough="2000-01-01"))[0])
        self.assertIsNone(classify_detail(s,URL,"",posting(title="서버 개발자 경력 3년 이상"))[0])
    def test_jobkorea_open_ended_is_not_a_year_away(self):
        s=source("잡코리아"); url="https://www.jobkorea.co.kr/Recruit/GI_Read/12345"
        def deadline(body,description=""):
            page=posting(body=body,validThrough="2099-11-23T15:00:00")
            if description:page.feed(f'<meta name="description" content="{description}">')
            row,why=classify_detail(s,url,"",page)
            self.assertFalse(why);return row[8]
        dated=deadline_serial("2099-11-23T15:00:00")[0]
        self.assertEqual(deadline("접수기간 시작일 2098.11.24(화) 마감일 상시채용"),"수시")
        self.assertEqual(deadline("본문","경력 : 신입, 마감일 : 상시채용"),"수시")
        self.assertEqual(deadline("마감일 채용시까지"),"수시")
        self.assertEqual(deadline("마감일 2099.11.23(월)"),dated)
        # Another posting's label in the page must not override this posting's own date.
        self.assertEqual(deadline("추천 공고 마감일 상시채용","경력 : 신입, 마감일 : 2099.11.23"),dated)
    def test_date(self):
        self.assertEqual(date_from("2027.01.15"),"2027-01-15")
        self.assertEqual(date_from("2027.01.15 24:00"),"2027-01-16T00:00:00")
        self.assertIn("시각 미공개",deadline_serial(date_from("2027.01.15"))[1])
    def test_duplicate_previous_external_link(self):
        old=["old","테스트기업","999","다른 제목",None]+[""]*13+["출처 https://www.wanted.co.kr/wd/12345?ref=x"]
        row,_=classify_detail(source("원티드"),URL,"",posting())
        self.assertTrue(duplicate(old,row))
        self.assertFalse(duplicate(["other","다른 회사","15","다른 직무"],row))
    def test_write_before_history_and_recovery(self):
        class Fake:
            def __init__(self):self.calls=[]
            def save(self,row):self.calls.append(("save",row[0]));return "saved"
            def record_platform(self,*args):self.calls.append(("history",args[0]))
        s=source("원티드");r={};f=Fake()
        a=SimpleNamespace(detail_url=[URL],max_details=2)
        page=posting();page.final_url=URL
        with patch("platform_collector.fetch_page",return_value=(page,"")),patch("platform_collector.time.sleep"):
            run_source(s,a,f,r,lambda:None,[])
        self.assertEqual(r["saved"],1);self.assertEqual(r["pending"],[]);self.assertTrue(r["history_verified"])
        self.assertEqual([x[0] for x in f.calls],["save","history"])
    def test_uncertain_append_no_retry(self):
        s=object.__new__(PlatformSheet)
        row,_=classify_detail(source("원티드"),URL,"",posting())
        with patch.object(s,"read",side_effect=[[HEAD],[HEAD,row]]), patch.object(s,"append_verified",side_effect=TimeoutError) as app:
            self.assertEqual(s.save(row),"verified_after_uncertain");self.assertEqual(app.call_count,1)
    def test_failure_pending(self):
        class Fake:
            def save(self,row):raise TimeoutError
            def record_platform(self,*args):pass
        r={};a=SimpleNamespace(detail_url=[URL],max_details=2);page=posting();page.final_url=URL
        with patch("platform_collector.fetch_page",return_value=(page,"")),patch("platform_collector.time.sleep"):
            run_source(source("원티드"),a,Fake(),r,lambda:None,[])
        self.assertEqual(len(r["pending"]),1);self.assertEqual(r["saved"],0)
        self.assertEqual(r["status"],"저장 미완료")
if __name__=="__main__":unittest.main()
