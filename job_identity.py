"""One rule for "is this the posting we already have?", shared by every collector.

classify() returns
  "duplicate"  certainly the same posting: nothing to store
  "review"     same employer and title, but another posting number, an ended
               posting or conflicting confirmed details: a repost or another team.
  ""           a different posting
"""
import datetime as dt
import json
import re
import urllib.parse
from functools import lru_cache
from pathlib import Path
from deadline_sources import LISTINGS

ROOT = Path(__file__).parent
KST = dt.timezone(dt.timedelta(hours=9))
CORP = re.compile(r"\(\s*[주유재사]\s*\)|㈜|㈔|주식회사|유한회사|\binc\b\.?|\bltd\b\.?", re.I)
ENDED = {"마감", "마감됨", "접수 종료", "채용 종료", "closed", "expired"}
CORE_ALIASES = {"신세계아이앤씨":"신세계I&C","신세계아이엔씨":"신세계I&C","케이티디에스":"KT DS",
 "SK주식회사(AX)":"SK AX","SK inc.(AX)":"SK AX","SK C&C":"SK AX","kakaobank":"카카오뱅크","dunamu":"두나무",
 "hyundai autoever":"현대오토에버","cj olivenetworks":"CJ올리브네트웍스","lotte innovate":"롯데이노베이트","posco dx":"포스코DX",
 "naver":"네이버","navercorp":"네이버","navercloud":"네이버클라우드","navercloudcorp":"네이버클라우드",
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
    ("superrookie", "superookie.com", re.compile(r"/jobs/([\w-]+)")),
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
    if re.fullmatch(r"SK\s*(?:주식회사|inc\.?)\s*\(AX\)",str(company or "").strip(),re.I):
        return [_squash("SK AX")]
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
                    out.add((name, m[1]))
    return out

def posting_ids(row):
    """Board numbers from E and S, plus the official URL in E keyed by its host."""
    official = _get(row, 4)
    out = board_ids(official+" "+_get(row, 18))
    if official.startswith("http") and not board_ids(official):
        out.add((urllib.parse.urlsplit(official).hostname, _canonical(official)))
    return out

UNKNOWN_NUMBER = {"", "-", "--", "미확인", "미공개", "없음", "미상", "미정",
                  "n/a", "na", "unknown", "none", "null"}

def _known_number(value):
    return str(value or "").strip().casefold() not in UNKNOWN_NUMBER

BOARD_NAMES = {
    "사람인": "saramin", "잡코리아": "jobkorea", "자소설닷컴": "jasoseol", "원티드": "wanted",
    "슈퍼루키": "superrookie", "링커리어": "linkareer", "캐치": "catch", "점핏": "jumpit",
    "잡알리오": "alio", "인크루트": "incruit", "고용24": "work24", "한국장애인고용공단": "kead",
}
BOARD_KEYS = {name for name, _, _ in BOARDS} | {"work24", "kead"}
BOARD_DOMAINS = {domain for _, domain, _ in BOARDS} | {"work24.go.kr", "kead.or.kr"}

def _board_prefix(record_id):
    return next((key for key in BOARD_KEYS if record_id.startswith(key+"-")), "")

def _valid_record_id(record_id):
    key = _board_prefix(record_id)
    return _known_number(record_id) and (not key or _known_number(record_id[len(key)+1:]))

def _scoped_numbers(row):
    """C is not a global identifier. Bind it to a proven board or official host."""
    number = _get(row, 2).strip()
    if not _known_number(number):
        return set()
    # A collector's board-prefixed record ID or a matching board URL proves
    # the number's namespace. An unrelated URL in history does not.
    key = _board_prefix(_get(row, 0))
    board = {(key, number)} if key else set()
    # Legacy rows may record only an explicit source label, not a URL.
    # Do not infer the source from arbitrary mentions within change history.
    label = re.split(r"[;|\n]", _get(row, 18), maxsplit=1)[0].strip()
    label = re.sub(r"^Python\s+", "", label, flags=re.I).casefold()
    source = BOARD_NAMES.get(label, label if label in BOARD_KEYS else "")
    if source and not board:
        board.add((source, number))
    urls_text = _get(row, 4)+" "+_get(row, 18)
    board |= {(key, value) for key, value in board_ids(urls_text) if value == number}
    # These two boards use a query-string number not covered by board_ids().
    for url in urls(urls_text):
        parsed = urllib.parse.urlsplit(url)
        host = parsed.hostname or ""
        query = urllib.parse.parse_qs(parsed.query)
        for key, domain, field in (("work24", "work24.go.kr", "wantedAuthNo"),
                                   ("kead", "kead.or.kr", "bbsCnId")):
            if (host == domain or host.endswith("."+domain)) and number in query.get(field, []):
                board.add((key, number))
    if board:
        return board
    official = _get(row, 4)
    if official.startswith(("https://", "http://")):
        host = urllib.parse.urlsplit(official).hostname or ""
        # Board URLs whose actual number was not established above are not
        # evidence that C is an official employer's posting number.
        if host and not any(host == domain or host.endswith("."+domain) for domain in BOARD_DOMAINS):
            return {(host, number)}
    return set()

def _deadline_parts(value):
    """Return (KST date, local timestamp if known); Sheets serials retain time."""
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if not value > 0:
                return None, None
            timestamp = dt.datetime(1899, 12, 30) + dt.timedelta(days=value)
        elif isinstance(value, dt.datetime):
            timestamp = value
        elif isinstance(value, dt.date):
            return value, None
        else:
            text = str(value or "").strip()
            if not text:
                return None, None
            match = re.fullmatch(r"(20\d{2})[.년/-]\s*(\d{1,2})[.월/-]\s*(\d{1,2})일?\.?", text)
            if match:
                return dt.date(*map(int, match.groups())), None
            timestamp = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        timestamp = timestamp.astimezone(KST).replace(tzinfo=None) if timestamp.tzinfo else timestamp
        return timestamp.date(), timestamp
    except (ValueError, TypeError, OverflowError):
        return None, None

def _deadlines_conflict(a, b):
    day_a, time_a = _deadline_parts(a)
    day_b, time_b = _deadline_parts(b)
    if not day_a or not day_b or day_a == day_b:
        return False
    # 23:59 and the following midnight (24:00) can describe the same deadline.
    # Allow a microsecond for floating-point Sheets serial conversion.
    return not (time_a is not None and time_b is not None
                and abs(time_a-time_b) <= dt.timedelta(minutes=1, microseconds=1))

# Compare confirmed administrative areas, not the granularity or spelling of an
# individual address. A broader area is compatible with any location inside it.
REGIONS = {
    "서울": ("서울특별시", "서울시", "서울", "seoul"),
    "부산": ("부산광역시", "부산시", "부산", "busan"),
    "대구": ("대구광역시", "대구시", "대구", "daegu"),
    "인천": ("인천광역시", "인천시", "인천", "incheon"),
    "광주": ("광주광역시", "광주", "gwangju"),
    "대전": ("대전광역시", "대전시", "대전", "daejeon"),
    "울산": ("울산광역시", "울산시", "울산", "ulsan"),
    "세종": ("세종특별자치시", "세종시", "세종", "sejong"),
    "경기": ("경기도", "경기", "gyeonggi-do", "gyeonggi"),
    "강원": ("강원특별자치도", "강원도", "강원", "gangwon"),
    "충북": ("충청북도", "충북", "chungcheongbuk-do"),
    "충남": ("충청남도", "충남", "chungcheongnam-do"),
    "전북": ("전북특별자치도", "전라북도", "전북", "jeollabuk-do"),
    "전남": ("전라남도", "전남", "jeollanam-do"),
    "경북": ("경상북도", "경북", "gyeongsangbuk-do"),
    "경남": ("경상남도", "경남", "gyeongsangnam-do"),
    "제주": ("제주특별자치도", "제주도", "제주", "jeju"),
}
REGION_NAMES = {alias: region for region, aliases in REGIONS.items() for alias in aliases}
REGION_PATTERN = "|".join(map(re.escape, sorted(REGION_NAMES, key=len, reverse=True)))
REGION_PREFIX = re.compile(r"^(?:"+REGION_PATTERN+r")")
LOCATION_SEPARATOR = re.compile(r"([,;|/\n])")
LOCALITY_PREFIX = re.compile(r"^([가-힣]+?[시군구])(?=\s|[,]|$)")
OPEN_LOCATION_LIST = re.compile(r"(?:^|[\s,]|(?<=[시군구]))외(?=$|[\s\d,.;/|()])")

def _locations(value):
    """A list of (region, city, district) tuples; unconfirmed text proves nothing."""
    text = re.sub(r"\b(?:republic of korea|south korea|korea|kor|kr)\b|대한민국", "",
                  str(value or "").casefold()).strip(" ,")
    if OPEN_LOCATION_LIST.search(text):
        return []  # Unlisted additional locations could overlap the other row.
    result = []
    parts = LOCATION_SEPARATOR.split(text)
    for i in range(0, len(parts), 2):
        part = parts[i].strip(" ,")
        if not part:
            continue
        match = REGION_PREFIX.match(part)
        # 광주시는 also a city in Gyeonggi; without the province, do not
        # automatically interpret that spelling as Gwangju metropolitan city.
        if match and match[0] == "광주" and part.startswith("광주시"):
            match = None
        region = REGION_NAMES[match[0]] if match else ""
        part = part[match.end():].lstrip(" ,") if match else part
        city = district = ""
        match = LOCALITY_PREFIX.match(part)
        if match and match[1].endswith("시"):
            city = match[1]
            part = part[match.end():].lstrip(" ,")
            match = LOCALITY_PREFIX.match(part)
        if match and match[1].endswith(("구", "군")):
            district = match[1]
        # A comma-separated district/city may omit its shared parent area:
        # "서울 영등포구, 구로구", "경기 성남시 분당구, 수정구".
        if not region and (city or district) and result and i and parts[i-1] == ",":
            region, previous_city, _ = result[-1]
            if district and not city:
                city = previous_city
        if not (region or city or district):
            # If any listed location is unclear, we cannot prove the lists disjoint.
            return []
        result.append((region, city, district))
    return result

def _locations_conflict(a, b):
    first, second = _locations(a), _locations(b)
    # Multiple locations with an overlap may still be the same posting.
    return bool(first and second) and all(
        any(x and y and x != y for x, y in zip(left, right))
        for left in first for right in second
    )

def _details_conflict(old, new):
    a, b = (row[8] if len(row) > 8 else None for row in (old, new))
    return _deadlines_conflict(a, b) or _locations_conflict(_get(old, 12), _get(new, 12))

def ended(row, today=None):
    if _get(row, 9).strip() in ENDED:
        return True
    end = row[8] if len(row) > 8 else None
    today = today or dt.datetime.now(KST).date()
    return isinstance(end, (int, float)) and not isinstance(end, bool) and end < (today-dt.date(1899, 12, 30)).days

def classify(old, new, *, bulk=False, extra=lambda row: set(), today=None):
    """bulk=True: one URL may announce several roles, so an equal URL also needs an equal title."""
    if _valid_record_id(_get(old, 0)) and _get(old, 0) == _get(new, 0):
        return "duplicate"
    title = same_title(_get(old, 3), _get(new, 3))
    # extra() may expose an old platform record with a placeholder C value.
    # Do not promote such values to a reliable source-specific identity.
    mine, theirs = ({(key, value) for key, value in posting_ids(row) | extra(row)
                     if key and _known_number(value)} for row in (new, old))
    linked = {_canonical(u) for u in urls(_get(old, 18))}
    if (title or not bulk) and (mine & theirs or any(value in linked for _, value in mine)):
        return "duplicate"
    if not same_employer(_get(old, 1), _get(new, 1)):
        return ""
    mine_c, theirs_c = _scoped_numbers(new), _scoped_numbers(old)
    if (title or not bulk) and mine_c & theirs_c:
        return "duplicate"
    if not title:
        return ""
    mine_sources = {k for k, _ in mine | mine_c}
    their_sources = {k for k, _ in theirs | theirs_c}
    renumbered = mine_sources & their_sources
    # Details alone cannot prove a repost for legacy rows with no identified
    # posting source, e.g. when the official deadline was corrected later.
    conflicting = bool(mine_sources and their_sources) and _details_conflict(old, new)
    return "review" if renumbered or ended(old, today) or conflicting else "duplicate"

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
