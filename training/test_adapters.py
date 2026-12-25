import datetime as dt, unittest
from unittest.mock import patch
from training import collector
from training.cj_careers import collect_cj
from training.work24_programs import programs, it_programs

NOW = dt.datetime(2026, 12, 23, 15, 0, tzinfo=collector.KST)
SRC = {"id": "cj-careers", "kind": "career"}


def row(num, title, target="A", job="", end="2027.01.31", company="CJ올리브네트웍스", gubun="2", **more):
    return {"gubun": gubun, "zz_jo_num": num, "many_lng_zz_title": title, "zz_target_1": target, "job_cd_nm": job,
            "compnm": company, "zz_str_dt_str": "2026.12.22", "zz_end_dt_str": end, "zz_till_hire": "N",
            "location_cd_nm": "서울", **more}


def pages(*batches):
    total = sum(map(len, batches))
    def getter(number):
        batch = batches[number - 1] if number <= len(batches) else []
        return {"ds_newRecruitList": [{**r, "tot_cnt": total} for r in batch]}
    return getter


class CjTests(unittest.TestCase):
    def titles(self, *rows):
        return [s["text"].split(" / ")[0] for s in collect_cj(SRC, NOW, pages(list(rows)))["live_signals"]]

    def test_keeps_entry_level_technical_only(self):
        self.assertEqual(self.titles(
            row("J1", "[경력] 클라우드 보안 엔지니어", "B"),
            row("J2", "[계약] CJ ONE 멤버십 정산&운영 지원", job="사무보조"),
            row("J3", "클라우드 엔지니어 신입"),
            row("J4", "제품개발 신입", job="제품개발", company="CJ제일제당"),
            row("J5", "2027년 상반기 신입사원 모집", job="직군별")), ["클라우드 엔지니어 신입", "2027년 상반기 신입사원 모집"])

    def test_mixed_career_and_entry_is_kept(self):
        self.assertEqual(self.titles(row("J1", "백엔드 개발 신입/경력", "B", zz_target_2="A")), ["백엔드 개발 신입/경력"])

    def test_other_entry_lists_only_unfinished_non_technical(self):
        r = collect_cj(SRC, NOW, pages([row("J1", "사무지원", job="사무보조"), row("J2", "생산직 신입", end="2026.12.16"),
                                        row("J3", "창고관리 신입/경력", "E", job="생산관리")]))
        self.assertEqual([t.split(" / ")[0] for t in r["listing"]["other_entry"]], ["사무지원", "창고관리 신입/경력"])

    def test_paging_and_links(self):
        r = collect_cj(SRC, NOW, pages([row("8900", "AI Engineer", gubun="1")], [row("J2", "Data Engineer")]))
        self.assertEqual((r["coverage"], r["listing"]["read"]), ("complete", 2))
        self.assertTrue(r["live_signals"][0]["url"].endswith("/detail.fo?zz_jo_num=8900"))
        self.assertTrue(r["live_signals"][1]["url"].endswith("/bestDetail.fo?zz_jo_num=J2"))

    def test_incomplete_listing_is_a_gap(self):
        r = collect_cj(SRC, NOW, lambda n: {"ds_newRecruitList": [{**row("J1", "AI Engineer"), "tot_cnt": 5}]})
        self.assertEqual((r["coverage"], len(r["primary_gaps"])), ("partial", 1))

    def test_schema_change_is_an_error(self):
        r = collect_cj(SRC, NOW, lambda n: {"unexpected": []})
        self.assertEqual(r["primary_status"], "unverified")
        self.assertIn("KeyError", collector.summary([r]))
        self.assertEqual(collector.exit_code([r]), 1)

    def test_rolling_and_closed(self):
        r = collect_cj(SRC, NOW, pages([row("J1", "AI Engineer", end=None, zz_till_hire="Y"), row("J2", "Data Engineer", end="2026.12.01")]))
        self.assertEqual([(s["state"], s["end"]) for s in r["live_signals"]], [("open", None)])
        self.assertEqual(r["closed_signals"], 1)


class PortalTests(unittest.TestCase):
    # Card text as published on selectWkexPrgmList.do.
    CARD = ("인턴형 마감 D-3 (사참 11기) (서울플래닝) 미래내일 일경험 (제로인턴) - {t} 직무{j} 특화유형사회참여형 지역{r} "
            "모집인원1명 모집기간 26-12-21 ~ 26-12-26 사전직무교육 26-12-30 ~ 26-12-31 일경험기간 27-01-04 ~ 27-01-29 신청하기 ")

    def test_it_filter_ignores_work_arrangement(self):
        text = self.CARD.format(t="광고마케팅", j="광고·마케팅", r="서울") + self.CARD.format(t="백엔드", j="IT", r="서울") \
            + self.CARD.format(t="재택 데이터", j="IT", r="지역무관")
        self.assertEqual(len(programs(text)), 3)
        found = it_programs(text, NOW.date())
        self.assertEqual([p["region"] for p in found], ["서울", "지역무관"])
        self.assertEqual((found[0]["start"], found[0]["end"]), ("2026-12-21", "2026-12-26"))

    def test_expired_card_is_dropped(self):
        self.assertEqual(it_programs(self.CARD.format(t="백엔드", j="IT", r="서울"), dt.date(2026, 12, 27)), [])

    URL = "https://yw.work24.go.kr/d/a/selectWkexPrgmList.do"
    HTML = ("<div>총 1건 프로젝트형 마감 D-day 공유 찜 서버 개발 직무 &#8203;IT "
            "특화유형 \u200b해당없음 지역 \u200b서울 모집인원 &#x200b;2명 "
            "모집기간 26-12-21 ~ 26-12-26\u200b 신청하기</div>")

    def test_https_uses_configured_opener_without_socket_preflight(self):
        from io import BytesIO
        from email.message import Message
        response = BytesIO(self.HTML.encode())
        response.geturl = lambda: self.URL
        response.headers = Message()
        response.headers["Content-Type"] = "text/html; charset=UTF-8"
        src = {"id":"youth-work24", "kind":"experience", "urls":[self.URL],
               "check_connection":["yw.work24.go.kr"]}
        with patch("socket.create_connection", side_effect=PermissionError(13, "denied")) as tcp, \
             patch("urllib.request.urlopen", return_value=response) as request:
            r = collector.collect(src)
        tcp.assert_not_called()
        request.assert_called_once()
        self.assertEqual(r["primary_gaps"], [])
        self.assertEqual(r["pages"][0]["portal"]["parsed"], 1)

    def test_visible_html_and_hidden_spaces(self):
        found, meta = collector.read_programs(self.HTML, NOW)
        self.assertEqual(meta, {"total":1, "parsed":1, "active_it":1, "verified":True})
        self.assertEqual(found[0]["text"], "서버 개발 / 프로젝트형 / 서울 / 2명")
        self.assertEqual(found[0]["end"], "2026-12-26")

    def test_35_cards_without_it_is_not_parse_failure(self):
        doc = "총 35건" + (self.HTML.replace("총 1건", "").replace("IT", "경영·사무") * 35)
        result = collector.visit(self.URL, lambda url: doc)
        self.assertEqual(result["portal"], {"total":35, "parsed":35, "active_it":0, "verified":True})
        self.assertEqual(result["status"], "evidence")
        self.assertEqual(result["signals"], [])

    def test_unparsed_or_missing_cards_remain_gaps(self):
        for html in ["<p>모집기간 26-12-21 ~ 26-12-26 총 35건</p>", self.HTML.replace("총 1건","총 2건"), "총 0건", "<div>검색결과</div>"]:
            r = collector.collect({"id":"p","kind":"experience","urls":[self.URL]},lambda u:html)
            self.assertEqual(r["primary_gaps"], [self.URL])
            self.assertIn("목록 미확인",collector.summary([r]))

    def test_operator_signal_survives_unavailable_listing_and_healthy_homepage(self):
        from urllib.error import HTTPError
        home="https://yw.work24.go.kr/main.do"
        org="https://example.org/program"
        def getter(url):
            if url==self.URL:
                raise HTTPError(url,503,"unavailable",None,None)
            return "<p>개발 프로젝트 모집 2027-01-01 ~ 2027-01-10</p>"
        src={"id":"youth-work24","kind":"experience","urls":[self.URL,home,org],
             "url_roles":{org:"operator_fallback"}}
        result=collector.collect(src,getter)
        self.assertEqual(result["primary_status"],"unverified")
        self.assertEqual(result["primary_gaps"],[self.URL])
        self.assertTrue(any(s["url"]==org and s["role"]=="operator_fallback" for s in result["live_signals"]))
        self.assertIn("목록 미확인",collector.summary([result]))
        self.assertIn("503",collector.summary([result]))

    def test_partial_cards_never_report_zero_it(self):
        src={"id":"youth-work24","kind":"experience","urls":[self.URL]}
        result=collector.collect(src,lambda u:self.HTML.replace("총 1건", "총 35건").replace("IT","기타"))
        self.assertNotIn("IT 0건",collector.summary([result]))
        self.assertIn("목록 미확인",collector.summary([result]))

    def test_explicit_empty(self):
        page = collector.visit(self.URL, lambda u:"<div>총 0 건 검색 결과가 존재하지 않습니다.</div>")
        self.assertEqual(page["status"], "evidence")
        self.assertEqual(page["portal"]["parsed"], 0)

    def test_browser_recovers_only_if_cards_read(self):
        page = collector.visit(self.URL, lambda u:"<p>모집기간 26-12-21 ~ 26-12-26 총 1건</p>",lambda u:self.HTML)
        self.assertEqual((page["method"], page["portal"]["parsed"]), ("browser",1))

    def test_http_denial_is_preserved(self):
        from urllib.error import HTTPError
        def denied(url):
            raise HTTPError(url,403,"denied",None,None)
        page=collector.visit(self.URL,denied,lambda url:self.fail("must not render"))
        self.assertEqual((page["status"], page["http_status"]), ("access_error",403))


if __name__ == "__main__":
    unittest.main()
