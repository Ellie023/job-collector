import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import collector as c
import deep_collector as d
import platform_collector as pc
import eligibility as e
from eligibility import check
from test_platform_collector import posting, source, URL

class Eligibility(unittest.TestCase):
    def test_accepted(self):
        for t in ("신입 정규직", "2027년 2월 졸업예정자", "2027년 2월 이전 졸업 예정자", "2026년 8월 이후 졸업(예정)자",
                  "2026년 8월 또는 2027년 2월 졸업예정자", "2026년 8월, 2027년 2월 졸업자", "'27년 2월 졸업예정자", "2027.02 졸업예정자",
                  "기졸업자 및 2027년 2월 졸업예정자", "2024년 1월 ~ 2027년 8월 졸업(예정)자", "2027년 졸업예정자",
                  "4년제 대학 졸업(예정)자", "기졸업자 우대", "대학교 졸업자 및 졸업예정자만 지원 가능", "학사/석사 이상 학위 소지자",
                  "신입 또는 경력 3년 이상", "신입/경력 3년 이상", "경력 3년 이상 우대", "졸업예정자는 2026년 12월까지 입사 가능해야 함", "10년 이상 근속 졸업 축하금",
                  "2026년 졸업앨범 서비스 개발", "졸업(예정)일이 2027년 2월 28일 이전인 자", "2027년 1월 입사 가능한 졸업자",
                  "자격요건 신입 우대사항 석사 학위 이상 경력 3년 이상", "<h3>우대사항</h3><ul><li>석사 학위 이상</li><li>경력 3년 이상</li></ul>"):
            with self.subTest(t): self.assertEqual(check("백엔드 개발자(신입)", t), ("", ""))
    def test_rejected(self):
        for t in ("석사 학위 이상", "석사 학위 소지자", "석·박사 졸업(예정)자", "Master's degree required", "경력 3년 필수", "3년 이상의 백엔드 개발 경력",
                  "신입 지원 불가", "2026년 8월 이전 졸업자만 지원", "2026년 8월까지 졸업한 자", "기졸업자만 지원 가능", "졸업예정자 지원 불가", "2025년 2월 ~ 2026년 8월 졸업자", "2027년 8월 이후 졸업예정자",
                  "<h3>우대사항</h3><li>AWS</li><h3>자격요건</h3><li>석사 이상</li>"):
            with self.subTest(t): self.assertEqual(check("백엔드 개발자(신입)", t)[0], "제외")
    def test_unclear(self):
        for t in ("2026년 8월 졸업자", "2027년 8월 졸업예정자", "신입 정규직 경력 3년 필수", "2027년 졸업생은 제외"):
            with self.subTest(t): self.assertEqual(check("백엔드 개발자", t)[0], "검토")

    def test_english_experience(self):
        for t in ("5+ years of experience required", "Minimum 3 years of professional experience", "At least 2 years of backend experience", "- 2-4 years of experience in Java"):
            with self.subTest(t):
                self.assertEqual(check("Backend Engineer", t)[0], "제외")
                self.assertEqual(check("Backend Engineer Intern", t)[0], "검토")
        for t in ("0-2 years of experience", "0 - 2 years of experience required", "Up to 2 years of experience is required", "New grad or 3+ years of experience", "Our team has 10 years of experience in search",
                  "Preferred qualifications\n3+ years of experience", "3+ years of experience preferred", "Experience with Java 17+ required", "Must relocate within 2 years"):
            with self.subTest(t): self.assertEqual(check("Backend Engineer", t), ("", ""))

    def test_english_required_section_context(self):
        for text in ("Required Qualifications\nExperience: 3 years of backend development",
                     "<h3>Minimum qualifications</h3><li>Experience: 3 years of backend development</li>",
                     "Basic Qualifications\nExperience: 2-4 years building APIs",
                     "Preferred qualifications\nExperience: 3 years\nRequired qualifications\nExperience: 2 years"):
            with self.subTest(text=text):
                self.assertEqual(check("Backend Engineer", text)[0], "제외")
                self.assertEqual(check("Backend Engineer, New Grad", text)[0], "검토")
        for text in ("Required Qualifications\nExperience: 0-2 years of backend development",
                     "Required Qualifications\nExperience: up to 2 years",
                     "Required Qualifications\nJava\nPreferred Qualifications\nExperience: 3 years",
                     "Required Qualifications\nJava\nResponsibilities\nOur team has 3 years of experience",
                     "신입 지원 가능\nRequired Qualifications\nJava\nAbout the company\nOur team has 10 years of experience building systems.",
                     "Required Qualifications\nJava\nOur team has 10+ years of experience"):
            with self.subTest(text=text):
                self.assertEqual(check("Backend Engineer", text), ("", ""))

    def test_new_grad_in_description_conflicts_with_required_experience(self):
        text = "신입 지원 가능\nRequired Qualifications\nExperience: 3 years of backend development"
        self.assertEqual(check("백엔드 엔지니어", text)[0], "검토")

class Region(unittest.TestCase):
    def test_policy(self):
        for args, kind in ((("서울 강남구", "A사"), ""), (("", "A사"), ""), (("부산 해운대구; 경기 성남시", "A사"), ""), (("화성시", "A사", "small"), ""), (("경기 광주시", "A사"), ""),
                           (("대전 유성구", "A사", "large"), ""), (("대전 유성구", "A사", "small"), "제외"), (("대전 유성구", "A사"), "검토"), (("전국", "A사"), "검토"),
                           (("울산", "현대오토에버"), ""), (("제주", "카카오"), ""), (("제주", "Kakao Corp."), "")):
            with self.subTest(args): self.assertEqual(e.region_check(*args)[0], kind)
    def test_explicit_region_overrides_ambiguous_locality(self):
        for location, expected in (("부산 서구 송도", "제외"), ("부산 서구 송도, Korea", "제외"),
                                   ("인천 연수구 송도", ""), ("경기 광주시", ""),
                                   ("부산 서구 송도; 서울 구로구", ""), ("부산 서구 송도, 인천 연수구", ""),
                                   ("부산 서구 송도 / 재택", ""), ("부산 서구 송도 재택 근무 불가", "제외"),
                                   ("수원 재택근무 불가", "")):
            with self.subTest(location=location):
                self.assertEqual(e.region_check(location, "A사", "small")[0], expected)
    def test_company_size(self):
        for text, size in (("기업형태 중소기업, 주식회사 업종", "small"), ("기업구분 중견기업", "large"), ("기업규모: 1000대기업", "large"), ("기업형태 주식회사", ""),
                           ("대기업 고객사 프로젝트", ""), ("기업형태 전체 대기업 중견기업 중소기업", ""), ("기업형태 대기업 추천 기업형태 중소기업", ""), ("", "")):
            with self.subTest(text): self.assertEqual(e.company_size(text), size)
    def test_company_size_requires_immediate_field_value(self):
        for text in ("기업규모 미확인 우대사항 대기업 근무 경험",
                     "기업형태 알 수 없음 추천 채용 중견기업",
                     "기업형태 미공개 대기업 고객사",
                     "기업형태 대기업 중소기업",
                     "기업규모 대기업 계열사",
                     "채용사 기업규모 미확인 고객사 기업규모 대기업",
                     "고객사의 기업규모: 중견기업",
                     "협력사 정보: 회사 규모 대기업",
                     "기업규모 대기업 (상장) / 중소기업",
                     "기업규모 중소기업(상장), 대기업",
                     "기업규모 대기업(중소기업)"):
            with self.subTest(text=text):
                self.assertEqual(e.company_size(text), "")
        self.assertEqual(e.company_size("기업형태:\n중견기업\n우대사항 대기업 경험"), "large")
        self.assertEqual(e.company_size("기업규모 중견기업 (상장)"), "large")
        self.assertEqual(e.company_size("고객사 기업규모 대기업 채용사 기업규모 중소기업"), "small")
        self.assertEqual(e.company_size("기업규모 중소기업 고객사 기업규모 대기업"), "small")
        self.assertEqual(e.company_size("기업규모 중소기업(대기업 계열사)"), "small")
    def test_places(self):
        def place(**a): return {"address": a}
        self.assertEqual(e.job_places({"jobLocation": place(addressCountry={"name": "KR"}, addressRegion="서울")}), ["서울"])
        self.assertEqual(e.job_places({"jobLocation": [place(addressCountry="KR", streetAddress="부산 해운대구 1"), place(streetAddress="서울 중구 1"), place(addressCountry="US", addressRegion="CA"), place(addressLocality="Tokyo")]}), ["부산 해운대구 1", "서울 중구 1"])
    def test_employment(self):
        for value, kind in (("FULL_TIME", "정규직"), (["FULL_TIME"], "정규직"), (["FULL_TIME", "CONTRACTOR"], "계약직"), ("INTERN", "인턴"), ("OTHER", ""), (None, "")):
            self.assertEqual(e.employment_kind(value), kind)
    def test_explicit_fixed_term_overrides_full_time(self):
        for text in ("This is a 12-month fixed-term position.", "This is a temporary role.",
                     "Employment is for a fixed term of 12 months.", "고용형태: 기간제",
                     "Employment period: 12 months.", "계약기간: 1년", "근무기간: 12개월"):
            with self.subTest(text=text):
                self.assertEqual(e.employment_kind("FULL_TIME", text), "계약직")
                self.assertEqual(e.employment_kind("INTERN", text), "인턴")
        for text in ("Build temporary test environments.", "This is not a fixed-term position.",
                     "Preferred Qualifications\nPrior experience in a temporary role.",
                     "Experience in a fixed-term position is helpful.",
                     "Probation period: 3 months.", "Project duration: 12 months."):
            self.assertEqual(e.employment_kind("FULL_TIME", text), "정규직", text)

OK, NO, ASK = "신입 백엔드 서버 개발", "신입 백엔드 서버 개발<br>2026년 8월 이전 졸업자만 지원", "신입 백엔드 서버 개발<br>2026년 8월 졸업자"

class Collectors(unittest.TestCase):
    """Every collector saves only the eligible posting and holds the doubtful one."""
    def sheet(self):
        s = Mock(); s.read.return_value = [c.HEAD]; s.save.return_value = True
        return s
    def expect(self, run):
        for text, saved, held in ((OK, 1, 0), (NO, 0, 0), (ASK, 0, 1)):
            with self.subTest(text):
                s = self.sheet(); run(text, s)
                self.assertEqual((s.save.call_count, s.hold.call_count), (saved, held))
    def test_core(self):
        src = {"company": "당근", "url": "https://careers.daangn.com/jobs/", "detail": "/jobs/role/"}
        def run(text, s):
            home, page = c.HTML(), c.HTML()
            home.links = [("https://careers.daangn.com/jobs/role/1", "Backend Engineer 인턴")]
            page.feed('<h1>Backend Engineer 인턴</h1><script type="application/ld+json">'+json.dumps({"@type": "JobPosting", "title": "Backend Engineer 인턴", "description": text})+"</script>")
            with patch.object(c, "fetch", side_effect=[home, page]), patch.object(c.time, "sleep"):
                c.collect(src, SimpleNamespace(browser=False, max_pages=1), s)
        self.expect(run)
    def test_deep(self):
        src = next(x for x in json.loads((d.ROOT/"deep_sources.json").read_text()) if x["company"] == "몰로코")
        def run(text, s):
            item = ("https://job-boards.greenhouse.io/moloco/jobs/1", "Software Engineer Intern", dict(text=text.replace("<br>", "\n"), location="Seoul", company="몰로코"))
            with patch.object(d, "source_listing", return_value=([item], True, [], True)):
                d.collect_source(src, SimpleNamespace(max_details=10), s)
        self.expect(run)
    def test_platform(self):
        def run(text, s):
            page = posting(description=text); page.final_url = URL; s.save.return_value = "saved"; s.known.return_value = (set(), set())
            with patch("platform_collector.fetch_page", return_value=(page, "")), patch("platform_collector.time.sleep"):
                pc.run_source(source("원티드"), SimpleNamespace(detail_url=[URL], max_details=2), s, {}, lambda: None, [])
        self.expect(run)
    def test_platform_region_and_size_regressions(self):
        for body, region, saved, held in (
            ("기업형태 중소기업", "부산 서구 송도", 0, 0),
            ("기업규모 미확인 우대사항 대기업 근무 경험", "부산 해운대구", 0, 1),
            ("기업형태 대기업", "부산 해운대구", 1, 0),
            ("채용사 기업규모 미확인 고객사 기업규모 대기업", "부산 해운대구", 0, 1),
            ("기업규모 대기업 (상장) / 중소기업", "부산 해운대구", 0, 1),
        ):
            with self.subTest(body=body, region=region):
                page = posting(body=body, jobLocation={"address":{"addressCountry":"KR","addressRegion":region}})
                page.final_url = URL
                s = self.sheet(); s.save.return_value = "saved"
                with patch.object(pc, "fetch_page", return_value=(page, "")), patch.object(pc.time, "sleep"):
                    pc.run_source(source("원티드"), SimpleNamespace(detail_url=[URL], max_details=2), s, {}, lambda:None, [])
                self.assertEqual((s.save.call_count, s.hold.call_count), (saved, held))
    def test_platform_street_address_and_designated_alias(self):
        for name, body, address, saved, held in (
            ("테스트기업", "기업규모 중소기업", {"streetAddress":"대전 유성구 대학로"}, 0, 0),
            ("테스트기업", "기업규모 미확인", {"streetAddress":"대전 유성구 대학로"}, 0, 1),
            ("테스트기업", "기업규모 중견기업", {"streetAddress":"대전 유성구 대학로"}, 1, 0),
            ("테스트기업", "기업규모 중소기업", {"streetAddress":"서울 강남구"}, 1, 0),
            ("테스트기업", "기업규모 중소기업", {"addressRegion":"한국","streetAddress":"부산 서구 송도"}, 0, 0),
            ("Kakao Corp.", "기업규모 미확인", {"addressRegion":"제주"}, 1, 0),
        ):
            with self.subTest(name=name, body=body, address=address):
                page=posting(company=name, body=body, jobLocation={"address":{"addressCountry":{"name":"KR"}, **address}})
                page.final_url=URL
                s=self.sheet(); s.save.return_value="saved"
                with patch.object(pc,"fetch_page",return_value=(page,"")), patch.object(pc.time,"sleep"):
                    pc.run_source(source("원티드"),SimpleNamespace(detail_url=[URL],max_details=2),s,{},lambda:None,[])
                self.assertEqual((s.save.call_count,s.hold.call_count),(saved,held))
                if saved: self.assertEqual(s.save.call_args.args[0][12], next(iter(address.values())))
                if held: self.assertEqual(s.hold.call_args.args[0][12], next(iter(address.values())))

    def test_deep_regional_abbreviation_uses_common_policy(self):
        src=next(x for x in json.loads((d.ROOT/"deep_sources.json").read_text()) if x["company"]=="슈퍼루키")
        for location in ("충남 천안시", "충청남도 천안시", "경북 포항시", "천안시"):
            for size,saved,held in (("중소기업",0,0),("미확인",0,1),("중견기업",1,0)):
                with self.subTest(location=location,size=size):
                    item=("https://www.superookie.com/jobs/abcdef0123456789abcdef01","백엔드 개발자 신입",
                          dict(text="신입 백엔드 서버 개발. 기업규모 "+size,location=location,company="테스트기업",employment="FULL_TIME"))
                    s=self.sheet()
                    with patch.object(d,"source_listing",return_value=([item],True,[],True)):
                        result=d.collect_source(src,SimpleNamespace(max_details=10),s)
                    self.assertEqual((s.save.call_count,s.hold.call_count),(saved,held))
                    self.assertFalse(result["store_error"])
        self.assertEqual(d.location_text("근무지: 충남 천안시"),"충남 천안시")
        self.assertEqual(d.location_text("근무지역: 충남 천안시"),"충남 천안시")
        self.assertEqual(d.location_of({"jobLocation":{"address":{"addressCountry":"KR","streetAddress":"대전 유성구"}}}),"대전 유성구 한국")

    def test_company_introduction_is_not_applicant_experience(self):
        text="신입 지원 가능\nRequired Qualifications\nJava\nAbout the company\nOur team has 10 years of experience building systems."
        for description,saved,held in (
            (text,1,0),
            ("신입 지원 가능\nRequired Qualifications\nExperience: 3 years of backend development",0,1),
        ):
            with self.subTest(description=description):
                page=posting(title="백엔드 엔지니어",body="기업규모 중견기업",description=description,
                             jobLocation={"address":{"addressCountry":"KR","addressRegion":"부산 해운대구"}})
                page.final_url=URL
                s=self.sheet(); s.save.return_value="saved"
                with patch.object(pc,"fetch_page",return_value=(page,"")), patch.object(pc.time,"sleep"):
                    pc.run_source(source("원티드"),SimpleNamespace(detail_url=[URL],max_details=2),s,{},lambda:None,[])
                self.assertEqual((s.save.call_count,s.hold.call_count),(saved,held))

    def test_collectors_label_explicit_fixed_term_not_regular(self):
        text = "Backend API development. This is a 12-month fixed-term position."
        url = "https://careers.daangn.com/jobs/role/1"
        title = "백엔드 개발자 신입"
        page = c.HTML()
        page.feed('<script type="application/ld+json">'+json.dumps({"@type":"JobPosting","title":title,"description":text,"employmentType":"FULL_TIME"})+"</script>")
        core = c.classify({"company":"당근","url":"https://careers.daangn.com/jobs/"}, url, title, page)
        platform,_ = pc.classify_detail(source("원티드"),URL,"",posting(title=title,description=text))
        src = next(x for x in json.loads((d.ROOT/"deep_sources.json").read_text()) if x["company"]=="몰로코")
        deep,_ = d.row_for(src,"https://job-boards.greenhouse.io/moloco/jobs/1",title,text,location="서울",company="몰로코",employment="FULL_TIME")
        for row in (core,platform,deep):
            self.assertIsNotNone(row)
            self.assertEqual(row[10],"계약직")

    def test_required_english_experience_waits_for_review(self):
        text = "Required Qualifications\nExperience: 3 years of backend development"
        title = "Backend Engineer Intern"
        src = {"company":"당근","url":"https://careers.daangn.com/jobs/","detail":"/jobs/role/"}
        item_url = "https://careers.daangn.com/jobs/role/1"
        home,page=c.HTML(),c.HTML()
        home.links=[(item_url,title)]
        page.feed('<script type="application/ld+json">'+json.dumps({"@type":"JobPosting","title":title,"description":text,"employmentType":"INTERN"})+"</script>")
        s=self.sheet()
        with patch.object(c,"fetch",side_effect=[home,page]),patch.object(c.time,"sleep"):
            c.collect(src,SimpleNamespace(browser=False,max_pages=1),s)
        self.assertEqual((s.save.call_count,s.hold.call_count),(0,1))
        page=posting(title=title,description=text,employmentType="INTERN");page.final_url=URL
        s=self.sheet();s.save.return_value="saved"
        with patch.object(pc,"fetch_page",return_value=(page,"")),patch.object(pc.time,"sleep"):
            pc.run_source(source("원티드"),SimpleNamespace(detail_url=[URL],max_details=2),s,{},lambda:None,[])
        self.assertEqual((s.save.call_count,s.hold.call_count),(0,1))
        src=next(x for x in json.loads((d.ROOT/"deep_sources.json").read_text()) if x["company"]=="몰로코")
        item=("https://job-boards.greenhouse.io/moloco/jobs/1",title,dict(text=text,location="Seoul",company="몰로코"))
        s=self.sheet()
        with patch.object(d,"source_listing",return_value=([item],True,[],True)):
            d.collect_source(src,SimpleNamespace(max_details=10),s)
        self.assertEqual((s.save.call_count,s.hold.call_count),(0,1))
    def test_hold_skips_known_postings(self):
        row = ["wanted-1", "A사", "1", "백엔드", "", "", "", "", "수시"]+[""]*9+["https://www.wanted.co.kr/wd/1"]
        for db, count in (([c.HEAD, row], 0), ([c.HEAD], 1)):
            s = c.Sheet.__new__(c.Sheet); tabs = {c.DB: db, c.HISTORY: []}
            s.read = lambda tab, rng: tabs[tab]; s._append_verified = lambda tab, rng, r: tabs[tab].append(r)
            s.hold(row, "x"); s.hold(row, "x")
            self.assertEqual(len(tabs[c.HISTORY]), count)

if __name__ == "__main__": unittest.main()
