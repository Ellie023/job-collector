import datetime as dt, unittest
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

    def test_blocked_host_is_reported_without_requests(self):
        original = collector.unreachable, collector.visit
        collector.unreachable = lambda url: True
        collector.visit = lambda *a: self.fail("no request after a dropped connection")
        try:
            r = collector.collect({"id": "p", "kind": "experience", "check_connection": ["example.com"], "urls": ["https://example.com/a"]})
        finally:
            collector.unreachable, collector.visit = original
        self.assertEqual(r["pages"][0]["status"], "blocked")
        self.assertIn("blocked", collector.summary([r]))


if __name__ == "__main__":
    unittest.main()
