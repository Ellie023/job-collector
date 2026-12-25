"""Programme cards from the youth work-experience portal listing (visible text).

Working hours and remote/on-site arrangement are deliberately not read or filtered.
"""
from __future__ import annotations
import re

TYPES = r"인턴형|프로젝트형|ESG지원형|기업탐방형"
CARD = re.compile(
    rf"(?P<type>{TYPES})\s+(?P<badge>모집\s*예정|마감\s*D\s*-\s*(?:day|\d+)|D\s*-\s*(?:day|\d+)|마감)\s+(?:공유\s+찜\s+)?(?P<title>(?:(?!모집기간).)+?)\s*"
    r"직무\s*:?\s*(?P<job>(?:(?!특화유형|지역|모집인원).)+?)\s*(?:특화유형\s*:?\s*(?P<track>(?:(?!지역).)+?)\s*)?"
    r"지역\s*:?\s*(?P<region>(?:(?!모집인원).)+?)\s*모집인원\s*:?\s*(?P<seats>\d+)\s*명\s*"
    r"모집기간\s*:?\s*(?P<start>\d{2}-\d{2}-\d{2})\s*~\s*(?P<end>\d{2}-\d{2}-\d{2})", re.I)


def programs(text):
    # The portal inserts zero-width spaces before values (including seat counts).
    text = text.replace("\u200b", "").replace("\ufeff", "")
    out = []
    for m in CARD.finditer(re.sub(r"\s+", " ", text)):
        row = {k: v.strip() if v else None for k, v in m.groupdict().items()}
        row["start"], row["end"] = "20" + row["start"], "20" + row["end"]
        out.append(row)
    return out


def it_programs(text, today):
    """IT-job programmes still accepting applications, every work arrangement included."""
    return active_it(programs(text), today)


def active_it(rows, today):
    return [p for p in rows if re.search(r"\bIT\b", p["job"]) and p["end"] >= today.isoformat()]
