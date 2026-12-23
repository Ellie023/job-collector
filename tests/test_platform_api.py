import os, unittest
from types import SimpleNamespace
from unittest.mock import patch
from platform_api import saramin_page,work24_page,discover_api,ProviderError
from platform_collector import Page,classify_detail,sources
from collector import deadline_serial

def source(name):return next(s for s in sources() if s["name"]==name)
class ApprovedApiTests(unittest.TestCase):
    def test_saramin_schema(self):
        self.assertEqual(saramin_page({"jobs":{"total":"1","job":[{"active":1}]}}),([{"active":1}],1))
        with self.assertRaises(ProviderError):saramin_page({"result":{"code":2}})
    def test_work24_schema(self):
        entries,total=work24_page(b"<wantedRoot><total>1</total><wanted><title>test</title></wanted></wantedRoot>")
        self.assertEqual(total,1);self.assertEqual(entries[0].findtext("title"),"test")
        with self.assertRaises(ProviderError):work24_page(b"<error/>")
    def test_missing_key(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertIsNone(discover_api(source("사람인"),SimpleNamespace()))
    def test_mobile_metadata(self):
        page=Page();page.feed('<meta name="title" content="[테스트기업] 백엔드 신입 채용(D-5) - 사람인"><meta name="description" content="테스트기업, 백엔드 신입 채용, 경력:신입, 학력:대졸, 마감일:2099-12-28"><h1>채용정보</h1><h1>백엔드 신입 채용</h1><p>주요 채용 정보 근무형태 정규직 경력 신입 학력 대졸 마감일 D-5 지역 서울 근무일시 09:00 접수기간 및 문의처 시작일 2099.12.20 마감일 2099.12.28 23:59 접수방법</p>')
        row,reason=classify_detail(source("사람인"),"https://m.saramin.co.kr/job-search/view?rec_idx=1","",page)
        self.assertFalse(reason);self.assertEqual(row[1],"테스트기업");self.assertEqual(row[8],deadline_serial("2099-12-28T23:59")[0]);self.assertEqual(row[12],"서울")
        self.assertIsNone(classify_detail(source("사람인(장애인 IT)"),"https://m.saramin.co.kr/job-search/view?rec_idx=1","장애인",page)[0])
if __name__=="__main__":unittest.main()
