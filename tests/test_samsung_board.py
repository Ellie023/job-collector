import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import collector as c
import deep_collector as d
import samsung_board as sb

CORE = next(s for s in json.loads((c.ROOT/"sources.json").read_text()) if s["company"] == "삼성SDS")
DEEP = {s["company"]: s for s in json.loads((d.ROOT/"deep_sources.json").read_text())}
ARGS = SimpleNamespace(max_details=100, max_pages=3, browser=False)


def card(number, company, title, career, end="2099.03.17"):
    return f'''<li><div><button type="button" class="btnShare" data-value="{number}"><i>공유</i></button>
    <a href="/#none"  data-value="{number}"><p class="company">  {company}</p><h3 class="title">{title} </h3>
    <p class="info"><span>
        {career}
    </span><span class="period">
        2099.03.10 ~ {end}
    </span></p></a><div class="flagWrap"><span class="flag blue">D-7</span><span class="flag grey">SW개발</span><span class="flag grey">인프라 &amp; 보안</span></div></div></li>'''


def board(*cards, total=None, pages=1):
    return f'<input type="hidden"  class="divCnt" data-value="{len(cards) if total is None else total}"  data-max="{pages}">' + "".join(cards)


NEW = card("23,055", "삼성전자 DS부문", "2099년 상반기 3급 신입사원 채용", "신입")
OLD = card("23,056", "삼성전자 DX부문", "경력사원 채용", "경력")
SHOP = card("23,057", "삼성전자판매", "신입사원 채용", "신입")
SDS = card("23,058", "삼성SDS", "2099년 상반기 3급 신입사원 채용", "신입")


class SamsungBoardTests(unittest.TestCase):
    def test_parse_and_affiliates(self):
        rows, complete = sb.openings(lambda u, f: board(NEW, OLD, SHOP, SDS), "삼성전자")
        self.assertTrue(complete); self.assertEqual([r["number"] for r in rows], ["23055", "23056"])
        r = rows[0]
        self.assertEqual((r["url"], r["career"], r["posted"], r["deadline"], r["roles"]),
                         ("https://www.samsungcareers.com/hr/?no=23055", "신입", "2099-03-10", "2099-03-17", ["SW개발", "인프라 & 보안"]))
        self.assertEqual([sb.experienced_only(x) for x in rows], [False, True])

    def test_pages_and_missing_records(self):
        pages = {"1": board(NEW, total=2, pages=2), "2": board(SDS, total=2, pages=2)}
        rows, complete = sb.openings(lambda u, f: pages[f.split("currentPageNo=")[1][0]], "삼성SDS")
        self.assertTrue(complete); self.assertEqual(len(rows), 1)
        self.assertFalse(sb.openings(lambda u, f: board(NEW, total=5), "삼성SDS")[1])
        with self.assertRaises(sb.BoardError): sb.openings(lambda u, f: '{"code":500}', "삼성SDS")

    def test_core_holds_new_graduate_posting(self):
        with patch.object(c, "post_form", return_value=board(NEW, SDS)), patch.object(c, "note_posting") as note:
            sheet = Mock(); r = c.collect(CORE, ARGS, sheet)
        self.assertEqual((r["status"], r["saved"], len(r["review"])), ("검색 성공", 0, 1))
        sheet.save.assert_not_called(); self.assertIn("2099-03-17", note.call_args.args[4])

    def test_core_empty_list_is_success_but_unread_list_is_not(self):
        with patch.object(c, "post_form", return_value=board(NEW)): self.assertEqual(c.collect(CORE, ARGS, None)["status"], "검색 성공")
        for bad in (dict(return_value="<html></html>"), dict(side_effect=TimeoutError())):
            with patch.object(c, "post_form", **bad): self.assertEqual(c.collect(CORE, ARGS, None)["status"], "접근 실패")

    def test_weekday_holds_without_saving(self):
        sheet = Mock(); sheet.read.return_value = [[]]
        with patch.object(d, "read_http", return_value=(board(NEW, OLD, SDS), "x")):
            r = d.collect_source(DEEP["삼성전자"], ARGS, sheet)
            self.assertEqual(d.collect_source(DEEP["삼성전기"], ARGS)["status"], "검색 성공")
        self.assertEqual((r["status"], r["found"]), ("검색 성공", 0)); sheet.save.assert_not_called()
        self.assertEqual([x.args[0][2] for x in sheet.hold.call_args_list], ["23055"])


if __name__ == "__main__":
    unittest.main()
