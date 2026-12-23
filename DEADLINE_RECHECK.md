# IT deadline recheck

Independent noon KST audit. Existing morning/ChatGPT schedules remain untouched.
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
- Exit 2 = partial coverage or unverified evidence/write; exit 1 = fatal DB
  error. An incomplete run is intentionally not reported as full success.
- Current implementation uses JSON-LD detail evidence and bounded HTML lists;
  site-specific non-JSON-LD/JS adapters, non-core employer verification registry,
  exact graduation rules and complete pagination require additional validation.

## Existing rows without official URL

Exact public detail links recorded in S (including mobile Saramin) are revisited
independently. Employer/title/URL identity and structured or explicit labelled
deadline must match. Confirmed auxiliary dates and differences are counted; in
write mode they are appended to history, not applied to official date or status.
A date-only repeat does not erase an existing precise time. Contradictory official
date/status evidence is flagged without changing either field.
