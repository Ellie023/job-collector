import unittest
from eligibility import check

class Eligibility(unittest.TestCase):
    def test_accepted(self):
        for t in ("신입 정규직", "2027년 2월 졸업예정자", "2027년 2월 이전 졸업 예정자", "2026년 8월 이후 졸업(예정)자",
                  "2026년 8월 또는 2027년 2월 졸업예정자", "2026년 8월, 2027년 2월 졸업자", "'27년 2월 졸업예정자", "2027.02 졸업예정자",
                  "기졸업자 및 2027년 2월 졸업예정자", "2024년 1월 ~ 2027년 8월 졸업(예정)자", "2027년 졸업예정자",
                  "4년제 대학 졸업(예정)자", "기졸업자 우대", "대학교 졸업자 및 졸업예정자만 지원 가능", "학사/석사 이상 학위 소지자",
                  "신입 또는 경력 3년 이상", "신입/경력 3년 이상", "경력 3년 이상 우대", "2027년 1월 입사 가능한 졸업자",
                  "자격요건 신입 우대사항 석사 학위 이상 경력 3년 이상", "<h3>우대사항</h3><ul><li>석사 학위 이상</li><li>경력 3년 이상</li></ul>"):
            with self.subTest(t): self.assertEqual(check("백엔드 개발자(신입)", t), ("", ""))
    def test_rejected(self):
        for t in ("석사 학위 이상", "석사 학위 소지자", "석·박사 졸업(예정)자", "Master's degree required", "경력 3년 필수", "3년 이상의 백엔드 개발 경력",
                  "신입 지원 불가", "2026년 8월 이전 졸업자만 지원", "2026년 8월까지 졸업한 자", "기졸업자만 지원 가능", "졸업예정자 지원 불가", "2027년 8월 이후 졸업예정자",
                  "<h3>우대사항</h3><li>AWS</li><h3>자격요건</h3><li>석사 이상</li>"):
            with self.subTest(t): self.assertEqual(check("백엔드 개발자(신입)", t)[0], "제외")
    def test_unclear(self):
        for t in ("2026년 8월 졸업자", "2027년 8월 졸업예정자", "신입 정규직 경력 3년 필수"):
            with self.subTest(t): self.assertEqual(check("백엔드 개발자", t)[0], "검토")

if __name__ == "__main__": unittest.main()
