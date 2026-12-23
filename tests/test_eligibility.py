import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import collector as c
import deep_collector as d
import platform_collector as pc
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
    def test_hold_skips_known_postings(self):
        row = ["wanted-1", "A사", "1", "백엔드", "", "", "", "", "수시"]+[""]*9+["https://www.wanted.co.kr/wd/1"]
        for db, count in (([c.HEAD, row], 0), ([c.HEAD], 1)):
            s = c.Sheet.__new__(c.Sheet); tabs = {c.DB: db, c.HISTORY: []}
            s.read = lambda tab, rng: tabs[tab]; s.append_verified = lambda tab, rng, r: tabs[tab].append(r)
            s.hold(row, "x"); s.hold(row, "x")
            self.assertEqual(len(tabs[c.HISTORY]), count)

if __name__ == "__main__": unittest.main()
