# 핵심 기업 채용 수집기 (초기 파일럿)

Python / GitHub Actions로 채용 페이지 탐색과 Google Sheets 저장을 분리한다.
기존 ChatGPT의 브리핑/정오 재점검은 별도 유지한다.

## 현재 제공 범위
- 17곳 출발 URL과 상세 링크 패턴, 출처별 탐색 및 JSON 보고서, 공식 HTML과 선택적 Playwright 렌더링.
- 실제로 검증된 범위: 메가존클라우드 공식 첫 페이지 상세 링크, 당근 공식 목록의 링크 추출. 나머지 URL/패턴 및 페이지네이션은 설정 초안으로, 기업별 실서비스 검증과 조정이 필요하다. 삼성SDS·LG CNS·카페24·스마일샤크 등은 외부/그룹 채용 시스템으로 이동하는 경우 별도 어댑터가 필요할 수 있다. 사이트별 필터 전체 순회, 외부 검색 API 대체, 전체 공고 수 비교는 아직 구현하지 않았다.
- 네이버·네이버클라우드·카카오·라인플러스·쿠팡·우아한형제들·토스는 `deadline_sources.py`의 공개 목록 API를 먼저 쓰고, API가 실패하면 HTML 링크 탐색으로 돌아간다. 목록이 밝힌 전체 건수를 모두 받고 오류가 없을 때만 `검색 성공`이다. 토스·카카오는 목록에 든 공고 본문을 쓰고, 나머지는 상세 페이지에서 업무·자격 항목이 확인될 때만 본문으로 인정한다. 상세 본문을 읽지 못했거나 석사 이상 또는 동등 경험을 요구하는 후보는 DB에 추가하지 않고 검토 대기로 남긴다. 석·박사 필수는 제외한다.
- 비기술 직무는 어시스턴트·계약직도 DB와 검토 대기에 넣지 않고 `비기술 제외` 건수만 남긴다. 마케팅·영업·사업기획 위주의 직무(개발·엔지니어·운영 등이 함께 있으면 유지)도 같다. IT·IDC·테스트 어시스턴트는 기술 직무로 보고, 회사명 속 `클라우드`는 기술 근거로 치지 않는다.
- HTML에서 공고 링크를 하나도 못 읽으면 `접근 실패`로 기록한다. 공고가 없다는 뜻이 아니다.
- 부분 확인인 회차는 성공으로 바꾸지 않고 종료코드 2로 남긴다. GitHub Actions에서는 2를 경고로, 3(DB·실행 오류 또는 전 출처 접근 실패)을 실패로 표시한다. 초록색이어도 경고와 JSON artifact에서 실제 검색/저장 건수를 확인한다.
- 상세 URL/직무명 기준의 잠정 후보만 추가하며 기존 공고 행, 지원 상태, 참조 수식은 수정하지 않는다. 동일 회사·직무명 후보는 중복 가능성 때문에 추가하지 않는 보수적 방식이다. 같은 제목의 다른 팀은 report를 통해 별도 확인해야 한다. 기존 공고 변경/마감 처리는 아직 자동화하지 않으며 정오 브리핑이 담당한다. 신입 및 고용형태는 자동 확정하지 않고, 상세 검토는 ChatGPT/사용자에게 넘긴다.
- 미확인 마감을 자정으로 추정하지 않는다. 날짜만 있으면 시각 미공개, 상시 모집은 수시.
- DB 쓰기 시 매 후보 직전에 A:S를 읽고 중복 검사 후 Google Sheets append를 호출하여 결과 범위를 재조회한다. 성공 반환을 받은 행만 검증 건수에 포함. append가 타임아웃되면 재시도하지 않고 다음 회차 원본을 재확인한다. 커버리지는 해당 기업 행만 업데이트하고 이력을 추가한다. 다른 자동화까지 포함한 분산 락은 아니므로 동시 쓰기 시 중복 경합 가능성이 있다. 전환 후 기존 오전 핵심 기업 자동화는 일시정지해야 한다.

## 로컬 실행 (기본은 DB에 쓰지 않음)
```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
python -m unittest discover -s tests -v
python collector.py --source 메가존클라우드 --report report.json
python collector.py --source 당근 --browser --report report.json
```

## 실제 배포: GitHub + Google Sheets API
1. GitHub에 `job-collector` 저장소를 만들고 (비공개 권장, 공개 시 로그·비밀정보 보호 필요) 압축을 풀어 루트 내용 전체(숨겨진 .github 포함)를 push한다.
2. Google Cloud Console에서 전용 프로젝트의 Google Sheets API를 활성화하고, 전용 서비스 계정을 만든다.
   - 가능하면 장기 키 대신 Workload Identity Federation을 사용하는 것이 권장된다. 현재 파일럿은 서비스 계정 JSON 방식이며, 키 발급이 허용된 계정에서만 이 단계를 사용한다.
   - 서비스 계정의 **이메일 주소만** 기존 'IT 취업 통합 관리' 공유 설정에 편집자로 추가한다. Google Cloud 프로젝트의 광범위한 역할이나 Drive 전체 공유는 필요 없다.
   - JSON 키는 저장소/채팅에 올리지 않는다. 이미 노출된 키는 폐기한다.
3. GitHub 저장소 Settings → Secrets and variables → Actions에 설정한다.
   - Secret `GOOGLE_SERVICE_ACCOUNT_JSON`: 서비스 계정 JSON 원문
   - Secret `SPREADSHEET_ID`: 기존 DB의 스프레드시트 ID
   - Variable `ENABLE_WRITES`: 최초 `false` (또는 미설정)
4. Actions → Core company job collection → Run workflow.
   - source = 메가존클라우드, write = false (dry-run). 부분 확인 종료코드는 발생할 수 있다. artifact의 report.json 확인.
   - 실제 Google Sheets 쓰기 파일럿은 write = true. DB 원본에서 신규 후보와 검색 이력, 재조회 건수 확인. 기존 데이터를 삭제하지 않는다.
   - 인증/쓰기 및 사이트별 실패 경로가 검증되기 전에는 ENABLE_WRITES를 true로 변경하지 않는다.
5. 기존 핵심 기업 자동화를 일시정지하여 중복 쓰기를 방지한 뒤 ENABLE_WRITES=true로 설정한다. 오전 5시 30분 KST에 실행(예약 실행은 지연 가능). 기존 브리핑과 다른 역할 자동화는 자동 변경하지 않는다.
6. 실제 검색 결과/리포트에 따라 기업별 링크 패턴·페이지네이션·자격 파싱을 보완하고 완전성 검증을 추가한다. 이 버전은 부분 실행을 정직하게 표시하는 파일럿으로, 17곳 전체 완전 탐색이 확립된 운영 버전이 아니다.

## 데이터 보호
서비스 계정 권한은 DB 한 파일만 공유한다. GitHub Actions concurrency는 이 저장소 안 실행만 직렬화한다. 키/DB ID/기존 지원 상태/사용자 정보는 출력하지 않는다. DB API 예외는 유형과 HTTP 상태만 기록한다. DB 원본 헤더가 바뀌면 쓰기 중단. 실제 공고 JD와 링크만 repo artifact에 담으며 사용자의 DB 내용은 artifact에 저장하지 않는다.

## 참고
- GitHub Actions: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax
- Sheets append: https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/append
