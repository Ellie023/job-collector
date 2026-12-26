# Public training and work-experience collector (pilot)

Separate from the existing job collector; no changes to the job spreadsheet, existing scheduled tasks or private Page. The public repository contains only public source URLs and bounded excerpts of recruitment notices. Do not upload Page snapshots, application statuses, cookies, tokens, or personal information to the repo or Actions artifacts.

## Pipeline

1. Four independent Actions matrix jobs (bootcamp, semiconductor, experience, career) at 02:14 KST **after merge**; PR and manual dry runs also available. Each source is checked independently, with HTTP and optional browser rendering fallback. A bounded set of same-host notice links is traversed; artifacts are checkpointed after each source.
2. JSON artifacts contain run timestamps, expected sources, source-specific partial coverage, per-page evidence and hashes, and explicit access errors. A report is evidence, not a list of eligible or currently open offers. Exit 0 means the run completed (coverage is still partial), 1 means no official source in the run produced evidence, and 2 is returned only with `--strict` when an official seed URL is unverified. Unverified seeds appear as Actions warnings and in the run summary. Do not treat the absence of evidence as no openings.
3. An authenticated ChatGPT Page reconciliation step reads the latest artifacts via GitHub integration (or user-provided downloaded reports), verifies public source dates and status, checks previous Page rows and earlier experience alerts, and writes only verified changes to the existing Page using its native connector. No official externally callable Page API has been established here; GitHub Actions cannot directly authenticate to that Page. Do not use browser cookies, unofficial endpoints or a Google service account to access it. No new database is needed.
4. Do not merge/replace the existing scheduled task until source coverage and the actual artifact-to-Page integration have been validated. Keep the existing task running during parallel pilot. The scheduled workflow is evaluated on the default branch; PR validation does not enable scheduled runs.

## Reconciliation contract (run inside authorized ChatGPT, not in GitHub)
- Read current existing Page (recruitment table, application statuses, change history, instructions) before editing. Read latest run metadata, expected sources and all available artifacts; if a report is missing/stale/partial, record the exact missing sources and perform existing independent web fallback. Check evidence against the official provider and Work24 (for KDT). Verify exact course/cohort, deadline KST (unknown time stays unknown), educational dates, location/mode, actual costs and eligibility, recruitment links, and employment benefits. Preserve closed records, distinguish newly discovered from newly published, and keep existing application status unchanged. Save verified new/changed rows immediately using current block guards, append change history, read back and check both new data and preserved old rows. Do not write raw evidence or mark a source complete based on an HTTP 200. On unknown write outcome, reread before retry.
- Scope: major SW/backend/cloud/infra/DevOps/AI courses and semiconductor infrastructure, process and practical education from the four requested providers. For experience: both internships and projects, actual development implementation, in Seoul or with no fixed region (지역무관), and broad development projects (LLM/RAG/agents/data engineering/automation/web/app). Exclude generic planning, marketing, non-development work and enterprise-only recruitment. Do not filter, rank or report by working hours or by remote/on-site arrangement. Confirm location, duration, exact closing date, application eligibility and link before alerting. Use existing prior alert history and never invent an alternate permanent store. No qualified new item + no failure means no alert; failures are reported separately.
- Follow official listings and providers; source seeds are monitored starting points, not comprehensive search APIs. Korean Semiconductor Education Institute is currently seeded with its municipal announcement; a definitive recruitment page is still needed. CJ/company-linked and Work24 all-cohort discovery, youth portal pagination/search form, interactive booking, and operator coverage need further per-site adapter validation. No automatic full-coverage claim.
- Suggested acceptance: CI tests pass; at least one live official evidence artifact per group; artifact identity/time and source confirmed; actual verified row/change-history write and readback; duplicate rerun no additional row; existing application status byte-for-byte unchanged; actual portal failures and source omissions visible.

## Local
```sh
python -m unittest training.test_collector training.test_periods training.test_adapters -v
python -m training.collector --source spta --report reports/spta.json
python -m training.collector --group experience --browser --report reports/experience.json
```
Browser flag requires Playwright and Chromium. JSON reports are not committed. After each full run on main, `training.publish` combines the four summaries into `latest.md` and replaces the single commit on the `training-report` branch, so it can be read without downloading artifacts. Missing or unfinished groups are named in the file. Add `--strict` to fail on any unverified official seed URL.

## Second pilot: source recovery and diagnostic detail

- SSAFY adds the official application/intro pages; KB adds an operator course and Seoul youth-official republication. CJ adds the Korcham academy listing and a university announcement (not primary CJ recruitment). KSTI direct application board is linked from the university's historical official education notice; reachability and present listings still need checking.
- Work24 youth portal remains the primary source; government policy (policy_only), Mainbiz and Sejong Chamber notices (operator_fallback) are supplemental, not a replacement for the portal's complete filtered list. Identity-only and policy-only pages cannot establish recruitment evidence coverage.
- Reports distinguish primary_gaps, primary_status and fallback_evidence; per-page role, method, attempt_errors retain HTTP failure evidence even if rendering succeeds. Transient HTTP/network errors receive two bounded retries (Retry-After honoured up to 15 s). Browser HTTP 4xx/5xx cannot become evidence. Evidence counts are still not offer counts, and all groups remain bounded/partial.
- Historical course seeds must not be treated as new openings. University announcements and broad multi-company operator listings require cohort/company verification against an authoritative detailed notice before Page changes.

## Third pilot: deadline signals and run results

- `training/periods.py` parses recruitment periods and marks each one `open`, `closes_today`, `upcoming`, `closed`, `needs_review` or `unknown`. Education, interview and announcement dates are not treated as recruitment. A date without a year is used only when its weekday identifies the year. A course card whose closed badge follows a still-valid period is `closed`; ambiguous badges, and live dates whose year was inferred from the weekday, become `needs_review` with a `reason`. Signals are review hints: eligibility and the final deadline still need the original notice.
- `live_signals` lists everything not closed or unknown; `primary_gaps` covers official seed URLs and `followed_gaps` covers links discovered from them.
- Pages with only undated text (menus, filter tags) are rendered in the browser. Password-protected pages are reported as `restricted` and never opened another way.
- Microsoft now uses the public main page; `/ai` is password-protected. The youth portal adds its programme listing with a rolling 90-day start window. That listing URL has not been confirmed from an Actions runner, where the portal has returned HTTP 503.

## CJ Careers and the youth portal

- `cj-careers` reads the whole public CJ Group listing and shows openings that accept new graduates or interns in technical jobs. The run is `complete` only when every advertised posting was read; an API change is reported as an error.
- The youth portal uses the actual HTTPS response, not a raw TCP preflight. Connection failures are not evidence of a server-side block. For a local comparison, run:

```sh
python -m training.collector --source youth-work24 --report reports/youth.json
```

- The parser removes zero-width spaces before matching. Compare the displayed total with parsed cards and active IT cards separately. Missing cards or a total larger than the page are reported as gaps, not as zero openings. A verified count covers only this query, not every operator or date.
