# Job Collector

기업 채용 사이트와 채용 플랫폼에서 신입·인턴이 지원할 수 있는 IT 공고를 찾아 Google Sheets에 모으는 수집기입니다. GitHub Actions로 매일 실행하며, 마감이 가까운 공고는 원문을 다시 확인합니다.

## 자동 실행 일정

한국 시간(KST) 기준이며 실제 시작은 지연될 수 있습니다. 예약 실행은 저장소 변수가 `true`일 때만 시트에 씁니다.

| 시각 | 워크플로 | 확인 대상 | 예약 쓰기 변수 |
| --- | --- | --- | --- |
| 00:34 | [핵심 기업](.github/workflows/collect.yml) | [17개 기업](sources.json)의 공식 채용 페이지 | `ENABLE_WRITES` |
| 01:04 | [플랫폼·공공 IT](.github/workflows/platform-collect.yml) | 채용 플랫폼, 공공기관 | `PLATFORM_ENABLE_WRITES` |
| 02:14 | [교육·일경험](.github/workflows/training-collection.yml) | 부트캠프, 반도체 교육, 일경험, CJ Careers | 없음(JSON 보고서만 생성) |
| 03:34 | [요일별 심층 탐색](.github/workflows/deep-collect.yml) | 평일은 분야별 출처, 주말은 이번 주 미확인 출처 | `ENABLE_DEEP_WRITES` |
| 04:34 | [마감 재점검](.github/workflows/deadline-recheck.yml) | 모레까지 마감 예정인 기존 공고 | `ENABLE_DEADLINE_RECHECK` |

## 동작 방식

1. **목록 탐색**: 공개 API나 HTML에서 상세 링크를 찾습니다. JavaScript 렌더링이 필요한 페이지는 Playwright로 엽니다.
2. **지원 조건 확인**: 직무와 경력·학위 요건을 확인합니다. 핵심 기업 수집기는 비기술 직무와 석·박사 필수 공고를 제외합니다.
3. **중복 검사**: URL, 기업명, 직무명 등을 기존 공고와 비교합니다.
4. **저장과 검증**: 새 행을 추가한 뒤 다시 읽어 저장됐는지 확인합니다.

신규 0건이 항상 "공고 없음"은 아닙니다. 사이트에 접근하지 못했을 때도 0건이므로 [실행 결과](docs/OPERATIONS.md#실행-결과-읽기)의 검색 상태를 함께 확인하세요.

## 로컬에서 실행하기

Python 3.12 기준입니다. 아래 명령은 Google Sheets 인증 없이 실행되며 시트에 쓰지 않습니다.

```bash
python -m venv .venv
source .venv/bin/activate   # Windows PowerShell: .\.venv\Scripts\Activate.ps1

python -m pip install -r requirements.txt
python -m playwright install chromium
python -m unittest discover -s tests -v
python collector.py --source 당근 --browser --report report.json
```

`--source`에는 [sources.json](sources.json)의 기업명을 넣습니다. 여러 번 쓸 수 있고, 생략하면 전체를 조회합니다.

## 문서

- [Google Sheets 연결, 실행 결과 해석, 마감 처리](docs/OPERATIONS.md)
- [플랫폼·공공 채용 수집](PLATFORM.md)
- [교육·일경험 수집과 보고서 형식](training/README.md)
- [요일별 출처와 주말 재탐색](DEEP_DISCOVERY.md)
- [마감 판정과 기존 행 수정 조건](DEADLINE_RECHECK.md)
