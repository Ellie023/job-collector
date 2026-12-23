"""One rule for "is this the posting we already have?", shared by every collector.

classify() returns
  "duplicate"  certainly the same posting: nothing to store
  "review"     same employer and title, but another posting number or an ended
               posting: a repost or another team. Never dropped silently.
  ""           a different posting
"""
import datetime as dt
import json
import re
import urllib.parse
from functools import lru_cache
from pathlib import Path
from deadline_sources import LISTINGS
from platform_sources import superrookie_row_ids

ROOT = Path(__file__).parent
KST = dt.timezone(dt.timedelta(hours=9))
CORP = re.compile(r"\(\s*[주유재사]\s*\)|㈜|㈔|주식회사|유한회사|\binc\b\.?|\bltd\b\.?", re.I)
ENDED = {"마감", "마감됨", "접수 종료", "채용 종료", "closed", "expired"}
CORE_ALIASES = {"naver":"네이버","navercorp":"네이버","navercloud":"네이버클라우드","navercloudcorp":"네이버클라우드",
 "kakao":"카카오","lineplus":"라인플러스","coupang":"쿠팡","woowahan":"우아한형제들","daangn":"당근",
 "viva republica":"토스","비바리퍼블리카":"토스","toss":"토스","nhncloud":"NHN Cloud","ktcloud":"KT Cloud",
 "samsungsds":"삼성SDS","lgcns":"LG CNS","megazonecloud":"메가존클라우드","bespinglobal":"베스핀글로벌",
 "gabia":"가비아","cafe24":"카페24","smileshark":"스마일샤크","moloco":"몰로코","sendbird":"센드버드",
 "google":"구글코리아","googlekorea":"구글코리아","sap":"SAP 한국","sapkorea":"SAP 한국"}
# Posting number on each job board. Hosts are matched exactly or as a subdomain.
BOARDS = (
    ("saramin", "saramin.co.kr", re.compile(r"[?&]rec_idx=(\d+)")),
    ("jobkorea", "jobkorea.co.kr", re.compile(r"/GI_Read/(\d+)", re.I)),
    ("jasoseol", "jasoseol.com", re.compile(r"/(?:recruit|recruitment|career)/(\d+)")),
    ("wanted", "wanted.co.kr", re.compile(r"/wd/(\d+)")),
    ("superrookie", "superookie.com", re.compile(r"/jobs/([0-9a-f]{24})(?![\w-])", re.I)),
    ("linkareer", "linkareer.com", re.compile(r"/activity/(\d+)")),
    ("catch", "catch.co.kr", re.compile(r"/RecruitInfoDetails/(\d+)", re.I)),
    ("jumpit", "jumpit.saramin.co.kr", re.compile(r"/position/(\d+)")),
    ("alio", "job.alio.go.kr", re.compile(r"/recruitview\.do\?(?:.*&)?idx=(\d+)", re.I)),
    ("incruit", "incruit.com", re.compile(r"[?&]job=(\d+)")),
)


def _get(row, i):
    return str(row[i] or "") if len(row) > i else ""

def _canonical(url):
    from collector import canonical  # collector imports this module
    return canonical(url)

def _squash(value):
    return re.sub(r"\W", "", str(value or "")).casefold()

@lru_cache(maxsize=1)
def _aliases():
    out = {_squash(k): _squash(v) for k, v in CORE_ALIASES.items()}
    # The main name of an employer configured under several names wins over its aliases.
    for name, listing in LISTINGS.items():
        for alias in listing[3]:
            out.setdefault(_squash(alias), out.get(_squash(name), _squash(name)))
    for src in json.loads((ROOT/"deadline_official_sources.json").read_text(encoding="utf-8")):
        main = out.get(_squash(src["company"]), _squash(src["company"]))
        for alias in src.get("aliases", []):
            for part in _parts(alias):
                out.setdefault(part, main)
    return out

def _parts(company):
    """(outer name, names given in brackets): '에스에이피(SAP)' -> 에스에이피, SAP."""
    text = CORP.sub(" ", str(company or ""))
    inner = [_squash(x) for x in re.findall(r"\(([^)]*)\)", text)]
    outer = _squash(re.sub(r"\([^)]*\)", " ", text)) or _squash(text)
    return [outer, *(x for x in inner if len(x) >= 2)]

def same_employer(a, b):
    """Two bracketed names alone never match: 'A전자(DS)' and 'B전자(DS)' are different."""
    names = _aliases()
    first, second = ([names.get(x, x) for x in _parts(v)] for v in (a, b))
    return bool(first[0] and second[0]) and (first[0] in second or second[0] in first)

def same_title(a, b):
    def split(value):
        value = re.sub(r"\s*(?:모집|채용 공고|채용)\s*$", "", str(value or "").strip())
        m = re.match(r"\s*\[([^\]]*)\]\s*(.+)$", value)
        return (_squash(m[1]), _squash(m[2])) if m else ("", _squash(value))
    (tag_a, a), (tag_b, b) = split(a), split(b)
    # '[NAVER CLOUD] X' equals 'X', but '[서울] X' does not equal '[부산] X'.
    return bool(a) and a == b and (tag_a == tag_b or not tag_a or not tag_b)

def urls(text):
    return [u.rstrip(").,") for u in re.findall(r"https?://[^\s;|<>]+", str(text or ""))]

def board_ids(text):
    out = set()
    for url in urls(text):
        host = urllib.parse.urlsplit(url).hostname or ""
        for name, domain, pattern in BOARDS:
            if host == domain or host.endswith("."+domain):
                m = pattern.search(url)
                if m:
                    out.add((name, m[1].lower()))
    return out

def posting_ids(row):
    """Board numbers from E and S, plus the official URL in E keyed by its host."""
    official = _get(row, 4)
    out = board_ids(official+" "+_get(row, 18)) | {("superrookie", n) for n in superrookie_row_ids(row)}
    if official.startswith("http") and not board_ids(official):
        out.add((urllib.parse.urlsplit(official).hostname, _canonical(official)))
    return out

def ended(row, today=None):
    if _get(row, 9).strip() in ENDED:
        return True
    end = row[8] if len(row) > 8 else None
    today = today or dt.datetime.now(KST).date()
    return isinstance(end, (int, float)) and not isinstance(end, bool) and end < (today-dt.date(1899, 12, 30)).days

def classify(old, new, *, bulk=False, extra=lambda row: set(), today=None):
    """bulk=True: one URL may announce several roles, so an equal URL also needs an equal title."""
    if _get(old, 0) and _get(old, 0) == _get(new, 0):
        return "duplicate"
    if superrookie_row_ids(old) & superrookie_row_ids(new):
        return "duplicate"  # One Superookie number is one role, even if it was retitled.
    title = same_title(_get(old, 3), _get(new, 3))
    mine, theirs = posting_ids(new) | extra(new), posting_ids(old) | extra(old)
    linked = {_canonical(u) for u in urls(_get(old, 18))}
    if (title or not bulk) and (mine & theirs or any(value in linked for _, value in mine)):
        return "duplicate"
    if not same_employer(_get(old, 1), _get(new, 1)):
        return ""
    if _get(new, 2) and _get(old, 2) == _get(new, 2) and (title or not bulk):
        return "duplicate"
    if not title:
        return ""
    renumbered = {k for k, _ in mine} & {k for k, _ in theirs}
    return "review" if renumbered or ended(old, today) else "duplicate"

def verdict(rows, new, **options):
    kinds = {classify(old, new, **options) for old in rows}
    return "duplicate" if "duplicate" in kinds else "review" if "review" in kinds else ""


PERIOD = re.compile(r"(20\d{2})년\s*(\d{1,2})월\s*(\d{1,2})일\s*(\d{1,2}):(\d{2})\s*[~∼～–-]\s*(20\d{2})년\s*(\d{1,2})월\s*(\d{1,2})일\s*(\d{1,2}):(\d{2})")

def jasoseol_clock(value):
    """Jasoseol's served page prints UTC. Returns KST, or only the date when that is implausible.

    Checked on 2026-12-23 against Incruit: recruit/106059 prints 08:00 for a 17:00 deadline,
    recruit/107646 prints 14:59 for 23:59. A printed time after 15:00 would mean a deadline
    in the small hours, so the page may have changed to KST: keep the date, not the time."""
    m = re.match(r"(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::\d{2})?(?:\+09:00)?$", str(value or ""))
    if not m:
        return value
    if (int(m[2]), int(m[3])) > (15, 0):
        return m[1]
    return (dt.datetime.fromisoformat(f"{m[1]}T{m[2]}:{m[3]}:00+00:00").astimezone(KST)).isoformat()

def jasoseol_deadline(body):
    """End of the 'start ~ end' period printed under the title; None unless it is unique."""
    ends = {m.groups()[5:] for m in PERIOD.finditer(re.sub(r"\s+", " ", body or ""))}
    if len(ends) != 1:
        return None
    y, mo, d, hh, mm = map(int, ends.pop())
    try:
        return jasoseol_clock(dt.datetime(y, mo, d, hh, mm).isoformat())
    except ValueError:
        return None
