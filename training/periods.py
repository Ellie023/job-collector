"""Conservative recruitment-period parsing for public Korean notices.

Produces review signals, never an eligibility decision. A missing year is only
filled in when the printed weekday identifies it; otherwise the date is ignored.
"""
from __future__ import annotations
import datetime as dt, re

WEEK = "월화수목금토일"
_WD = rf"(?:\s*\(\s*([{WEEK}])(?:요일)?\s*\))?"
_SEP = r"(?:\s*[.월/-]\s*|\s+)"
_END = r"(?!\d)(?!\s*(?:명|시간|개|회|주|기|:|%))(?:\s*일)?\.?"
_FULL = rf"(?<!\d)(20\d{{2}}|2\d(?=\s*[.년/]))\s*[.년/-]\s*(\d{{1,2}}){_SEP}(\d{{1,2}}){_END}{_WD}"
_SHORT = rf"(?<![\d.])(\d{{1,2}})\s*[.월/-]\s*(\d{{1,2}}){_END}{_WD}"
FULL, SHORT = re.compile(_FULL), re.compile(_SHORT)
_TIME = r"(?:\s*\d{1,2}\s*(?::\s*\d{2}|시))?"
TILDE = re.compile(rf"{_TIME}\s*(?:부터\s*)?[~∼～〜–—-]\s*")
TIME = re.compile(r"\s*(\d{1,2})(?::(\d{2})|시(?:\s*(\d{1,2})분)?)")

RECRUIT_LABEL = re.compile(r"(?:모집|신청|지원)(?!\s*(?:인원|대상|자격|서류|금|사업|방법|동기))|접수|응모|얼리버드\s*전형|일반\s*전형|추가\s*전형")
OTHER_LABEL = re.compile(r"교육|수강|훈련|활동|면접|발표|시험|진단|테스트|개강|종강|입과|수료|일경험|사업|설명회|운영|실습|대회|행사|등록일|작성일|게시일|공지")
UNTIL = re.compile(rf"{_TIME}\s*(?:까지|마감)")
CLOSED = re.compile(r"(?:접수|모집|신청|지원)\s*(?:이\s*|가\s*)?(?:마감|종료|완료)(?!\s*(?:일|시|후|전|까지|임박|예정|기한|될|:|\d|[~∼～]))")


# Status badges and post-acceptance enrolment look like labels but are not.
NOT_LABEL = re.compile(r"(?:모집|접수|신청|지원)\s*중|(?:모집|접수|신청|지원)\s*(?:마감|종료|완료)\s*[*\])】]|HRD-?Net\s*수강\s*신청", re.I)


def _date(y, m, d):
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


def _full(m):
    y = int(m[1])
    return _date(y if y > 99 else 2000 + y, int(m[2]), int(m[3]))


def _short(m, today, start=None):
    """Resolve a date without a year from a range start or its weekday."""
    month, day, weekday = int(m[1]), int(m[2]), m[3]
    if start:
        found = _date(start.year, month, day)
        return _date(start.year + 1, month, day) if found and found < start else found
    if weekday:
        for year in (today.year, today.year + 1, today.year - 1):
            found = _date(year, month, day)
            if found and WEEK[found.weekday()] == weekday:
                return found
    return None


def _label(before):
    """The label nearest to the date wins: '교육생 모집 기간' is recruitment."""
    before = NOT_LABEL.sub(lambda m: " " * len(m[0]), before)
    best = (-1, "unknown")
    for kind, pattern in (("recruitment", RECRUIT_LABEL), ("other", OTHER_LABEL)):
        for m in pattern.finditer(before):
            best = max(best, (m.end(), kind))
    # A distant label usually belongs to an earlier sentence, not to this date.
    return best[1] if len(before) - best[0] <= 20 else "unknown"


def parse_periods(text, today):
    """Return [{kind,at,start,end,end_time}] in reading order."""
    out, pos, prev = [], 0, 0
    while pos < len(text):
        found = [(m.start(), i, m) for i, p in enumerate((FULL, SHORT)) if (m := p.search(text, pos))]
        if not found:
            break
        _, short, m = min(found, key=lambda x: x[:2])
        first = _short(m, today) if short else _full(m)
        stop = m.end()
        before = text[max(prev, m.start() - 45):m.start()]
        kind = _label(before)
        leading = bool(re.search(r"[~∼～〜]\s*$", before))
        start = end = None
        gap = TILDE.match(text, stop)
        second = (FULL.match(text, gap.end()) or SHORT.match(text, gap.end())) if gap else None
        if second:
            end = _full(second) if second.re is FULL else _short(second, today, first)
            start, stop = first, second.end()
        elif gap and not leading and not UNTIL.match(text, m.end()):
            start = first
        elif leading or UNTIL.match(text, stop) or re.search(r"마감일?\s*:?\s*$", before):
            end = first
        else:
            start = None
        if (start or end) and not (start and end and end < start):
            clock = TIME.match(text, stop) if end else None
            out.append({"kind": kind, "at": m.start(), "start": start, "end": end, "inferred": bool(short),
                        "end_time": f"{int(clock[1]):02d}:{int(clock[2] or clock[3] or 0):02d}" if clock else None})
        pos = prev = max(stop, m.start() + 1)
    return out


def state(period, now):
    start, end, today = period["start"], period["end"], now.date()
    if end and end < today:
        return "closed"
    if start and start > today:
        return "upcoming"
    if end == today:
        clock = period["end_time"]
        return "closed" if clock and clock <= now.strftime("%H:%M") else "closes_today"
    # A start without a deadline does not prove that applications are still open.
    return "open" if end else "unknown"


def _cards(evidence, key, today):
    """Largest excerpts holding only this period: normally one whole course card each,
    so that the title and a status badge after the dates are included."""
    found = []
    for text in sorted((t for t in evidence if len(t) <= 400), key=len, reverse=True):
        periods = [p for p in parse_periods(text, today) if p["kind"] == "recruitment"]
        if {(p["start"], p["end"]) for p in periods} == {key} and not any(text in c for c, _ in found):
            badge = any(m.start() > periods[-1]["at"] for m in CLOSED.finditer(text))
            found.append((text, badge or (bool(CLOSED.search(text)) and None)))
    return found


def signals(evidence, now, limit=40):
    """Recruitment-only signals, one per distinct period, with course context."""
    out, seen, today = [], set(), now.date()
    for text in sorted(evidence, key=len):
        periods = [p for p in parse_periods(text, today) if p["kind"] == "recruitment"]
        for p in periods:
            key = (p["start"], p["end"])
            if key in seen:
                continue
            seen.add(key)
            value, reason = state(p, now), None
            cards = _cards(evidence, key, today)
            badges = [b for _, b in cards]
            if value in {"open", "closes_today", "upcoming"}:
                if badges and all(b is True for b in badges):
                    value, reason = "closed", "closed badge before the printed deadline"
                elif any(b is not False for b in badges):
                    value, reason = "needs_review", "closed badge near a period that is still valid"
                elif p["inferred"]:
                    value, reason = "needs_review", "year not printed; inferred from weekday"
            out.append({"state": value, "reason": reason,
                        "start": p["start"].isoformat() if p["start"] else None,
                        "end": p["end"].isoformat() if p["end"] else None,
                        "end_time": p["end_time"], "text": text[max(0, p["at"] - 150):p["at"] + 150],
                        "context": [c[:200] for c, _ in cards[:5]]})
        if not periods and len(text) <= 300 and CLOSED.search(text):
            if not any(isinstance(k, str) and k in text for k in seen):
                seen.add(text)
                out.append({"state": "closed", "reason": "closed badge", "start": None, "end": None,
                            "end_time": None, "text": text, "context": []})
    order = {"closes_today": 0, "open": 1, "needs_review": 2, "upcoming": 3, "unknown": 4, "closed": 5}
    out.sort(key=lambda s: (order[s["state"]], s["end"] or "9999"))
    return out[:limit]
