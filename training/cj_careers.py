"""CJ Careers (recruit.cj.net) listing: entry-level and intern technical openings.

Uses the public endpoint that the listing page itself calls. No login or cookies.
"""
from __future__ import annotations
import datetime as dt, json, re, urllib.request

BASE = "https://recruit.cj.net/recruit/ko/recruit/recruit/"
LISTING = BASE + "list.fo"
API = BASE + "searchNewGonggoList.fo"
PAGE_SIZE = 100
# Codes in live rows (2026-12-23): A 신입, B 경력, E 신입·경력. Anything but B alone is kept.
# The listing also returns finished postings, so dates decide the state.
CAREER_ONLY = {"B"}
TECH = re.compile(r"(?<!사업)(?<!제품)(?<!상품)(?<!메뉴)(?<!콘텐츠)개발|엔지니어|engineer|developer|\bIT\b|\bS/?W\b|소프트웨어|"
                  r"\bAI\b|인공지능|데이터|\bdata|클라우드|cloud|인프라|서버|백엔드|backend|devops|SRE|네트워크|정보보안|정보보호|모의해킹|\bDBA\b", re.I)
IT_COMPANY = "CJ올리브네트웍스"
MIXED_JOB = re.compile(r"직군별|직무별|^\s*$")


def request_page(number):
    body = {"pageVal": str(number), "pageIndex": str(PAGE_SIZE), "orderDesc": "1", "sch_title": "",
            "arrGubun": "", "arrRecBu": "", "arrRecJob": "", "arrRecArea": "", "schArea": "N"}
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers={
        "User-Agent": "TrainingMonitor/1.0 (public recruitment notices)", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read(8_000_000).decode("utf-8"))


def listing(getter=request_page, max_pages=10):
    """Return (rows, advertised_total); rows are unique by posting id."""
    rows, total = {}, None
    for number in range(1, max_pages + 1):
        batch = getter(number)["ds_newRecruitList"] or []
        if batch and total is None:
            total = int(batch[0]["tot_cnt"])
        before = len(rows)
        rows.update({(str(x["gubun"]), str(x["zz_jo_num"])): x for x in batch})
        if len(rows) == before or len(rows) >= (total or 0):
            break
    return list(rows.values()), total or 0


def targets(row):
    return {str(v).strip() for k, v in row.items() if re.fullmatch(r"zz_target_\d+", k) and str(v or "").strip()}


def title(row):
    return re.sub(r"\s+", " ", str(row.get("many_lng_zz_title") or row.get("zz_title") or "")).strip()


def entry_level(row):
    codes = targets(row)
    return not (codes and codes <= CAREER_ONLY) and not title(row).startswith("[경력]")


def technical(row):
    job = str(row.get("job_cd_nm") or "")
    # Group-wide campus notices at the IT subsidiary list no single job.
    return bool(TECH.search(title(row)) or TECH.search(job)
                or (row.get("compnm") == IT_COMPANY and MIXED_JOB.search(job)))


def link(row):
    page = "detail.fo" if str(row["gubun"]) == "1" else "bestDetail.fo"
    return f"{BASE}{page}?zz_jo_num={row['zz_jo_num']}"


def signal(row, now):
    day = lambda v: dt.datetime.strptime(v, "%Y.%m.%d").date() if re.fullmatch(r"\d{4}\.\d\d\.\d\d", str(v or "")) else None
    start, end = day(row.get("zz_str_dt_str")), day(row.get("zz_end_dt_str"))
    rolling = row.get("zz_till_hire") == "Y"
    today = now.date()
    if start and start > today:
        value = "upcoming"
    elif rolling:
        value, end = "open", None
    elif not end:
        value = "needs_review"
    else:
        value = "closed" if end < today else "closes_today" if end == today else "open"
    text = " / ".join(filter(None, [title(row), row.get("compnm"), row.get("job_cd_nm"), row.get("location_cd_nm")]))
    return {"state": value, "reason": "채용 시까지" if rolling else None,
            "start": start.isoformat() if start else None, "end": end.isoformat() if end else None,
            "end_time": None, "text": text, "context": [text], "url": link(row), "role": "primary"}


def collect_cj(source, now, getter=request_page):
    checked = now.isoformat(timespec="seconds")
    base = {"source": source["id"], "kind": source["kind"], "followed_gaps": [], "fallback_evidence": 0,
            "reason": "신입·인턴 기술 직무만 표시; 지원 자격은 원문 확인 필요"}
    try:
        rows, total = listing(getter)
        entry = [r for r in rows if entry_level(r)]
        found = [signal(r, now) for r in entry if technical(r)]
    except Exception as exc:  # Site or schema change: report it, never an empty success.
        page = {"url": LISTING, "checked_at": checked, "status": "access_error", "error": type(exc).__name__,
                "http_status": getattr(exc, "code", None), "evidence": [], "signals": [], "links": [], "role": "primary", "seed": True}
        return {**base, "coverage": "partial", "primary_status": "unverified", "primary_gaps": [LISTING],
                "live_signals": [], "closed_signals": 0, "pages": [page]}
    complete = bool(rows) and len(rows) == total
    page = {"url": LISTING, "checked_at": checked, "status": "evidence" if complete else "partial",
            "evidence": [s["text"] for s in found], "signals": found, "links": [], "role": "primary", "seed": True}
    return {**base, "coverage": "complete" if complete else "partial",
            "primary_status": "evidence" if rows else "unverified", "primary_gaps": [] if complete else [LISTING],
            "listing": {"total": total, "read": len(rows), "entry_level": len(entry), "matched": len(found),
                        "other_entry": [f"{title(r)} / {r.get('compnm')} / {r.get('job_cd_nm')}" for r in entry if not technical(r) and signal(r, now)["state"] != "closed"]},
            "live_signals": [s for s in found if s["state"] != "closed"],
            "closed_signals": sum(s["state"] == "closed" for s in found), "pages": [page]}
