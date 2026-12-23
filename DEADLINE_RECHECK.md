# IT deadline recheck

Independent deadline audit scheduled at 11:30 KST, ahead of the noon ChatGPT recheck. Existing ChatGPT schedules remain untouched.
Default execution is **read only**. On main, scheduled execution is disabled until
repository variable ENABLE_DEADLINE_RECHECK=true; manual dispatch defaults to read only.
Do not enable parallel production writers before verifying results.

`python -m unittest -v test_deadline_recheck`
`python deadline_recheck.py` (requires existing Sheets secrets)
`python deadline_recheck.py --write` (explicit production mode)

- Read DB, morning history and coverage; revisit KST D+0..D+2 rows.
- Verify matching structured official JobPosting for configured employer hosts.
  Unknown official hosts, changed posting titles, JS-only pages, HTTP errors,
  date-only deadlines and timezone-unknown timestamps never imply closure.
  Explicit scoped status or elapsed official timestamp with timezone only.
- Only H/I/J/R/S may be updated; formula targets are refused. Read before and
  after; first found, application status and other formula cells are untouched.
  Sheets does not support compare-and-swap across independent external writers.
- Each of the eight platforms and JOB ALIO is searched independently. The
  bounded public-list fallback is partial. For date-specific search, configure
  the optional BRAVE_SEARCH_API_KEY repository secret; no search API key is
  embedded. Failed/partial/missing morning core sources are revisited separately.
  Platform data is auxiliary, never official closure evidence.
- New candidates require explicit technical role, junior/intern wording,
  employment and Korean location evidence. Unknown eligibility remains for
  further review; shared portals require exact employer name. No claim of
  exhaustive discovery. Source history is appended and reread; morning coverage
  rows are not overwritten. Public Actions logs contain counts only.
- Exit codes are listed under "2026-12-23 repair". An incomplete run is never
  reported as full success.
- Current implementation uses JSON-LD detail evidence and bounded HTML lists;
  site-specific non-JSON-LD/JS adapters, non-core employer verification registry,
  exact graduation rules and complete pagination require additional validation.

## Existing rows without official URL

Exact public detail links recorded in S (including mobile Saramin) are revisited
independently. Posting ID and employer must match. Confirmed auxiliary dates and differences are counted; in
write mode they are appended to history, not applied to official date or status.
A date-only repeat does not erase an existing precise time. Contradictory official
date/status evidence is flagged without changing either field.

## Browser and real integration verification

Run `python deadline_recheck.py --browser` after `playwright install chromium`.
Rendering is attempted only after the initial HTTP request succeeds and evidence
or list links are missing. Access denial is not bypassed. Existing auxiliary detail
IDs are compared using the board's posting ID (not tracking parameters); supported
label-only adapters for JobKorea, Saramin and Wanted may flag candidates for review
but cannot write incomplete JD/eligibility as verified. Other boards still require
structured detail or an exact known row with a labelled full-year date.

`python deadline_recheck.py --integration-test` creates a random temporary
worksheet, appends a synthetic row, verifies an actual sparse update and preserved
formula/application state, and deletes only that exact temporary sheet ID/title.
This does not alter the existing DB/coverage/history. The feature branch CI runs
this diagnostic on push before the independent live read-only audit.

Non-core official sources are individually allowlisted in
`deadline_official_sources.json`. SAP's official jobs domain and Kitronyx's
official recruiting guide were checked; the latter only links a job board and is
not a direct official posting. Unknown employer domains and ambiguous dates remain
unverified. No exhaustive search claim: date-based search across all platforms
requires an authorized search API subscription (optional BRAVE_SEARCH_API_KEY).
Never paste a key in a public PR or workflow log.

## 2026-12-23 repair

- Official evidence for NAVER, NAVER Cloud, Kakao, LINE Plus, Woowa Brothers, Toss, Daangn
  and Coupang comes from the public JSON listing their own career site loads
  (`deadline_sources.py`). A source is `검색 성공` only when the number of received
  records equals the total the listing declares. Kakao and Woowa cover technical roles only.
  These endpoints are undocumented: a shape change is reported and falls back to HTML.
- Rows without an official URL are matched by posting ID, else by a unique exact title.
  Absence from a listing is reported and never treated as closed.
- Naive times on these Korean employers' own listings are KST. Elsewhere the rule above stands.
- Saved platform links: posting ID and employer must match. `(주)`, `㈜`, `주식회사` and
  parenthesised spellings are equivalent. A reworded title is recorded, not rejected;
  this evidence is still history-only.
- Rows whose employment type is `미확인` or blank are now rechecked.
- Failure reasons are counted (`official_failures`, `auxiliary_failures`) without employers or URLs.
- Exit codes: 0 full, 2 partial, 3 run or source error, every source unreachable, a write failed, or rows were due but none verified.
  The workflow shows 2 as a warning and fails on 1 and 3.
- Mixed types such as `정규직/계약직 병기` are rechecked; contract-only rows are not.
- `platform_is_channel`: the posting accepts applications only through the board
  (`사람인 입사지원`, `잡코리아 즉시지원`), so no official posting is missing and the row is not
  counted as unverified. `platform_closed`: the board says the posting is closed. Both are
  reported and written to history only; the DB deadline and reception state stay untouched.
- Jasoseol's served page shows 23:59 KST as 14:59 (UTC); that exact time is read as 23:59.
- Dropped connections are retried once. HTTP refusals (403, 404) are never retried.
- Saramin: with the `SARAMIN_API_KEY` secret the official API lists IT roles
  (`job_mid_cd=2`) by ascending deadline through D+2. Without the key, or on an API error,
  the public list page is tried as before. API results carry no JD, so they are counted for
  review and never saved here; saving stays with the platform collector. The API also
  confirms a stored Saramin posting when its page is unreachable.
  Not yet exercised with a real key.

## Matching and eligibility

- `job_identity.py` is the only duplicate rule, shared with the other collectors.
  Reposts (another number, or an ended posting with the same title) are not saved to
  the job DB; in write mode they are noted once per URL in the private history tab
  as `공고 검토 대기`.
- An official listing updates a row only by its stored number or URL. Matching by
  title is allowed only when the row never recorded an official number.
- `eligibility.py` rejects required master's/doctoral degrees, required experience and
  graduation windows that exclude February 2027. Unclear wording goes to review.
- A closing notice counts as evidence even when the posting no longer shows a date.
