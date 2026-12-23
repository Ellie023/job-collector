import unittest
import datetime as dt
from unittest.mock import Mock, patch
from deadline_recheck import *
import deadline_sources as ds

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
        attempts,confirmed,failures=revisit_auxiliary(row,fetch)
        self.assertEqual((attempts,failures),(1,[]))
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
        self.assertEqual(auxiliary_deadline(p,"https://www.jobkorea.co.kr/Recruit/GI_Read/123",row)[0][0],46381)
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

def page_of(html):
    p=AuditHTML();p.feed(html);return p

class RepairTests(unittest.TestCase):
    """Shapes below were copied from the live public pages/listings on 2026-12-23."""
    def test_company_spellings(self):
        p=page_of("<h1>카이트로닉스</h1><p>소프트웨어 신입 개발자 모집</p>")
        for name in ("(주)카이트로닉스","㈜카이트로닉스","주식회사 카이트로닉스","카이트로닉스"):
            self.assertTrue(company_matches(p,name),name)
        self.assertFalse(company_matches(p,"(주)카이트"))
        self.assertIn("sap",company_names("에스에이피(SAP)"))
    def test_saramin_clock_and_conflicts(self):
        p=page_of("<p>마감일 ~12/28(월) D-5 시작일 2026.12.21(월) 09:00 마감일 2026.12.28(월) 23:59</p>")
        self.assertEqual(labeled_date(p),"2026-12-28")
        self.assertEqual(labeled_date(p,kst=True),"2026-12-28T23:59:00+09:00")
        self.assertEqual(labeled_date(page_of("<p>접수기간 2026.12.01 ~ 2026.12.24 18:00</p>"),True),"2026-12-24T18:00:00+09:00")
        self.assertIsNone(labeled_date(page_of("<p>마감일 2026.12.24 마감일 2026.12.25</p>")))
        self.assertEqual(labeled_date(page_of("<p>마감일 2026.12.24 14 시작</p>"),True),"2026-12-24")
    def test_auxiliary_keeps_reworded_title_but_not_other_employer(self):
        row=pad(["id","(주)앰진","1","백엔드 개발자"])
        row[18]="https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=55889240"
        asked=[]
        def fetch(url,hosts):
            asked.append(url)
            return url,page_of("<h1>(주)앰진 백엔드 신입·경력 채용공고</h1><p>마감일 2026.12.28(월) 23:59</p>")
        attempts,confirmed,failures=revisit_auxiliary(row,fetch)
        self.assertEqual(asked,["https://m.saramin.co.kr/job-search/view?rec_idx=55889240"])
        self.assertEqual((len(confirmed),confirmed[0][2],failures),(1,False,[]))
        row[1]="다른회사"
        self.assertEqual(revisit_auxiliary(row,fetch)[1:],([],["사람인: 기업명 불일치"]))
        def denied(url,hosts): raise urllib.error.HTTPError(url,403,"x",{},None)
        self.assertEqual(revisit_auxiliary(row,denied)[2],["사람인: HTTP 403"])
    NAVER={"annoId":30005851,"sysCompanyCdNm":"NAVER CLOUD","annoSubject":"[NAVER CLOUD] 실시간 음성 대화 모델 기술 연구 (체험형 인턴)",
           "entTypeCdNm":"신입","empTypeCdNm":"인턴","staYmdTime":"2026.12.21 10:00:00","endYmdTime":"2026.12.24 18:00:00","stateCdNm":"채용진행중(게시/마감후미노출)"}
    def test_naver_paging_and_affiliate(self):
        other=dict(self.NAVER,annoId=2,sysCompanyCdNm="NAVER")
        pages={0:[self.NAVER],10:[other]}
        def get(url):
            first=int(u.parse_qs(u.urlsplit(url).query)["firstIndex"][0])
            return {"result":"Y","list":pages.get(first,[]),"totalSize":2}
        jobs,complete=LISTINGS["네이버클라우드"][0](get,"네이버클라우드")
        self.assertTrue(complete)
        self.assertEqual([j["_id"] for j in jobs],["30005851"])
        self.assertEqual(jobs[0]["validThrough"],"2026-12-24T18:00:00+09:00")
        short=lambda url:{"list":[self.NAVER],"totalSize":5}
        self.assertFalse(LISTINGS["네이버클라우드"][0](short,"네이버클라우드")[1])
    def test_official_listing_updates_row_without_url(self):
        listings=Listings(lambda url,hosts:{"list":[self.NAVER],"totalSize":1})
        src={"company":"네이버클라우드","url":"https://recruit.navercloudcorp.com/rcrt/list.do","detail":"/rcrt/view"}
        row=pad(["id","네이버클라우드","","실시간 음성 대화 모델 기술 연구 (체험형 인턴)"]);row[8]=46379;row[9]="미확인"
        job=official_evidence(row,src,"네이버클라우드",listings,None)
        changes=proposed(row,job,NOW)
        self.assertEqual(changes["J"],"접수 중")
        self.assertAlmostEqual(changes["I"],46380.75)
        self.assertIn("annoId=30005851",changes["S"])
        row[3]="없는 공고"
        with self.assertRaisesRegex(AuditError,"목록에 없음"): official_evidence(row,src,"네이버클라우드",listings,None)
        found,report=source_search(src,NOW,listings=listings)
        self.assertEqual((len(found),report["status"]),(1,"검색 성공"))
        self.assertIsNotNone(candidate(src,found[0][0],found[0][1],NOW,False))
    def test_listing_match_is_strict(self):
        jobs=[ds.posting(5464,"Backend","https://example.org/1","A",None),ds.posting(54,"Backend","https://example.org/2","A",None)]
        row=pad(["id","A","","Backend","https://example.org/jobs/?gh_jid=54"])
        self.assertEqual(listed(jobs,row,{"example.org"})["_id"],"54")
        row[4]=""
        self.assertIsNone(listed(jobs,row,{"example.org"}))
    def test_other_listing_shapes(self):
        def wrap(name,data): return LISTINGS[name][0](lambda url:data,name)
        jobs,ok=wrap("카카오",{"jobList":[{"realId":"P-1","jobOfferTitle":"보안 (경력)","endDate":None,"closeFlag":False,"statusCode":"PROGRESS"}],"totalJobCount":1})
        self.assertEqual((ok,jobs[0]["jobStatus"],jobs[0]["_entry"],jobs[0]["validThrough"]),(True,"open",False,None))
        jobs,ok=wrap("우아한형제들",{"data":{"totalSize":1,"list":[{"recruitNumber":"R1","recruitName":"x","recruitEndDate":"9999-12-31 00:00:00","isUnlimitedEndDate":True,"careerRestrictionMinYears":5}]}})
        self.assertEqual((ok,jobs[0]["validThrough"],jobs[0]["_entry"]),(True,None,False))
        jobs,ok=wrap("토스",{"success":[{"id":1,"title":"x","absolute_url":"https://toss.im/career/job-detail?gh_jid=1","location":{"name":"Seoul"},"metadata":[
            {"name":"(채용홈페이지) 커리어페이지 채용공고 클로징 일자 (…)","value":"2026-12-24"},{"name":"(채용홈페이지) 커리어페이지 채용공고 클로징 시각 (…)","value":"18:00"}]}]})
        self.assertEqual(jobs[0]["validThrough"],"2026-12-24T18:00:00+09:00")
        jobs,ok=wrap("라인플러스",{"result":{"data":{"allStrapiJobs":{"totalCount":2,"edges":[{"node":{"publish":True,"is_public":True,"strapiId":3,"title":"t","end_date":"2027-01-14T14:59:00.000Z","companies":[{"name":"LINE Plus"}],"cities":[{"name":"Bundang"}]}}]}}}})
        self.assertEqual((ok,len(jobs)),(False,1))
        jobs,ok=wrap("점핏",{"result":{"totalCount":1,"positions":[{"id":9,"title":"백엔드","companyName":"와이톤","newcomer":False,"locations":"서울 강남구","closedAt":"2026-12-23T23:59:59"}]}})
        self.assertEqual((ok,jobs[0]["_entry"]),(True,False))
        with self.assertRaises(ds.ListingError): wrap("카카오",{"error":1})
    def test_listing_failure_is_isolated_and_loaded_once(self):
        calls=[]
        def broken(url,hosts): calls.append(url); raise urllib.error.HTTPError(url,403,"x",{},None)
        l=Listings(broken)
        self.assertEqual(l.load("토스"),([],False,"목록 API HTTP 403")); l.load("토스")
        self.assertEqual(len(calls),1)
    def test_float_readback_and_date_text(self):
        self.assertTrue(close(46380.75,46380.750000001)); self.assertFalse(close(46380.75,46380.76)); self.assertFalse(close("",0))
        self.assertTrue(date_in_window("2026.12.24 18:00",NOW.date())); self.assertFalse(date_in_window("미공개",NOW.date()))
    def test_jasoseol_utc_clock(self):
        row=pad(["id","인하공업전문대학","107646","전산/IT(신입)"])
        p=page_of("<h1>인하공업전문대학</h1><p>접수기간 2026년 12월 10일 15:00 ~ 2026년 12월 31일 14:59</p>")
        self.assertAlmostEqual(auxiliary_deadline(p,"https://jasoseol.com/recruit/107646",row)[0][0],46387+1439/1440,5)
        self.assertAlmostEqual(auxiliary_deadline(p,"https://www.catch.co.kr/NCS/RecruitInfoDetails/1",row)[0][0],46387+899/1440,5)
        p.rendered=True  # Rendered in KST by our browser: never shift the clock twice.
        self.assertEqual(auxiliary_deadline(p,"https://jasoseol.com/recruit/107646",row)[0][0],46387)
    def test_retry_only_for_dropped_connection(self):
        calls=[]
        class Opener:
            def __init__(self,exc): self.exc=exc
            def open(self,r,timeout):
                calls.append(1)
                if len(calls)==1: raise self.exc
                return "ok"
        with patch("deadline_recheck.time.sleep"):
            self.assertEqual(open_url(Opener(urllib.error.URLError("reset")),None,1),"ok")
            calls.clear()
            with self.assertRaises(urllib.error.HTTPError): open_url(Opener(urllib.error.HTTPError("x",403,"x",{},None)),None,1)
            self.assertEqual(len(calls),1)
    def test_shifting_listing_is_swept_again(self):
        sweeps=[{1:"abcd",2:"defg",3:"ij"},{1:"abcd",2:"efgh",3:"ij"}]
        state={"n":0}
        def load(page):
            data=sweeps[state["n"]//3]; state["n"]+=1
            return [(c,c) for c in data.get(page,"")],10
        with patch("deadline_sources.time.sleep"): records,complete=ds.paged(load,start=1)
        self.assertTrue(complete); self.assertEqual("".join(sorted(records)),"abcdefghij")
    def test_listing_never_swaps_a_missing_number_for_the_same_title(self):
        jobs=[ds.posting("2002","Server Developer","https://toss.im/career/job-detail?gh_jid=2002","A",None)]
        url="https://toss.im/career/job-detail?gh_jid=1001"
        for number,link in (("1001",url),("",url),("1001","")):
            self.assertIsNone(listed(jobs,pad(["id","토스",number,"Server Developer",link]),{"toss.im"}),(number,link))
        row=pad(["id","토스","555","Server Developer"]);row[18]="https://www.wanted.co.kr/wd/555"
        self.assertEqual(listed(jobs,row,{"toss.im"})["_id"],"2002")  # 555 is Wanted's number.
        self.assertEqual(listed(jobs,pad(["id","토스","2002","바뀐 제목"]),{"toss.im"})["_id"],"2002")
    def test_closing_notice_without_a_date(self):
        row=pad(["id","에이컴퍼니","1","개발자"]);row[8]=46380;row[10]="정규직";row[18]="https://m.saramin.co.kr/job-search/view?rec_idx=1"
        page=page_of("<h1>개발자</h1><p>에이컴퍼니 본 채용정보는 마감되었습니다</p>")
        self.assertEqual(auxiliary_deadline(page,"https://m.saramin.co.kr/job-search/view?rec_idx=1",row),(None,True,False,True))
        with self.assertRaisesRegex(AuditError,"마감일 표기 없음"): auxiliary_deadline(page_of("<h1>개발자</h1><p>에이컴퍼니</p>"),"https://m.saramin.co.kr/job-search/view?rec_idx=1",row)
        history=[]
        class Fake:
            def read(self,tab,range_): return [HEAD,row] if tab==DB else []
            def append_verified(self,tab,range_,r): history.append((tab,r))
        def revisit(r,browser=None,listings=None): return revisit_auxiliary(r,lambda url,hosts:(url,page))
        with patch("deadline_recheck.revisit_auxiliary",revisit), patch("deadline_recheck.source_search",lambda src,*a,**k:([],{"source":src["company"],"status":"검색 성공","reason":"","dated":0})):
            stats=run(Fake(),NOW,write=True,listings=Listings(lambda url,hosts:{}))
        self.assertEqual((stats["platform_closed"],stats["auxiliary_date_differences"],stats["patches"],stats["write_errors"]),(1,0,0,0))
        self.assertEqual({t for t,_ in history},{HISTORY})
        self.assertTrue(any("날짜 표기 없음 (공고 마감됨)" in r[8] for _,r in history))
    def test_region_and_employment_type_of_platform_candidates(self):
        link="https://www.wanted.co.kr/wd/1"
        def outcome(company="A사",region="대전",size="",**extra):
            job={"title":"Backend Engineer, New Grad","description":"Java","employmentType":"FULL_TIME","hiringOrganization":{"name":company},
                 "jobLocation":{"address":{"addressCountry":"KR","addressRegion":region}},"validThrough":"2026-12-24","_size":size,**extra}
            sheet=Mock(); sheet.read.side_effect=lambda tab,rng:[HEAD] if tab==DB else []; sheet.save.return_value=True
            def search(src,*a,**k): return ([(link,job)] if src["company"]=="잡코리아" else []),{"source":src["company"],"status":"검색 성공","reason":"","dated":0}
            with patch("deadline_recheck.source_search",search): stats=run(sheet,NOW,write=True,listings=Listings(lambda url,hosts:{}))
            self.assertEqual(stats["write_errors"],0)
            return sheet.save.call_count,sheet.note_review.call_count
        self.assertEqual(outcome(region="서울"),(1,0))
        self.assertEqual(outcome(size="large"),(1,0))
        self.assertEqual(outcome(company="현대오토에버"),(1,0))
        self.assertEqual(outcome(),(0,1))
        self.assertEqual(outcome(size="small"),(0,0))
        self.assertEqual(outcome(region="서울",employmentType="CONTRACTOR"),(0,0))
        self.assertEqual(outcome(region="부산 서구 송도",size="small"),(0,0))
        for text in ("This is a 12-month fixed-term position.", "This is a temporary role.",
                     "Employment is for a fixed term of 12 months.", "Employment period: 12 months.", "계약기간: 1년"):
            self.assertEqual(outcome(region="서울",description="Java. "+text),(0,0),text)
        self.assertEqual(outcome(region="서울",description="Required Qualifications\nExperience: 3 years of backend development"),(0,1))
        self.assertEqual(outcome(region="서울",description="Preferred Qualifications\nExperience: 3 years of backend development"),(1,0))
    def test_company_intro_and_new_grad_conflict_are_not_lost(self):
        link="https://www.wanted.co.kr/wd/1"
        for desc,saved,held,review_only in (
            ("신입 지원 가능 정규직\nRequired Qualifications\nJava\nAbout the company\nOur team has 10 years of experience building systems.",1,0,0),
            ("신입 지원 가능 정규직\nRequired Qualifications\nExperience: 3 years of backend development",0,1,0),
            ("신입 지원 가능\nEmployment period: 12 months.",0,0,1),
        ):
            with self.subTest(desc=desc):
                job={"title":"백엔드 엔지니어","description":desc,"employmentType":"FULL_TIME","hiringOrganization":{"name":"테스트기업"},
                     "jobLocation":{"address":{"addressCountry":"KR","addressRegion":"서울"}},"validThrough":"2026-12-24"}
                sheet=Mock(); sheet.read.side_effect=lambda tab,rng:[HEAD] if tab==DB else []; sheet.save.return_value=True
                def search(src,*a,**k): return ([(link,job)] if src["company"]=="잡코리아" else []),{"source":src["company"],"status":"검색 성공","reason":"","dated":0}
                with patch("deadline_recheck.source_search",search): stats=run(sheet,NOW,write=True,listings=Listings(lambda url,hosts:{}))
                self.assertEqual((sheet.save.call_count,sheet.note_review.call_count,stats["review_only"]),(saved,held,review_only))
                self.assertEqual(stats["write_errors"],0)

    def test_ineligible_and_doubtful_candidates_are_not_saved(self):
        link="https://www.wanted.co.kr/wd/1"
        def job(text): return {"title":"백엔드 개발자","description":text,"hiringOrganization":{"name":"A사"},"jobLocation":{"address":{"addressCountry":"KR","addressRegion":"서울"}},"validThrough":"2026-12-24"}
        def outcome(text,rows=()):
            saved=[]
            noted=[]
            class Fake:
                def read(self,tab,range_): return [HEAD,*rows] if tab==DB else []
                def append_verified(self,*a): pass
                def save(self,r): saved.append(r); return True
                def note_review(self,r,why): noted.append(why)
            def search(src,*a,**k): return ([(link,job(text))] if src["company"]=="잡코리아" else []),{"source":src["company"],"status":"검색 성공","reason":"","dated":0}
            with patch("deadline_recheck.source_search",search): stats=run(Fake(),NOW,write=True,listings=Listings(lambda url,hosts:{}))
            self.assertEqual(stats["write_errors"],0)
            return len(saved),noted
        self.assertEqual(outcome("신입 정규직 백엔드 개발"),(1,[]))
        for text in ("신입 정규직<br>석사 학위 소지자","신입 정규직<br>경력 3년 필수","신입 정규직<br>2026년 8월 이전 졸업자만 지원"):
            self.assertEqual(outcome(text),(0,[]),text)
        self.assertEqual(outcome("신입 정규직<br>2026년 8월 졸업자"),(0,["졸업 시기 조건 확인 필요"]))
    def test_closed_row_is_not_due(self):
        row=pad(["id","A","1","t"]);row[8]=46379;row[9]="마감";row[10]="인턴"
        class Fake:
            def read(self,tab,range_): return [HEAD,row] if tab==DB else []
        with patch("deadline_recheck.source_search",lambda src,*a,**k:([],{"source":src["company"],"status":"검색 성공","reason":"","dated":0})):
            stats=run(Fake(),NOW,listings=Listings(lambda url,hosts:{}))
        self.assertEqual((stats["due"],stats["complete"]),(0,True))
    def saramin_job(self,number,day,hour=23,minute=59,level="1",close="1",company="(주)테스트",active=1):
        stamp=int(dt.datetime(2026,12,day,hour,minute,tzinfo=KST).timestamp())
        return {"id":str(number),"active":active,"expiration-timestamp":str(stamp),"close-type":{"code":close,"name":"접수마감일"},
                "company":{"detail":{"name":company}},"position":{"title":"백엔드 &amp; 서버 개발","location":{"code":"101010","name":"서울 &gt; 강남구"},
                "job-type":{"code":"1","name":"정규직"},"experience-level":{"code":level,"name":"신입","min":0,"max":0}}}
    def test_saramin_api_window(self):
        pages=[[self.saramin_job(1,24),self.saramin_job(2,24,level="2"),self.saramin_job(3,25,close="2")],[self.saramin_job(4,26),self.saramin_job(5,30)]]
        urls=[]
        def get(url):
            urls.append(url); return {"jobs":{"count":3,"start":len(urls)-1,"total":"900","job":pages[len(urls)-1]}}
        with patch.dict(os.environ,{"SARAMIN_API_KEY":"SECRET"}), patch("deadline_sources.time.sleep"):
            jobs,complete=ds.saramin(get,"사람인",dt.date(2026,12,24))
        self.assertTrue(complete); self.assertEqual(len(urls),2)
        by={j["_id"]:j for j in jobs}
        self.assertEqual(sorted(by),["1","2","3","4"])
        self.assertEqual((by["1"]["validThrough"],by["1"]["title"],by["1"]["_entry"]),("2026-12-24T23:59:00+09:00","백엔드 & 서버 개발",True))
        self.assertFalse(by["2"]["_entry"]); self.assertIsNone(by["3"]["validThrough"]); self.assertTrue(all(j["labelOnly"] for j in jobs))
    def test_saramin_api_never_claims_unordered_or_failed_lists(self):
        with patch.dict(os.environ,{"SARAMIN_API_KEY":"SECRET"}):
            jobs,complete=ds.saramin(lambda url:{"jobs":{"total":"9","job":[self.saramin_job(1,25),self.saramin_job(2,24)]}},"사람인",dt.date(2026,12,24))
            self.assertFalse(complete)
            for body,text in (({"code":2,"message":"x"},"API 키 무효"),({"result":{"code":4}},"일일 호출 한도 초과")):
                with self.assertRaisesRegex(ds.ListingError,text): ds.saramin(lambda url:body,"사람인")
            def denied(url,hosts): raise urllib.error.HTTPError(url,403,url,{},None)
            self.assertNotIn("SECRET",str(Listings(denied).load("사람인")))
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual(Listings(lambda *a:1/0).load("사람인"),([],False,"목록 API 키 미등록"))
    def test_saramin_api_covers_unreachable_page(self):
        today=dt.datetime.now(KST)
        job=self.saramin_job(55672473,24,company="(주)이너버스")
        job["expiration-timestamp"]=str(int((today+dt.timedelta(days=1)).timestamp()))
        row=pad(["id","이너버스","55672473","백엔드 개발(신입)"]);row[18]="https://m.saramin.co.kr/job-search/view?rec_idx=55672473"
        def down(url,hosts): raise urllib.error.URLError("reset")
        listing=Listings(lambda url,hosts:{"jobs":{"total":"1","job":[job]}})
        with patch.dict(os.environ,{"SARAMIN_API_KEY":"SECRET"}):
            self.assertEqual(len(revisit_auxiliary(row,down,listings=listing)[1]),1)
            row[1]="다른회사"
            self.assertEqual(revisit_auxiliary(row,down,listings=listing)[1:],([],["사람인: 연결 실패"]))
    def test_wanted_closed_phrase(self):
        self.assertTrue(posting_closed(page_of("<p>해당 공고는 마감된 공고입니다.</p>")))
    def test_mixed_employment_types_are_rechecked(self):
        for kind in ("정규직/계약직 병기","정규직/계약직/인턴 병기(확정 미확인)","정규직(전환 평가기간 3개월 계약직)","신입 공채"):
            self.assertEqual(due_kind(kind),(True,False),kind)
        for kind in ("계약직","계약직 2년","무기계약직","정규직 어시스턴트","기간제 휴직대체"):
            self.assertEqual(due_kind(kind),(False,False),kind)
        for kind in ("","미확인"):
            self.assertEqual(due_kind(kind),(True,True),kind)
    def test_application_channel(self):
        self.assertTrue(platform_only(page_of("<p>접수방법 사람인 입사지원 접수양식 사람인 이력서 양식 담당자 이메일 문의</p>")))
        self.assertTrue(platform_only(page_of("<p>지원방법 잡코리아 즉시지원 지원양식 잡코리아 이력서</p>")))
        self.assertFalse(platform_only(page_of("<p>접수방법 사람인 입사지원, 홈페이지 지원 담당자 x</p>")))
        self.assertFalse(platform_only(page_of("<p>접수기간∙방법 마감일 2026.12.24</p>")))
    def test_closed_board_posting_is_reported_not_written(self):
        row=pad(["id","코레이즈홀딩스","1","서버 인프라 엔지니어(신입)"]);row[8]=46380.99931;row[10]="정규직/계약직/인턴 병기"
        row[18]="https://m.saramin.co.kr/job-search/view?rec_idx=55656244"
        html="<h1>[코레이즈] 서버 인프라 엔지니어(신입) 채용</h1><p>(주)코레이즈홀딩스 본 채용정보는 마감되었습니다. 마감일 2026.12.07(월) 19:26 접수방법 마감된 채용정보는 지원할 수 없습니다. 접수양식 사람인</p>"
        class Fake:
            def read(self,tab,range_): return [HEAD,row] if tab==DB else []
        def revisit(r,browser=None,listings=None): return revisit_auxiliary(r,lambda url,hosts:(url,page_of(html)))
        with patch("deadline_recheck.revisit_auxiliary",revisit), patch("deadline_recheck.source_search",lambda src,*a,**k:([],{"source":src["company"],"status":"검색 성공","reason":"","dated":0})):
            stats=run(Fake(),NOW,listings=Listings(lambda url,hosts:{}))
        self.assertEqual((stats["due"],stats["platform_closed"],stats["auxiliary_date_differences"],stats["platform_is_channel"],stats["unverified"],stats["patches"]),(1,1,1,0,1,0))
    def test_verdict(self):
        base=dict(complete=False,official_verified=0,auxiliary_verified=0,write_errors=0,due=9)
        self.assertEqual(verdict(base),3)
        self.assertEqual(verdict(dict(base,auxiliary_verified=1)),2)
        self.assertEqual(verdict(dict(base,auxiliary_verified=1,write_errors=1)),3)
        self.assertEqual(verdict(dict(base,due=0)),2)
        for states,code in ((("실행 오류","검색 성공"),3),(("접근 실패","접근 실패"),3),(("접근 실패","부분 확인"),2)):
            self.assertEqual(verdict(dict(base,due=0,sources=[{"status":s} for s in states])),code,states)
    def test_run_read_only_end_to_end(self):
        row=pad(["id","NAVER Cloud","","실시간 음성 대화 모델 기술 연구 (체험형 인턴)"]);row[8]=46379;row[10]="미확인"
        class Fake:
            def read(self,tab,range_): return [HEAD,row] if tab==DB else []
        def fetch(url,hosts): raise urllib.error.URLError("offline")
        l=Listings(lambda url,hosts:{"list":[self.NAVER],"totalSize":1})
        with patch("deadline_recheck.fetch_page",fetch), patch.dict(source_search.__kwdefaults__ or {},{}):
            old=source_search.__defaults__; source_search.__defaults__=tuple(fetch if d is fetch_page or getattr(d,"__name__","")=="fetch_page" else d for d in old)
            try: stats=run(Fake(),NOW,listings=l)
            finally: source_search.__defaults__=old
        self.assertEqual((stats["due"],stats["due_type_unconfirmed"],stats["official_verified"],stats["patches"],stats["patches_verified"]),(1,1,1,1,0))
        self.assertEqual((stats["new_candidates"],stats["duplicates"]),(1,1))
        json.dumps(stats,ensure_ascii=False)

if __name__=="__main__":
    unittest.main()
