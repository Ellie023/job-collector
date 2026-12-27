# Job Collector

기업 채용 사이트와 채용 플랫폼에서 신입·인턴이 지원할 수 있는 IT 공고를 찾아 Google Sheets에 모으는 수집기입니다. GitHub Actions로 매일 실행하며, 마감이 가까운 공고는 원문을 다시 확인합니다.

## 자동 실행 일정

한국 시간(KST) 기준이며 실제 시작은 지연될 수 있습니다. 예약 실행은 저장소 변수가 `true`일 때만 시트에 씁니다.

| 시각 | 워크플로 | 확인 대상 | 예약 쓰기 변수 |
| --- | --- | --- | --- |
| 00:34 | [핵심 기업](.github/workflows/collect.yml) | [공식 채용 출처 26곳](sources.json) (기업 25곳 + SK Careers) | `ENABLE_WRITES` |
| 01:04 | [플랫폼·공공 IT](.github/workflows/platform-collect.yml) | 채용 플랫폼, 공공기관 | `PLATFORM_ENABLE_WRITES` |
| 02:14 | [교육·일경험](.github/workflows/training-collection.yml) | 부트캠프, 반도체 교육, 일경험, CJ Careers | 없음(JSON 보고서만 생성) |
| 03:34 | [요일별 심층 탐색](.github/workflows/deep-collect.yml) | 평일은 분야별 출처, 주말은 이번 주 미확인 출처 | `ENABLE_DEEP_WRITES` |
| 04:34 | [마감 재점검](.github/workflows/deadline-recheck.yml) | 모레까지 마감 예정인 기존 공고 | `ENABLE_DEADLINE_RECHECK` |

## 매일 확인하는 채용 출처

기존 17곳에 아래 9개 출처를 추가했습니다. **핵심 기업** 워크플로가 매일 함께 조회합니다.

| 구분 | 대상 |
| --- | --- |
| 신규 기업 | 포스코DX, 롯데이노베이트, 신세계I&C, KT DS |
| 요일별 심층 탐색에서 이동 | 현대오토에버, CJ올리브네트웍스, 두나무, 카카오뱅크 |
| 그룹 공통 채용 | SK Careers에 올라온 SK AX, SK텔레콤, SK하이닉스 등 계열사의 IT 직무 |

SK 공고는 `SK그룹`으로 조회하고 실제 채용 법인명으로 저장합니다. SK Careers에 게시되지 않은 계열사 자체 공고는 별도 수집하지 않습니다. 다른 그룹 채용판에서는 지정한 기업 공고만 선별합니다.

목록 전체나 상세 본문을 확인하지 못하면 **부분 확인**으로 보고합니다. 추가 출처는 기존 시트 행을 옮기지 않고 `검색 실패 이력`과 Actions 보고서에 실행 결과를 남깁니다. 시트 기록은 위 표의 쓰기 조건을 따릅니다.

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

추가한 9개 출처만 저장 없이 확인하려면:

```bash
python collector.py --browser --report daily-check.json \
  --source 포스코DX --source 롯데이노베이트 --source '신세계I&C' --source 'KT DS' \
  --source 현대오토에버 --source CJ올리브네트웍스 --source 두나무 \
  --source 카카오뱅크 --source SK그룹
```

## 문서

- [Google Sheets 연결, 실행 결과 해석, 마감 처리](docs/OPERATIONS.md)
- [플랫폼·공공 채용 수집](PLATFORM.md)
- [교육·일경험 수집과 보고서 형식](training/README.md)
- [요일별 출처와 주말 재탐색](DEEP_DISCOVERY.md)
- [마감 판정과 기존 행 수정 조건](DEADLINE_RECHECK.md)
