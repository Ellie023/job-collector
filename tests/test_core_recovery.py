"""No credentials, live sheets, browsers or external traffic."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

import collector as c

SOURCES={s["company"]:s for s in json.loads((c.ROOT/"sources.json").read_text(encoding="utf-8"))}
ARGS=SimpleNamespace(browser=False,max_pages=2)
BOARD=SOURCES["당근"]
TITLE="서버 개발자 인턴"
DETAIL=f"<h1>{TITLE}</h1><p>정규직</p><p>지원자격 신입 가능</p>"+"담당업무 서버 운영 및 개발\n"*32

def html(markup):
    p=c.HTML(); p.feed(markup); return p

def board(total,*ids):
    count="" if total is None else f"<b>{total}</b>개의 공고가 열려있어요"
    return html(count+"".join(f'<a href="/jobs/role/{n}/">{TITLE}</a>' for n in ids))

def run(listing,sheet=None,detail=DETAIL,src=BOARD,args=ARGS):
    def fetch(url): return listing if url==src["url"] else html(detail)
    with patch.object(c,"fetch",side_effect=fetch),patch.object(c.time,"sleep"):
        return c.collect(src,args,sheet)

def fake():
    s=c.Sheet.__new__(c.Sheet); tabs={c.DB:[c.HEAD],c.HISTORY:[]}
    s.read=lambda tab,r:[list(x) for x in tabs[tab]]
    s._append_verified=Mock(side_effect=lambda tab,area,row:tabs[tab].append(list(row)))
    s.record=Mock()
    return s,tabs


class Decisions(unittest.TestCase):
    def test_replay_preserves_existing_row_and_application(self):
        s,tabs=fake()
        r=run(board(1,1234),s)
        self.assertEqual((r["found"],r["saved"],r["outcomes"][0]["result"]),(1,1,"saved"))
        tabs[c.DB][1][15]="지원완료"; s.kept={}
        before=list(tabs[c.DB][1])
        r=run(board(1,1234),s)
        self.assertEqual((r["found"],r["saved"],r["outcome_counts"]["duplicate"]),(1,0,1))
        self.assertEqual(tabs[c.DB],[c.HEAD,before])
        self.assertEqual(s._append_verified.call_count,1)
        self.assertIn("중복 1건",s.record.call_args[0][4])

    def test_possible_repost_and_dry_run_are_not_duplicates(self):
        s,tabs=fake()
        with patch.object(c.job_identity,"verdict",return_value="review"):
            r=run(board(1,5),s)
            self.assertEqual(r["outcome_counts"]["review"],1)
            self.assertEqual((len(tabs[c.DB]),len(tabs[c.HISTORY])),(1,1))
        r=run(board(1,5))
        self.assertEqual((r["outcome_counts"]["unchecked"],r["saved"]),(1,0))
        serial=json.dumps(c.public_result(r))
        for key in ("outcomes","/jobs/role/","candidates",TITLE):
            self.assertNotIn(key,serial)

    def test_ambiguous_append_stops_before_second_candidate(self):
        s,_=fake(); s._append_verified.side_effect=TimeoutError("secret-id")
        r=run(board(2,55,56),s)
        self.assertEqual(c.exit_code([r]),3)
        self.assertEqual((r["found"],r["saved"],r["outcome_counts"]["uncertain"]),(1,0,1))
        self.assertEqual((s._append_verified.call_count,r["details"]),(1,1))
        self.assertNotIn("secret-id",json.dumps(c.public_result(r)))

    def test_record_failure_does_not_erase_verified_evidence(self):
        s,_=fake(); s.record.side_effect=ValueError("private")
        r=run(board(1,1),s)
        self.assertEqual((c.exit_code([r]),r["saved"],r["found"]),(3,1,1))
        self.assertNotIn("private",r["reason"])

    def test_balance(self):
        s,_=fake()
        # Each decision comes from the existing identity check and private review path.
        with patch.object(c.job_identity,"verdict",side_effect=["","duplicate","review"]):
            r=run(board(3,11,12,13),s)
        self.assertEqual(r["saved"]+sum(r["outcome_counts"].values()),r["found"])
        self.assertEqual([a["result"] for a in r["outcomes"]],["saved","duplicate","review"])


class Coverage(unittest.TestCase):
    def test_count_requires_distinct_posting_ids_and_an_unfiltered_board(self):
        with patch.object(c,"browser_links",side_effect=AssertionError("not needed")):
            r=run(board(2,101,102,101),args=SimpleNamespace(browser=True,max_pages=1))
        self.assertEqual((r["status"],r["detail_links"]),("검색 성공",2))
        for case in (board(2,101),board(None,101),board(1,"abc"),board(2,"101?a=1","101?a=2")):
            self.assertNotEqual(run(case)["status"],"검색 성공")
        self.assertNotEqual(run(board(1,101),src={**BOARD,"url":BOARD["url"]+"?team=x"})["status"],"검색 성공")
        self.assertEqual(run(board(0))["status"],"접근 실패")

    def test_blank_detail_never_proves_complete_coverage(self):
        s=Mock()
        r=run(board(1,123),s,detail="<div>loading</div>")
        self.assertEqual((r["found"],r["status"]),(0,"부분 확인"))
        s.save.assert_not_called()

    def test_retry_is_bounded_and_for_timeouts_only(self):
        with patch.object(c.time,"sleep"),patch.object(c,"fetch_json",side_effect=[URLError(TimeoutError()),{}]) as get:
            self.assertEqual(c.listing_request("https://public.example",set()),{})
            self.assertEqual(get.call_count,2)
        for err,n in ((TimeoutError(),2),(HTTPError("x",403,"denied",{},None),1),(ValueError(),1)):
            with patch.object(c.time,"sleep"),patch.object(c,"fetch_json",side_effect=err) as get:
                with self.assertRaises(type(err)): c.listing_request("https://public.example",set())
                self.assertEqual(get.call_count,n)

    def test_query_links_do_not_collapse_to_board_number(self):
        for co,path in (("가비아","/recruit/view/?seq="),("삼성SDS","/hr/?no=")):
            src=SOURCES[co]
            pairs=c.links(src,[(path+"251",TITLE),(path+"252",TITLE),(path,TITLE),("https://example.org"+path+"99",TITLE)])
            self.assertEqual(len(pairs),2)
            self.assertEqual([c.classify(src,url,co+" "+t,html(DETAIL))[2] for url,t in pairs],["251","252"])


class BoardOnly(unittest.TestCase):
    def test_only_open_cards_enter_private_review_once_per_title(self):
        src=SOURCES["카페24"]
        def card(title,end):
            return f"<dt>{title}</dt><dd>모집기간 : {end}</dd><dd>업무내용 경력무관 지원하기</dd>"
        parser=c.Cafe24Board()
        parser.feed("<dl>"+card("백엔드 개발자","채용시까지")+card("클라우드 엔지니어","채용시까지")+
                    card("네트워크 엔지니어","마감")+card("마케팅","채용시까지")+"</dl>")
        s,tabs=fake()
        with patch.object(c,"fetch",return_value=parser):
            for _ in range(2): r=c.collect(src,ARGS,s)
        self.assertEqual((r["saved"],len(tabs[c.DB]),len(tabs[c.HISTORY])),(0,1,2))
        self.assertEqual((r["status"],len(r["review"])),("부분 확인",2))
        self.assertNotIn("백엔드",str(c.public_result(r)))
        self.assertNotIn("지원하기",str(tabs))

    def test_missing_board_is_not_an_empty_success(self):
        with patch.object(c,"fetch",return_value=c.Cafe24Board()):
            self.assertEqual(c.collect(SOURCES["카페24"],ARGS,None)["status"],"접근 실패")


class Traceability(unittest.TestCase):
    def test_actions_attempt_is_written_only_with_numeric_ids(self):
        for attempt, expected in (("2","; Actions 123/2"),("2?secret","")):
            s=c.Sheet.__new__(c.Sheet); s.id="mock"; s.api=Mock(); s.append_verified=Mock()
            s.read=Mock(side_effect=[[[BOARD["company"]]],[[BOARD["company"],"","","검색 성공",0,1]]])
            with patch.dict(c.os.environ,GITHUB_ACTIONS="true",GITHUB_RUN_ID="123",GITHUB_RUN_ATTEMPT=attempt):
                s.record(BOARD["company"],"검색 성공",1,2,"summary",0)
            row=s.append_verified.call_args.args[2]
            self.assertEqual((row[4],row[8]),("summary","Python 신규 저장·검증 0건"+expected))

    def test_complete_board_with_title_but_no_description_stays_partial(self):
        s,_=fake()
        r=run(board(1,12),s,detail=f"<h1>{TITLE}</h1>")
        self.assertEqual((r["status"],r["saved"]),("부분 확인",0))
        s._append_verified.assert_not_called()

    def test_safe_http_status(self):
        exc=HTTPError("https://example.org/private",403,"secret",{},None)
        self.assertEqual(c.db_error(exc),"HTTPError HTTP 403")

    def test_main_stops_before_next_company_on_db_failure(self):
        failed=dict(company=BOARD["company"],status="부분 확인",reason="DB 이력 오류",store_error=True)
        with patch.object(c,"collect",return_value=failed) as collect,patch.object(c,"Sheet"), \
             patch.object(c.Path,"write_text"),patch("builtins.print"),patch("sys.argv",["collector.py","--write"]):
            self.assertEqual(c.main(),3)
        self.assertEqual(collect.call_count,1)
