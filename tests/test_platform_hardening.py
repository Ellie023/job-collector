"""Regression tests: each case reproduced a defect in the first pilot version."""
import re, sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
sys.path.insert(0,str(Path(__file__).parent))
import platform_collector as pc
from platform_sources import TECH_WORDS
from test_platform_collector import source, posting, URL

W=source("원티드")
def link(n):return f"https://www.wanted.co.kr/wd/{n}"
def args(**k):return SimpleNamespace(**{"detail_url":None,"max_details":2,"max_queries":2,"max_pages":1,"browser":False,**k})
def row(title="백엔드 개발자",number="1",deadline="수시",company="A사"):
    return ["wanted-"+number,company,number,title,"미확인","","","",deadline]+[""]*9+["Python 원티드; "+link(number)]
class Fake:
    def __init__(self,rows=()):self.rows=[pc.HEAD,*rows];self.history=[];self.notes=[]
    def read(self,tab=pc.DB,*a):return self.rows if tab==pc.DB else self.notes
    def all_rows(self,tab):return self.read(tab)
    def append_verified(self,tab,rng,r):(self.rows if tab==pc.DB else self.notes).append(r)
    def record_platform(self,*a):self.history.append(a)
    save=pc.PlatformSheet.save
    known=pc.PlatformSheet.known
    note_review=pc.PlatformSheet.note_review
def run(fetch,items=(),sheet=None,recovery=(),seen=None,**k):
    r={}
    with patch("platform_collector.fetch_page",side_effect=fetch),patch("platform_collector.discover",return_value=(list(items),[],1,1)),patch("platform_collector.time.sleep"):
        pc.run_source(W,args(**k),sheet,r,lambda:None,list(recovery),seen)
    return r
def serve(calls=None,**kw):
    def fetch(url):
        if calls is not None:calls.append(url)
        page=posting(**kw);page.final_url=url;return page,""
    return fetch
def fail(code,calls=None):
    def fetch(url):
        if calls is not None:calls.append(url)
        raise HTTPError(url,code,"",{},None)
    return fetch

class Experience(unittest.TestCase):
    def accepted(self,exp):
        return pc.classify_detail(W,URL,"",posting(title="백엔드 개발자",experienceRequirements=exp,description="API 개발. 신입 교육 담당"))[0] is not None
    def test_required_experience_rejected(self):
        for e in ("경력 3~5년","경력 3년↑","3년 이상","경력(3년~10년)","신입 불가, 경력만",{"monthsOfExperience":"36"},{"monthsOfExperience":6}):
            with self.subTest(e):self.assertFalse(self.accepted(e))
    def test_junior_kept(self):
        for e in ("신입","신입·경력","경력무관","신입 또는 경력 3년 이상","경력 3년 이상 또는 신입","경력 0~3년","신입~8년",{"monthsOfExperience":"0"}):
            with self.subTest(e):self.assertTrue(self.accepted(e))
    def test_saramin_unlabeled_years(self):
        p=pc.Page();p.feed('<meta name="title" content="[테스트] 백엔드 개발자 채용(D-5) - 사람인"><p>주요 채용 정보 근무형태 정규직 경력 3년 이상 학력 대졸 마감일 D-5 지역 서울 근무일시 09:00 우대사항 인턴 경험 복리후생 접수기간 및 문의처</p>')
        self.assertIsNone(pc.classify_detail(source("사람인"),"https://m.saramin.co.kr/job-search/view?rec_idx=1","",p)[0])
class Disability(unittest.TestCase):
    def test_product_description_is_not_a_track(self):
        for t in ("장애인 고용 플랫폼 서비스를 개발하고 채용 시스템 운영","장애인 채용 솔루션 백엔드 개발"):self.assertFalse(pc.DISABILITY.search(t),t)
        for t in ("장애인 우대","장애인 채용","장애인 신입 채용","국가유공자 및 장애인은 관련법에 의거 우대"):self.assertTrue(pc.DISABILITY.search(t),t)
class Coverage(unittest.TestCase):
    def test_every_keyword_within_first_19(self):
        for name in ("고용24(장애인 IT)","한국장애인고용공단"):
            values={v for u in source(name)["urls"][:19] for vs in parse_qs(urlsplit(u).query).values() for v in vs}
            self.assertEqual([w for w in TECH_WORDS if w not in values],[],name)
    def test_rejected_links_do_not_starve_others(self):
        items=[(link(i),"백엔드") for i in range(1,5)];calls=[]
        first=run(serve(calls,title="Frontend 인턴"),items)
        run(serve(calls,title="Frontend 인턴"),items,seen=first["seen"])
        self.assertEqual(sorted(calls),[u for u,_ in items])
    def test_rejected_this_week_is_not_opened_again(self):
        items=[(link(i),"백엔드") for i in range(1,5)]
        ago=lambda days:(pc.now()-pc.dt.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        seen={link(1):pc.REJECTED+ago(1),link(2):pc.REJECTED+ago(6.9),link(3):pc.REJECTED+ago(7.1),"https://www.wanted.co.kr/wd/90":pc.REJECTED+ago(2),"https://www.wanted.co.kr/wd/91":ago(9)}
        calls=[];r=run(serve(calls,title="Frontend 인턴"),items,seen=seen,max_details=0)
        self.assertEqual(calls,[link(4),link(3)]) # New first, then the rejection older than a week.
        self.assertEqual(r["recent_skipped"],2)
        # A listing cut short today must not forget this week's rejections.
        self.assertIn("https://www.wanted.co.kr/wd/90",r["seen"]);self.assertNotIn("https://www.wanted.co.kr/wd/91",r["seen"])
    def next_day(self,result):
        """Marks as the following run gets them: through the encrypted recovery file, one day older."""
        import os,tempfile
        from cryptography.fernet import Fernet
        key=Fernet(Fernet.generate_key())
        with tempfile.TemporaryDirectory() as d:
            path=os.path.join(d,"r.enc");pc.write_recovery(path,[{**result,"write_enabled":True}],key);seen=pc.read_recovery(path,key)[0]["seen"]
        back=lambda t:(pc.dt.datetime.fromisoformat(t)-pc.dt.timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
        return {u:(pc.REJECTED if t.startswith(pc.REJECTED) else "")+back(pc.mark_time(t)) for u,t in seen.items()}
    def test_unreadable_posting_is_opened_again_next_day(self):
        def empty(url):
            page=pc.Page();page.final_url=url;return page,""
        def broken(url):raise ValueError("parse")
        def redirect(url):
            page=posting();page.final_url="https://elsewhere.example/";return page,""
        for fetch in (empty,broken,redirect,fail(500)):
            first=run(fetch,[(link(1),"백엔드")],Fake(),max_details=0);self.assertEqual(first["saved"],0)
            calls=[];s=Fake();r=run(serve(calls),[(link(1),"백엔드")],s,seen=self.next_day(first),max_details=0)
            self.assertEqual((calls,r["saved"],r["recent_skipped"]),([link(1)],1,0))
    def test_confirmed_rejection_waits_a_week(self):
        for fetch in (serve(title="Frontend 인턴"),serve(validThrough="2000-01-01"),fail(404)):
            first=run(fetch,[(link(1),"백엔드")],Fake(),max_details=0)
            calls=[];r=run(serve(calls),[(link(1),"백엔드")],Fake(),seen=self.next_day(first),max_details=0)
            self.assertEqual((calls,r["recent_skipped"]),([],1))
    def test_marks_from_before_the_distinction_are_not_skipped(self):
        calls=[];run(serve(calls),[(link(1),"백엔드")],Fake(),seen={link(1):pc.stamp()},max_details=0);self.assertEqual(calls,[link(1)])
    def test_failing_links_do_not_hold_back_untried_ones(self):
        for code in (500,403):
            items=[(link(i),"백엔드") for i in range(1,4)];seen={};opened=[]
            for _ in range(3):
                calls=[]
                with patch("platform_collector.over_budget",side_effect=lambda a,share=1.0:len(calls)>=2):
                    r=run(fail(code,calls),items,Fake(),seen=seen,max_details=0)
                opened+=calls;seen=self.next_day(r)
            self.assertEqual({u if isinstance(u,str) else u.full_url for u in opened},{u for u,_ in items},code)
    def test_no_count_cap_still_stops_at_time_budget(self):
        items=[(link(i),"백엔드") for i in range(1,301)];calls=[]
        r=run(serve(calls,title="Frontend 인턴"),items,max_details=0);self.assertEqual(len(calls),300)
        calls=[]
        with patch("platform_collector.over_budget",side_effect=lambda a,share=1.0:len(calls)>=40):
            r=run(serve(calls,title="Frontend 인턴"),items,max_details=0)
        self.assertEqual(len(calls),40);self.assertIn("시간 예산으로 나머지 상세 미조회",r["errors"])
    def test_no_cap_without_time_budget_is_refused(self):
        with patch.object(sys,"argv",["x","--max-details","0"]),patch("sys.stderr"):
            with self.assertRaises(SystemExit):pc.main()
    def test_slow_sources_run_last(self):
        from platform_sources import run_order,sources
        names=[s["name"] for s in sources()];order=run_order(names)
        self.assertEqual(sorted(order),sorted(names));self.assertEqual(order[-2:],["한국장애인고용공단","고용24(장애인 IT)"]);self.assertEqual(order[:2],["사람인","잡코리아"])
    def test_stored_links_skip_detail(self):
        calls=[];items=[(link(1),"백엔드"),(link(2),"백엔드"),(link(3),"백엔드")]
        r=run(serve(calls,company="B사"),items,Fake([row(number="1"),row(number="2")]))
        self.assertEqual(calls,[link(3)]);self.assertEqual((r["known_skipped"],r["saved"]),(2,1))
class Recovery(unittest.TestCase):
    def test_closed_or_deleted_posting_leaves_queue(self):
        for fetch in (serve(validThrough="2000-01-01"),fail(404)):
            r=run(fetch,sheet=Fake(),recovery=[row()])
            self.assertEqual((r["pending"],len(r["dropped"])),([],1));self.assertNotEqual(r["status"],"저장 미완료")
    def test_network_failure_keeps_queue(self):
        for code in (403,500):
            r=run(fail(code),sheet=Fake(),recovery=[row()])
            self.assertEqual((len(r["pending"]),r["dropped"]),(1,[]));self.assertEqual(r["status"],"저장 미완료")
class Limits(unittest.TestCase):
    def test_block_stops_details(self):
        calls=[];r=run(fail(403,calls),[(link(i),"백엔드") for i in range(9)],max_details=9)
        self.assertEqual(len(calls),1);self.assertEqual(r["status"],"접근 실패");self.assertFalse(any(t.startswith(pc.REJECTED) for t in r["seen"].values())) # Tried, never rejected.
    def test_budget_still_records_history(self):
        calls=[];s=Fake()
        with patch("platform_collector.over_budget",return_value=True):r=run(serve(calls),[(link(1),"백엔드")],s)
        self.assertEqual(calls,[]);self.assertEqual(len(s.history),1);self.assertTrue(r["history_verified"])
    def test_budget_stops_discovery(self):
        a=args(time_budget=10,started=pc.time.monotonic()-9)
        with patch("platform_collector.fetch_page") as f:
            errors=pc.discover(W,a)[1]
        f.assert_not_called();self.assertIn("시간 예산으로 나머지 목록 미조회",errors)
    def test_one_blocked_employer_does_not_stop_others(self):
        src=source("기업 공식 페이지(장애인 IT)");calls=[]
        with patch("platform_collector.fetch_page",side_effect=fail(403,calls)),patch("platform_collector.time.sleep"):
            pc.discover(src,args(max_queries=17))
        hosts=[urlsplit(u).hostname for u in calls]
        self.assertGreater(len(hosts),10);self.assertEqual(len(hosts),len(set(hosts)))
class Retry(unittest.TestCase):
    def attempts(self,effect):
        with patch("platform_collector.urlopen",side_effect=effect) as u,patch("platform_collector.time.sleep"):
            try:pc.open_with_retry("req",1)
            except OSError:pass
        return u.call_count
    def test_only_connection_errors_retry_once(self):
        self.assertEqual(self.attempts([URLError("reset"),"ok"]),2)
        self.assertEqual(self.attempts([TimeoutError(),TimeoutError(),"ok"]),2)
        self.assertEqual(self.attempts([HTTPError("u",403,"",{},None),"ok"]),1)
class Duplicates(unittest.TestCase):
    def test_kinds(self):
        new=row(number="2")
        self.assertEqual(pc.match_kind(row(number="2",title="다름"),new),"duplicate")
        self.assertEqual(pc.match_kind(row("시니어 백엔드 개발자"),new),"similar")
        self.assertEqual(pc.match_kind(row(),new),"similar")
        other=["saramin-9","A사","9","백엔드 개발자","","","","","수시"]+[""]*10
        self.assertEqual(pc.match_kind(other,new),"duplicate")
        other[8]=40000.0;self.assertEqual(pc.match_kind(other,new),"similar")
        self.assertEqual(pc.match_kind(row(company="B사"),new),"")
    def test_similar_goes_to_review_not_db(self):
        s=Fake([row("시니어 백엔드 개발자",company="테스트기업")])
        r=run(serve(title="백엔드 개발자"),[(link(2),"백엔드")],s)
        self.assertEqual((r["saved"],r["duplicates"],r["pending"],len(s.rows)),(0,0,[],2))
        self.assertEqual([n[8] for n in s.notes],["백엔드 개발자 | "+link(2)])
        self.assertIn("유사",r["review"][0]["reason"]);self.assertEqual(r["review"][0]["url"],link(2))
class ExitCodes(unittest.TestCase):
    def test_partial_and_failure_differ(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            argv=["x","--source","원티드","--report",d+"/r.json"]
            for status,code in (("부분 확인",2),("저장 미완료",3)):
                with patch.object(sys,"argv",argv),patch("builtins.print"),patch("platform_collector.run_source",side_effect=lambda s,a,sh,r,*_:r.update(name=s["name"],status=status)):
                    self.assertEqual(pc.main(),code)
if __name__=="__main__":unittest.main()
