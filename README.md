# Job Collector

기업 채용 사이트와 채용 플랫폼에서 신입·인턴 지원 가능성이 있는 IT 공고를 찾아 Google Sheets에 모읍니다. 마감이 가까운 공고는 원문을 다시 확인합니다. 교육·일경험 모집 정보는 채용 DB와 분리해 JSON 보고서로 제공합니다.

**신규 공고가 0건일 때는 검색 상태도 함께 확인하세요.** 목록을 끝까지 확인한 경우와 사이트에 접근하지 못한 경우 모두 저장 건수가 0일 수 있습니다.

## 자동 실행 일정

아래는 GitHub Actions에 설정한 한국 시간(KST)입니다. 실제 시작 시각은 지연될 수 있습니다. 마지막 열은 예약 실행에서 쓰기를 허용하는 저장소 변수이며, 값은 `true`로 설정합니다.

| 시각 | 워크플로 | 확인 대상 | 예약 쓰기 변수 |
| --- | --- | --- | --- |
| 00:30 | [핵심 기업](.github/workflows/collect.yml) | [17개 기업](sources.json)의 공식 채용 목록과 상세 공고 | `ENABLE_WRITES` |
| 01:00 | [플랫폼·공공 IT](.github/workflows/platform-collect.yml) | 일반 채용 플랫폼, 공공기관, 장애인 채용·우대 공고 | `PLATFORM_ENABLE_WRITES` |
| 04:10 | [교육·일경험](.github/workflows/training-collection.yml) | 부트캠프, 반도체 교육, 일경험, CJ Careers | JSON 보고서만 생성 |
| 05:30 | [요일별 심층 탐색](.github/workflows/deep-collect.yml) | 평일에는 분야별 출처, 주말에는 이번 주 미확인 출처 | `ENABLE_DEEP_WRITES` |
| 06:30 | [마감 재점검](.github/workflows/deadline-recheck.yml) | 오늘부터 모레까지 마감 예정인 기존 공고 | `ENABLE_DEADLINE_RECHECK` |

마감 재점검은 변수가 꺼져 있으면 예약 실행 자체를 건너뜁니다. 수동 실행에서는 각 워크플로의 `write` 입력으로 저장 여부를 선택합니다. 위 표는 코드에 정의된 일정이며 현재 저장소 변수의 설정값은 표시하지 않습니다.

## 공고를 저장하는 과정

1. **목록 탐색** — 출처별로 공개 API나 HTML에서 상세 링크를 찾습니다. JavaScript 렌더링이 필요한 페이지는 Playwright와 Chromium으로 확인합니다.
2. **지원 조건 확인** — 직무와 경력·학위 요건을 확인합니다. 핵심 기업 수집기는 비기술 직무와 석·박사 필수 공고를 제외하고, 상세 본문을 읽지 못한 후보는 검토 대상으로 남깁니다.
3. **중복 검사** — 기존 공고와 URL, 기업명, 직무명 등을 비교합니다. 플랫폼 수집기는 공고번호와 외부 링크도 확인합니다. 같은 회사에서 서로 다른 팀이 같은 직무명으로 채용하는 경우에는 별도 검토가 필요합니다.
4. **신규 행 추가와 검증** — Google Sheets에 새 행을 추가한 뒤 응답에 포함된 범위를 다시 읽어 저장 결과를 확인합니다. 핵심 기업 수집기는 추가 요청이 시간 초과되면 즉시 재시도하지 않습니다. 서버에서 이미 저장했을 수 있기 때문입니다.

### 기존 공고의 마감 처리

마감 재점검은 기존 행을 수정할 수 있습니다. 공식 공고에서 마감 상태가 명시됐거나 시간대가 분명한 공식 마감 시각이 지난 경우에만 마감으로 판정합니다. 날짜만 알려진 공고에 임의로 자정을 적용하지 않습니다.

수정 범위는 H·I·J·R·S열로 제한하며 대상 셀에 수식이 있으면 쓰기를 거부합니다. 별도 프로그램이 동시에 같은 시트에 쓰면 중복 검사와 행 추가 사이에 다른 변경이 들어올 수 있으므로 실행 시간이 겹치지 않게 설정하세요.

## 로컬에서 실행하기

Python 3.12 기준입니다. 아래 예시는 Google Sheets 인증 정보 없이 실행할 수 있으며 DB에 쓰지 않습니다.

```bash
python -m venv .venv
# Windows PowerShell에서는 .\.venv\Scripts\Activate.ps1 실행
# macOS 또는 Linux에서는 source .venv/bin/activate 실행

python -m pip install -r requirements.txt
python -m playwright install chromium
python -m unittest discover -s tests -v
python collector.py --source 당근 --browser --report report.json
```

`--source`에는 [sources.json](sources.json)의 기업명을 정확히 입력합니다. 여러 기업을 선택하려면 옵션을 반복하고, 전체를 조회하려면 생략합니다. 상세 후보가 필요하면 로컬에서만 `--show-candidates`를 추가하세요.

## Google Sheets 연결

기존 시트 구조를 전제로 합니다. 빈 스프레드시트에 연결하기 전에 [collector.py](collector.py)의 탭 이름과 헤더 검사를 확인하세요. 주요 탭은 `전체 채용 공고 DB`(A:S), `검색 커버리지`(A:H), `검색 실패 이력`(A:I)입니다.

1. Google Cloud에서 Sheets API를 활성화하고 서비스 계정을 만듭니다. 대상 스프레드시트만 서비스 계정 이메일에 편집자로 공유합니다.
2. GitHub의 **Settings → Secrets and variables → Actions → Secrets**에 서비스 계정 JSON 원문을 `GOOGLE_SERVICE_ACCOUNT_JSON`, 스프레드시트 ID를 `SPREADSHEET_ID`로 등록합니다. 플랫폼 쓰기에는 복구 보고서 암호화용 `REPORT_ENCRYPTION_KEY`도 필요합니다.
3. **Actions → Core company job collection → Run workflow**에서 `source`를 `당근`으로 지정하고 `write`를 끈 채 실행합니다. 실행 결과의 `collection-report`에서 `report.json`을 확인합니다.
4. 실제 저장을 시험할 때만 `write`를 켭니다. 시트의 신규 행과 재조회 결과를 대조한 뒤 **Variables**에서 필요한 예약 쓰기 변수를 켭니다.

서비스 계정 키, 시트 원본, 지원 상태, 개인 정보가 포함된 보고서는 저장소나 공개 로그에 올리지 마세요.

## 실행 결과 읽기

핵심 기업·요일별 심층 탐색·마감 재점검은 종료 코드 `2`를 Actions 경고로 처리합니다. **워크플로가 초록색이어도 일부 출처가 빠질 수 있습니다.**

| 종료 코드 | 의미 | 확인할 내용 |
| --- | --- | --- |
| `0` | 정상 완료 | 검색 건수와 저장 건수를 구분해 확인 |
| `2` | 부분 확인 | 경고와 보고서에서 접근 실패, 상세 조회 누락, 탐색 범위 확인 |
| `3` | 실행 실패 | DB 인증·헤더·쓰기 오류 또는 확인 가능한 결과가 없었는지 점검 |

예를 들어 핵심 기업 로그에서 `links`는 찾은 상세 링크 수, `details`는 상세 확인 수, `saved`는 저장 건수입니다. `links`가 0이고 상태가 `접근 실패`라면 해당 기업의 채용 여부는 미확인입니다.

플랫폼은 출처별 실행과 마지막 `verify` 작업을 함께 확인합니다. 교육·일경험은 그룹별 JSON 보고서를, 마감 재점검은 Actions 실행 요약을 확인합니다.

## 상세 문서

- [플랫폼·공공 및 장애인 채용 수집](PLATFORM.md)
- [교육·일경험 수집과 보고서 형식](training/README.md)
- [요일별 출처와 주말 재탐색](DEEP_DISCOVERY.md)
- [마감 판정과 기존 행 수정 조건](DEADLINE_RECHECK.md)
