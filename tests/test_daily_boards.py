import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import collector as c
import daily_boards as b
import deep_collector as deep
import job_identity

CORE = json.loads((c.ROOT/"sources.json").read_text(encoding="utf-8"))
NEW = {src["company"]:src for src in CORE if src.get("daily")}
ARGS = SimpleNamespace(browser=False, max_pages=1)
BODY = "담당 업무\n서버 개발, 클라우드 운영\n지원 자격\n신입 지원 가능\n" + "분산 서버를 설계하고 인프라를 자동화합니다.\n"*6


def run(name, jobs, complete=True):
    with patch.object(b,"listing",return_value=(jobs,complete)), patch.object(c.time,"sleep"), patch.object(c,"fetch",side_effect=AssertionError):
        return c.collect(NEW[name],ARGS,None)


class DailyBoards(unittest.TestCase):
    def test_scope_and_no_double_scan(self):
        self.assertEqual(len(CORE),26)
        self.assertEqual(set(NEW),set(b.BOARDS))
        self.assertEqual(len(NEW),9)
        deep_names = {s["company"] for s in json.loads((c.ROOT/"deep_sources.json").read_text())}
        self.assertFalse(set(NEW) & deep_names)
        for name in [*NEW,"신세계아이앤씨","SK AX","SK하이닉스"]:
            self.assertTrue(deep.excluded_core(name),name)
        self.assertFalse(deep.excluded_core("SKY연구소"))
        self.assertTrue(job_identity.same_employer("SK주식회사(AX)","SK AX"))
        self.assertFalse(job_identity.same_employer("SK하이닉스","SK AX"))

    def test_history_only_without_daily_coverage_row(self):
        sheet = c.Sheet.__new__(c.Sheet)
        sheet.read = Mock(return_value=[["출처"],["플랫폼"]])
        sheet.api = Mock()
        sheet.append_verified = Mock()
        for name in NEW:
            sheet.record(name,"부분 확인",1,2,"요약",0)
            self.assertEqual(sheet.append_verified.call_args.args[2][1:3],["핵심 기업 채용 수집",name])
        self.assertEqual(sheet.append_verified.call_count,9)
        sheet.api.values.assert_not_called()
        with self.assertRaises(RuntimeError):
            sheet.record("없는 기업","부분 확인",1,2,"요약",0)

    def test_shared_no_html_fallback_on_failure(self):
        with patch.object(b,"listing",side_effect=ValueError("private response")), patch.object(c,"fetch") as read:
            r=c.collect(NEW["SK그룹"],ARGS,None)
            self.assertEqual(r["status"],"접근 실패")
            self.assertNotIn("private response",r["reason"])
            read.assert_not_called()

    def test_sk_distinct_employers_eligibility_and_public_report(self):
        rows=[dict(noticeID="R"+str(i+1),corpName=co,title="신입 백엔드 개발자",recruitType="신입",end="2099년 02월 14일(목)")
              for i,co in enumerate(("SK주식회사(AX)","SK텔레콤"))]
        with patch.object(b,"public",return_value=json.dumps(dict(list=rows,totalCount=2,success=True))):
            jobs, complete=b.listing(NEW["SK그룹"],Mock())
        self.assertTrue(complete)
        for j in jobs: j["_text"]=BODY
        r=run("SK그룹",jobs)
        self.assertEqual([row[1] for row in r["candidates"]],["SK AX","SK텔레콤"])
        self.assertEqual([row[2] for row in r["candidates"]],["R1","R2"])
        self.assertNotIn("SK AX",json.dumps(c.public_result(r),ensure_ascii=False))
        with patch.object(b,"public",return_value=json.dumps(dict(list=rows,totalCount=3,success=True))):
            self.assertFalse(b.listing(NEW["SK그룹"],Mock())[1])

    def test_sk_wrong_employer_or_sidebar_cannot_supply_requirements(self):
        job=b.offer("SK AX","R19","신입 서버 개발자","https://www.skcareers.com/Recruit/Detail/R19")
        page=SimpleNamespace(body=["About the job",BODY,job["title"],"회사","SK하이닉스"])
        self.assertEqual(b.article(job,page),"")
        page.body=["About the job","이미지",job["title"],"회사","SK주식회사(AX)",BODY]
        self.assertEqual(b.article(job,page),"")
        page.body=["About the job",BODY,job["title"],"회사","SK주식회사(AX)","마감된 공고"]
        self.assertNotIn("마감된 공고",b.article(job,page))

    def test_senior_nontech_and_unread_detail_never_enter_db(self):
        job=lambda n,t,**kw:b.offer("두나무",n,t,"https://careers.dunamu.com/detail/"+str(n),**kw)
        jobs=[job(1,"개발자 인턴",career="경력",body=BODY),job(2,"경영지원 신입",body=BODY),
              job(3,"인프라 인재풀",body=BODY),job(4,"서버 개발자 신입",body=BODY+"필수 자격\n경력 3년 이상 필수"),
              job(5,"백엔드 신입",body="메뉴")]
        jobs[-1]["_detail"]=lambda:""
        r=run("두나무",jobs)
        self.assertNotEqual(r["status"],"검색 성공")
        self.assertEqual(r["found"],0)
        self.assertTrue(any("본문 미확인" in x["reason"] for x in r["review"]))

    def test_shared_boards_filter_even_when_the_server_ignores_the_query(self):
        notice=dict(company="kt ds",recruitNoticeSn=41,recruitNoticeName="신입 서버 개발자",contents=BODY)
        jobs,complete=b.kt(NEW["KT DS"],lambda u:dict(isSuccess=True,data=[dict(notice,company="KT Cloud"),notice]))
        self.assertEqual([x["_id"] for x in jobs],["41"])
        self.assertFalse(complete)
        self.assertEqual(run("KT DS",jobs,complete)["status"],"부분 확인")
        data=dict(resultCode="0000",header=dict(totalRecords=0),body=[
            dict(coCd="IC0",pbancBscNo=97,pbancNm="백엔드 신입"),dict(coCd="ET0",pbancBscNo=98,pbancNm="서버 개발 신입")])
        jobs,complete=b.shinsegae(NEW["신세계I&C"],lambda u:data)
        self.assertEqual([x["_id"] for x in jobs],["97"])
        self.assertFalse(complete)

    def test_group_card_counts_and_wrong_company(self):
        def card(n,name):
            return f'<li><div class="job-card-group"><div class="cmp-name">{name}</div><a href="/apply/announcement/detail/{n}">백엔드 신입</a></div></li>'
        page='전체(2)'+card(1,"롯데백화점")+card(2,"롯데이노베이트")
        with patch.object(b,"public",return_value=page):
            jobs,complete=b.lotte(NEW["롯데이노베이트"],None)
        self.assertTrue(complete)
        self.assertEqual([j["_id"] for j in jobs],["2"])
        with patch.object(b,"public",return_value="전체(9)"):
            with self.assertRaises(b.ListingError): b.lotte(NEW["롯데이노베이트"],None)

    def test_cj_jsonp_is_not_executed_or_attributed_to_other_companies(self):
        rows=[dict(COMPANY=co,ZZ_JO_NUM=str(i+1),ZZ_TITLE="서버 신입",TOTAL_COUNT="2") for i,co in enumerate(["E10","X99"])]
        with patch.object(b,"public",return_value="null("+json.dumps(rows)+")"):
            jobs,complete=b.listing(NEW["CJ올리브네트웍스"],None)
        self.assertTrue(complete)
        self.assertEqual(len(jobs),1)
        with patch.object(b,"public",return_value="callback([]);"):
            with self.assertRaises(b.ListingError): b.cj(NEW["CJ올리브네트웍스"],None)

    def test_bank_direct_detail_keeps_location_and_contract(self):
        offer=dict(recruitNoticeSn=3,recruitNoticeName="서버 개발자 신입",receiveStartDatetime="2098-01-01",receiveEndDatetime="2099-02-02")
        def get(url,*args,**kw):
            if url.endswith("/search"):
                self.assertEqual(kw["body"]["receiptFilterType"],"ONGOING")
                return dict(paging=dict(totalElements=1),list=[offer])
            return dict(contents=BODY+"<p>근무형태 : 인턴</p><p>근무지 : 서울</p>")
        jobs,complete=b.listing(NEW["카카오뱅크"],get)
        self.assertTrue(complete)
        r=run("카카오뱅크",jobs)
        self.assertEqual(r["candidates"][0][10],"인턴")
        self.assertIn("서울",r["candidates"][0][12])

    def test_no_generic_ssr_menu_and_no_duplicate_inventory(self):
        rows=[dict(id=1,name="백엔드 개발",experienceLevel="EXPERIENCED")]
        with patch.object(b,"public",return_value=json.dumps(dict(jobNoticeResponses=rows),separators=(",",":"))+'<a href="/detail/2">메뉴</a>'):
            jobs,complete=b.dunamu(NEW["두나무"],None)
        self.assertIs(jobs[0]["_entry"],False)
        self.assertFalse(complete)
        with patch.object(b,"public",return_value="<main>채용공고가 없습니다</main>"):
            with self.assertRaises(b.ListingError): b.dunamu(NEW["두나무"],None)

    def test_posco_filters_before_reading_and_rechecks_employer(self):
        notice = {"COMPANY_NAME":"포스코DX", "HR_AFTC_MRG_ADOP_NTIC_ID":20,
                  "HR_AFTC_MRG_ADOP_NTIC_SUJX":"신입 보안 엔지니어","HR_AFTC_MRG_ADOP_CLTA_TP_TP_NM":"신입사원"}
        def get(url):
            if "list?" in url:
                return dict(summary=[{"TOT_CNT":2}],recuList=[notice,dict(notice,COMPANY_NAME="포스코",HR_AFTC_MRG_ADOP_NTIC_ID=21)])
            return {"COMPANY_NAME":"포스코"}
        jobs,complete=b.listing(NEW["포스코DX"],lambda u,h:get(u))
        self.assertTrue(complete)
        self.assertEqual([j["_id"] for j in jobs],["20"])
        with self.assertRaises(b.ListingError): jobs[0]["_detail"]()

    def test_autoever_career_only_and_missing_links(self):
        role={"jobPositionCareer":{"careerType":"EXPERIENCED"}}
        item={"openingId":888,"title":"클라우드 엔지니어","openingJobPosition":{"openingJobPositions":[role]}}
        payload={"props":{"pageProps":{"dehydratedState":{"queries":[{"queryKey":["openings"],"state":{"status":"success","data":[item]}}]}}}}
        page='<script id="__NEXT_DATA__">'+json.dumps(payload)+'</script>'
        with patch.object(b,"public",return_value=page):
            jobs,complete=b.listing(NEW["현대오토에버"],Mock())
        self.assertIs(jobs[0]["_entry"],False)
        self.assertFalse(complete)
        with patch.object(b,"public",return_value=page+'<a href="/ko/o/888">공고</a>'):
            self.assertTrue(b.listing(NEW["현대오토에버"],Mock())[1])

    def test_technical_assistant_only_not_sales_or_general_office(self):
        self.assertFalse(b.technical_role(b.offer("SK AX",1,"총무 어시스턴트 신입","https://example.org")))
        self.assertTrue(b.technical_role(b.offer("SK AX",2,"백엔드 개발 어시스턴트 신입","https://example.org")))

    def test_unlisted_or_invalid_organization_does_not_get_saved(self):
        job=b.offer("다른 회사",1,"데이터 엔지니어 신입","https://careers.dunamu.com/detail/1",body=BODY)
        with patch.dict(b.BOARDS,{"두나무":lambda src,get:([job],True)}):
            with self.assertRaises(b.ListingError): b.listing(NEW["두나무"],None)



if __name__=="__main__": unittest.main()
