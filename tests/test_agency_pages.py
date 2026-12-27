import unittest
import agency_pages as a
import platform_collector as pc
from platform_sources import sources


def source(name): return next(s for s in sources() if s["name"] == name)


def work24(occupation, experience="관계없음", people="1명 (장애인만 채용)", title="[장애인만 채용] 시험회사 IT인프라 지원 담당자 채용", size="중소기업"):
    return (f"고용24 로그인 채용정보 상세 링크 복사 이메일 전송 인쇄하기 채용정보 기업정보 시험 주식회사 {size} {title} 조회수 12 지원자격 경력 {experience} 학력 학력무관 근무조건 "
            f"모집요강 직무내용 서버와 AWS 인프라 운영 지원 더보기 접기 모집 인원,장애인 채용 인원,모집 직종,관련 직종,직종 키워드,경력,학력,자격 면허을(를) 제공하는 표 "
            f"모집 인원 1명 장애인 채용 인원 {people} 모집 직종 {occupation} 관련 직종 - 직종 키워드 - 경력 {experience} 학력 학력무관 자격 면허 관계없음 "
            "근무조건 고용 형태,임금 조건을(를) 제공하는 표 고용 형태 기간의 정함이 있는 근로계약 · 12개월 임금 조건 연봉 3,500만원 "
            "퇴직급여,근무 예정지,인근 전철역 근무 예정지 서울특별시 중구 시험로 1 105 지도 보기 접수 마감일 2099.01.31 (일) 24:00 고용24 입사지원 접수 방법 고용24 "
            f"채용공고 등록일시 2026.12.24 00:00:00 인증기관 기업정보 기업명 시험 주식회사 업종 제조업 기업규모 {size}")


def kead(fields, title="[서울본부] x"):
    return f"채용정보 {title} 도·광역시 서울특별시 시·군·구 중구 분류 대기업 마감일 2099-02-08 등록일 2026-12-10 {fields} 이전 게시물 - 다른 회사 채용"


def judge(name, body, label="[장애인만 채용] 시험회사 IT인프라...", h1=()):
    page = pc.Page(); page.body = [body]; page.h1 = list(h1)
    url = "https://www.work24.go.kr/wk/a/b/1500/empDetailAuthView.do?wantedAuthNo=K1" if "고용24" in name else "https://www.kead.or.kr/bbs/jobinfo/bbsView.do?bbsCnId=1"
    return pc.classify_detail(source(name), url, label, page)


class Work24(unittest.TestCase):
    def test_current_layout(self):
        row, why = judge("고용24(장애인 IT)", work24("IT 기술지원 전문가"))
        self.assertFalse(why)
        self.assertEqual((row[1], row[3], row[12], row[16]), ("시험 주식회사", "[장애인만 채용] 시험회사 IT인프라 지원 담당자 채용", "서울특별시 중구 시험로 1", "전용"))
        self.assertEqual(row[8], pc.deadline_serial("2099-02-01T00:00:00")[0])

    def test_occupation_decides_not_a_keyword(self):
        self.assertEqual(judge("고용24(장애인 IT)", work24("건물 청소원", title="삼성물산 AI센터 데이터센터 미화"))[1], "비기술 직종(고용24 분류)")
        for name in ("시스템 소프트웨어 개발자", "데이터베이스 운영·관리자", "웹 개발자(웹 엔지니어·웹 프로그래머)", "정보시스템 운영자"): self.assertTrue(a.IT_OCCUPATION.search(name), name)
        for name in ("보안 관제원", "건물 경비원", "전산 자료 입력원", "콜센터 상담원"): self.assertFalse(a.IT_OCCUPATION.search(name), name)

    def test_required_career_and_missing_disability_track(self):
        for value in ("경력 (최소 2년 이상)", "경력"): self.assertIsNone(judge("고용24(장애인 IT)", work24("IT 기술지원 전문가", value))[0], value)
        self.assertIsNotNone(judge("고용24(장애인 IT)", work24("IT 기술지원 전문가", people="1명 (장애인 병행채용)", title="IT인프라 담당자"))[0])
        self.assertEqual(judge("고용24(장애인 IT)", work24("IT 기술지원 전문가", people="", title="IT인프라 담당자"))[1], "장애인 전형 근거 부족")


class Kead(unittest.TestCase):
    NAME = "한국장애인고용공단"

    def test_branch_formats(self):
        one = a.kead(kead("[장애인만 채용] ○ 사업체명 : ㈜시험 ○ 근무지 : 경기도 성남시 ○ 모집직종(인원) : QA Assistant(2명) ○ 담당 업무 - 테스트 수행 ○ 고용형태 - 신입 : 계약 ○ 경력 : 무관(신입 지원 가능) ○ 급여 : 내규 ○ 필수 자격요건 - IT 기초지식"))
        self.assertEqual((one["company"], one["jd"], one["location"]), ("㈜시험", "QA Assistant(2명) - 테스트 수행", "경기도 성남시"))
        self.assertIn("경력 무관(신입 지원 가능)", one["qual"]); self.assertNotIn("내규", str(one))
        two = a.kead(kead("- 사업장명: 시험랩(서울 성동구 시험로 33, 3층) - 고용형태: 계약직 12개월 - 근무시간: 주 5일 - 직무: AI 품질운영 * 데이터 품질 관리 - 접수방법: 이메일"))
        self.assertEqual((two["company"], two["jd"]), ("시험랩", "AI 품질운영 * 데이터 품질 관리"))
        three = a.kead(kead("1.사업체명: 시험(주) 2.근무지 : 서울 구로구 3.직무 : 바리스타 (음료 제조) - 우대사항: 교육수료자 4.채용인원: 2명"))
        self.assertEqual((three["company"], three["jd"]), ("시험(주)", "바리스타 (음료 제조)"))
        self.assertEqual(a.kead(kead("첨부파일 참고")), {})

    def test_verdicts(self):
        def run(title, fields): return judge(self.NAME, kead(fields), title, [title])
        self.assertFalse(run("[경기지사]㈜시험 QA Assistant 채용", "○ 사업체명 : ㈜시험 ○ 담당 업무 - 테스트 수행 ○ 경력 : 무관(신입 지원 가능)")[1])
        row, why = run("[서울지역본부] 시험 응용SW개발자 모집", "○ 사업체명: 시험 ○ 모집직무 및 인원: SW 개발 4명 ○ 지원자격: 고졸 이상")
        self.assertIsNotNone(row); self.assertEqual(why, "신입 지원 가능 여부 미기재")  # reviewed by a person, not dropped
        self.assertIsNone(run("[서울지역본부] 시험 SW개발자 모집", "○ 사업체명: 시험 ○ 직무내용: SW 개발 ○ 경력 : 3년 이상")[0])
        self.assertIsNone(run("［서울동부지사］시험 데이터라벨러 채용", "ㅇ 사업체명: 시험 ㅇ 직무내용 - 이미지 라벨링 ㅇ 고용형태: 계약직")[0])


if __name__ == "__main__":
    unittest.main()
