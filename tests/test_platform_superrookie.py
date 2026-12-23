"""Synthetic JobPosting fixtures; live Superookie response was HTTP 403."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch, Mock
from urllib.error import HTTPError

import deep_collector as deep
import platform_collector as pc
from platform_sources import sources, superrookie_id

ID = "abcdef0123456789abcdef01"
URL = "https://www.superookie.com/jobs/" + ID
SRC = next(s for s in sources() if s["key"] == "superrookie")

def page(**overrides):
    job = dict({"@type": "JobPosting"}, title="백엔드 엔지니어 인턴",
               hiringOrganization={"name": "테스트 기업", "address": "서울"},
               description="API 개발 및 서버 운영", employmentType="INTERN",
               jobLocation={"address": {"addressCountry": "KR", "streetAddress": "서울 강남구"}},
               validThrough="2099-01-01")
    job.update(overrides)
    p = pc.Page()
    p.feed('<script type="application/ld+json">' + json.dumps(job) + '</script>')
    return p

class SuperookieTests(unittest.TestCase):
    def test_append_keeps_recovery_indices(self):
        self.assertEqual([s["key"] for s in sources()[:11]], [
            "saramin","jobkorea","jasoseol","wanted","alio","work24",
            "incruit","jobkorea","saramin","kead","company"])
        self.assertEqual(sources()[11], SRC)
        self.assertFalse(SRC["official"])

    def test_id_and_listing(self):
        p = pc.Page()
        p.feed(f'<a href="/jobs/{ID}?utm_source=x">백엔드 인턴</a>'
               f'<a href="https://superookie.com/jobs/{ID.upper()}/">중복</a>'
               f'<a href="https://evil.example/jobs/{ID}">외부</a>'
               f'<a href="/jobs/{ID}/extra">다른 페이지</a>')
        self.assertEqual(pc.collect_links(SRC, SRC["urls"][0], p, ""), {URL:"백엔드 인턴"})
        for invalid in (URL+"/extra", URL.replace("https:", "http:"),
                        URL.replace("www.superookie.com","evil.example"),
                        "https://www.superookie.com/jobs/search?fake="+ID):
            self.assertFalse(superrookie_id(invalid))
            self.assertIsNone(pc.canonical_detail(SRC, invalid))

    def test_explicit_posting_fields(self):
        row, why = pc.classify_detail(SRC, URL, "", page())
        self.assertFalse(why)
        self.assertEqual(len(row),len(pc.HEAD))
        self.assertEqual((row[0],row[2],row[4],row[10],row[12],row[15]),
                         ("superrookie-"+ID,ID,"미확인","인턴","서울 강남구","미확인"))
        self.assertIn(URL,row[18])

    def test_reject_unverified_and_excluded(self):
        p=pc.Page(); p.feed("<h1>백엔드 개발자 인턴</h1><p>서울</p>")
        self.assertIsNone(pc.classify_detail(SRC, URL, "", p)[0])
        for kwargs in (
            {"description":""}, {"hiringOrganization":{}},
            {"title":"Frontend 인턴"}, {"validThrough":"2000-01-01"},
            {"title":"백엔드 개발자","employmentType":"FULL_TIME"},
            {"qualifications":"경력 3년 이상"},
            {"jobLocation":{"address":{"addressCountry":"KR","streetAddress":"부산 해운대구"}}},
        ):
            with self.subTest(kwargs=kwargs):
                self.assertIsNone(pc.classify_detail(SRC,URL,"",page(**kwargs))[0])
        row,_=pc.classify_detail(SRC,URL,"",page(jobLocation=None))
        self.assertEqual(row[12],"미확인")  # company address is not workplace

    def test_cross_collector_dedup_both_directions(self):
        new,_=pc.classify_detail(SRC,URL,"",page())
        old=["legacy","테스트 기업","", "이전 제목",""]+[""]*13+[
            "요일별 심층 Python | 슈퍼루키 | "+URL+"?utm_source=old"]
        old[15]="지원완료"
        self.assertTrue(pc.duplicate(old,new))
        self.assertTrue(deep.same_or_suspect(new,old))
        sheet=object.__new__(deep.DeepSheet)
        sheet.read=Mock(return_value=[pc.HEAD,new]);sheet.append_verified=Mock()
        self.assertFalse(sheet.save(old));sheet.append_verified.assert_not_called()
        self.assertEqual(old[15],"지원완료")

    def test_403_stops_without_browser_or_search(self):
        args=SimpleNamespace(max_queries=2,max_details=3,max_pages=2,browser=True)
        with patch.object(pc,"fetch_page",side_effect=HTTPError(SRC["urls"][0],403,"Forbidden",{},None)) as fetch, \
             patch.object(pc,"browser_links") as browser, patch.object(pc,"search_api") as search, \
             patch.dict(pc.os.environ,{"BRAVE_SEARCH_API_KEY":"test-only"}), patch.object(pc.time,"sleep"):
            items, errors, attempts, success=pc.discover(SRC,args)
        self.assertEqual((items,attempts,success),([],1,0))
        self.assertIn("HTTPError HTTP 403",errors)
        fetch.assert_called_once();browser.assert_not_called();search.assert_not_called()

if __name__=="__main__": unittest.main()
