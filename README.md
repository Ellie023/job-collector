# Job Collector

신입·인턴이 지원할 수 있는 IT 공고를 매일 모아 Google Sheets에 저장합니다. 저장 전에 중복을 걸러내고, 마감이 임박한 공고는 원문을 다시 확인합니다.

## 자동 수집 일정

| 매일 (KST) | 워크플로 | 대상 | 시트 쓰기 변수 |
| --- | --- | --- | --- |
| 00:34 | [핵심 기업](.github/workflows/collect.yml) | [기업 25곳과 SK Careers](sources.json) | `ENABLE_WRITES` |
| 01:04 | [플랫폼·공공 IT](.github/workflows/platform-collect.yml) | 채용 플랫폼·공공기관의 일반 및 장애인 IT 공고 | `PLATFORM_ENABLE_WRITES` |
| 02:14 | [교육·일경험](.github/workflows/training-collection.yml) | 부트캠프·반도체 교육·일경험·CJ Careers | [보고서만 생성](https://github.com/Ellie023/job-collector/blob/training-report/latest.md) |
| 03:34 | [요일별 심층 탐색](.github/workflows/deep-collect.yml) | 평일은 분야별 탐색, 주말은 이번 주 미확인 출처 재탐색 | `ENABLE_DEEP_WRITES` |
| 04:34 | [마감 재점검](.github/workflows/deadline-recheck.yml) | 모레까지 마감 예정인 기존 공고 | `ENABLE_DEADLINE_RECHECK` |

GitHub Actions 예약 실행은 해당 저장소 변수가 `true`일 때만 시트에 씁니다. **신규 0건**이면 [검색 상태](docs/OPERATIONS.md#실행-결과-읽기)도 확인하세요. 접근 실패나 부분 확인일 수 있습니다.

## 로컬 실행

Python 3.12에서 당근 공고를 조회하는 예시입니다. Google Sheets 인증 없이 실행하며 결과는 `report.json`에만 저장합니다.

```bash
python -m venv .venv
source .venv/bin/activate   # Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
python collector.py --source 당근 --browser --report report.json
```

`--source`에는 [sources.json](sources.json)의 `company` 값을 지정합니다. 여러 곳을 지정할 때는 옵션을 반복하고, 전체를 조회할 때는 생략하세요.

## 상세 문서

[시트 연결과 운영](docs/OPERATIONS.md) · [플랫폼·공공 IT](PLATFORM.md) · [교육·일경험](training/README.md) · [요일별 탐색](DEEP_DISCOVERY.md) · [마감 재점검](DEADLINE_RECHECK.md)
