# 플랫폼·공공 IT / 장애인 IT 수집 파일럿

기존 core 수집기, 원본 DB A:S, 지원 상태와 수식은 유지한다. 플랫폼 수집기는 별도 CLI로 실행하며 기존 Sheets 인증 secret 두 개를 그대로 사용한다. 원본 후보 행을 수정/삭제하지 않는다. 신규 행만 Sheets API append(INSERT_ROWS) 후 응답 범위 재조회, 출처별 이력 저장 및 최종 DB 재조회. 기존 공고번호 및 외부 URL(S열)을 비교해 중복을 억제한다. 같은 공고의 서로 다른 직렬, 다른 플랫폼의 제목 불일치 및 기업 정보가 부족한 후보는 검토 대상으로 남긴다. 기간·채용 형태·신입 가능 여부가 모호하면 값을 추정하지 않는다.

- 일반 5개 출처: 사람인, 잡코리아, 자소설닷컴, 원티드, 잡알리오
- 장애인 별도 6개 출처: 고용24, 인크루트(장애인 우대 필터), 잡코리아, 사람인(검색어), 한국장애인고용공단, 핵심 기업 공식 페이지
- 고용24는 사이트에 공개된 장애인 병행/전용 검색 필드를 이용하되 실제 필터 적용 여부는 검증 필요. KEAD는 공개 게시판 검색어와 공개 상세 ID, 원티드는 공개 HTML/일반 브라우저 렌더링을 사용. 접근 차단은 우회하지 않음.
- 공개 상세의 JobPosting JSON-LD 및 텍스트를 확인한다. 채용 사이트가 SPA/차단/이미지/첨부파일인 경우 미확인으로 분리한다. 아직 전수 순회·모든 검색 필터 검증·마감순 우선 스캔·다직렬 분리·기업 규모별 전국 필터·일반 어시스턴트 예외의 완전 구현은 아님. 특히 잡알리오 기관명/직렬 추출과 자소설닷컴 다직무는 실제 HTML 확보 후 추가 검증 필요. 신규 후보가 없더라도 검색 이력을 저장하고 전체 탐색을 확인하지 않은 회차는 종료코드 2(부분 확인). 실제 접수/제출 성공을 주장하지 않는다.
- 선택적 허가된 외부 검색 API: Actions secret `BRAVE_SEARCH_API_KEY`가 있으면 공식 도메인 한정 검색으로 보완. 미설정이면 해당 보완 검색은 실행하지 않는다. 차단 상태를 자동 극복하거나 검색 스니펫만으로 저장하지 않는다.
- 복구: report의 pending rows를 다음 회차 이전 artifact에서 받아 실제 상세 재확인/중복 검사 후 처리. API 응답 불확실 시 원본 재조회만 하고 무조건 append 재시도하지 않는다.
- core와 플랫폼 workflow는 동일 concurrency group을 사용. ChatGPT 예약 작업과의 분산 락은 아니다. 여러 시스템의 동시에 동일 후보 저장은 여전히 경쟁 가능. 검증 후 단계적 전환을 권장한다.

## 실행
```bash
python -m unittest discover -s tests -v
python platform_collector.py --source 원티드 --browser --max-queries 3 --report platform-report.json
python platform_collector.py --source 원티드 --detail-url https://www.wanted.co.kr/wd/403302 --report pilot.json
# 실제 적합 공고만 사용자 DB에 추가: 환경변수는 전용 secret으로 전달한다.
python platform_collector.py --source 원티드 --detail-url https://www.wanted.co.kr/wd/403302 --write --report pilot-write.json
```
GitHub Actions: Platform and public IT job collection. 예약은 06:30 KST, 처음에는 별도 변수 `PLATFORM_ENABLE_WRITES`를 설정하지 않는다(예약 dry-run). 수동 write는 사용자가 선택한 경우만. 검증 완료 전 기존 예약 작업과 core workflow를 중지/변경하지 않는다. 별도 일회성 파일럿 workflow는 검증 후 개발 브랜치에서도 제거했다. 실행 기록은 아래 링크에 남아 있다.

## 2026-12-23 파일럿 결과 (운영 전환 불가)
- 기존 6개 + 새 단위 테스트 11개 통과 (로컬 및 첫 Actions).
- 로컬에서 11개 출처의 제한된 첫 목록 요청을 시험. 원티드는 링크 20개 확보 및 실제 신규 직무 1개 상세 추출. 사람인 일반/장애인 검색은 각각 링크 40개 확보, 표본 상세 기업/직무 식별 실패. 장애인고용공단은 링크 10개 확보, 표본 상세는 기술 직무 근거 부족. 잡코리아 일반/장애인, 자소설닷컴, 잡알리오, 인크루트 장애인 목록 HTTP 오류; 고용24 및 기업 공식 장애인 목록 링크 미확보. 전체 검색 미검증.
- 원티드 403642 (위브솔루션즈): 로컬 Python 목록→상세 추출 후 독립 Sheets 커넥터로 실제 추가, 19개 필드 재조회 및 기존 66개 행의 값/수식 비교 통과. 이 결과는 Python 서비스 계정 쓰기 검증과 구분한다.
- 첫 Actions 파일럿 [실행](https://github.com/Ellie023/job-collector/actions/runs/51183263086)은 원티드 상세 HTTP 오류로 쓰기 단계 미실행. 별도 저장 검증 [두 번째 실행](https://github.com/Ellie023/job-collector/actions/runs/51227345778)은 성공. 로컬에서 확인한 공개 상세 공고(문토 403302)를 기존 서비스 계정으로 실제 append, 재조회, 재실행 중복 차단, 검색 이력 append·재조회까지 검증. 원본 DB는 66→68건(커넥터 1건 + Actions 1건), 기존 66개 행의 값/수식 비교 일치. 러너 직접 HTTP 상세 접근은 원티드 403, 인크루트 200, 한국장애인고용공단 200. 전체 자동 탐색 성공과는 구분한다.
- 기존 자동화는 중지하지 않으며 이 브랜치는 검증을 위한 초안이다.
