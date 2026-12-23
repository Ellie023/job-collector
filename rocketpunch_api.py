"""Rocketpunch Open API (App Key). The app also needs Rocketpunch's approval to read jobs.

Job records share a small budget: 10 per minute, 30 per hour, 100 per day. A list page
of ten jobs costs ten records and a detail costs one, so one daily run uses at most 30.
Codes are read with their Korean labels from the API; no code meaning is assumed here.
Never log request headers (they carry the key) or job content.
"""
import datetime as dt
import html
import json
import os
import re
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://openapi.rocketpunch.com/v1"
KST = dt.timezone(dt.timedelta(hours=9))
PER_MINUTE, PAGE_SIZE, LISTS, MAX_DETAILS = 10, 10, 2, 10
WORDS = ("백엔드", "서버", "클라우드", "인프라", "DevOps", "플랫폼", "데이터 엔지니어", "보안", "시스템", "네트워크")
JUNIOR = re.compile(r"신입|인턴|경력\s*무관|경력\s*관계\s*없음")
PLACE = re.compile(r"(?:근무\s*(?:지역|장소|위치|지)|회사\s*위치)\s*[:：]?\s*([^\n]{2,60})")


class RocketpunchError(RuntimeError):
    """Fixed text only: safe for public logs."""


class Client:
    def __init__(self, key, opener=urlopen, clock=lambda: dt.datetime.now(KST), sleep=time.sleep):
        self.key, self.opener, self.clock, self.sleep = key, opener, clock, sleep
        self.minute, self.used, self.codes = None, 0, {}

    def get(self, path, records=0, **params):
        if records:
            # The budget window is the calendar minute, not the last 60 seconds.
            now = self.clock()
            if self.minute != (now.hour, now.minute):
                self.minute, self.used = (now.hour, now.minute), 0
            if self.used+records > PER_MINUTE:
                self.sleep(61-now.second)
                now = self.clock()
                self.minute, self.used = (now.hour, now.minute), 0
            self.used += records
        query = "?"+urlencode(params, doseq=True) if params else ""
        request = Request(BASE+path+query, headers={"X-RP-API-Key": self.key, "Accept": "application/json", "Accept-Language": "ko", "User-Agent": "CareerMonitor/1.0"})
        with self.opener(request, timeout=20) as r:
            return json.loads(r.read(5_000_000))

    def labels(self, kind):
        """code -> Korean label, for 'seniorities' or 'employment-types'. Costs no job records."""
        if kind not in self.codes:
            data = self.get("/codes/"+kind)
            if not isinstance(data, list) or not all(isinstance(x, dict) and x.get("code") for x in data):
                raise RocketpunchError("로켓펀치 코드 응답 형식 변경")
            self.codes[kind] = {str(x["code"]): f"{x.get('displayName') or ''} {x.get('description') or ''}".strip() for x in data}
        return self.codes[kind]


def client(cache={}):
    """One client per process, so the list and detail calls share one budget."""
    key = os.getenv("ROCKETPUNCH_API_KEY")
    if not key:
        return None
    if cache.get("key") != key:
        cache.update(key=key, client=Client(key))
    return cache["client"]


def describe(exc):
    if isinstance(exc, RocketpunchError):
        return str(exc)
    code = getattr(exc, "code", None)
    if code == 403:
        return "로켓펀치 API 채용공고 조회 승인 필요 HTTP 403"
    return "로켓펀치 API "+type(exc).__name__+(f" HTTP {code}" if isinstance(code, int) else "")


def job_url(job):
    """The page link the API gives, only when it is that job's https page."""
    number, url = str(job.get("jobId") or ""), str(job.get("webUrl") or "")
    if number.isdigit() and re.match(r"https://(?:www\.)?rocketpunch\.com/(?:[a-z]{2}/)?jobs/"+number+r"(?:[/?#]|$)", url):
        return re.split(r"[?#]", url)[0]
    raise RocketpunchError("로켓펀치 공고 링크 형식 미확인")


def queries(args, api=None, today=None):
    """({url: title}, errors, attempts, successes) like the other API adapters."""
    api = api or client()
    if api is None:
        return {}, ["로켓펀치 API 키 미등록"], 0, 0
    out, errors, attempts, success = {}, [], 0, 0
    day = (today or dt.datetime.now(KST).date()).toordinal()
    words = [WORDS[(day*LISTS+i) % len(WORDS)] for i in range(min(LISTS, args.max_queries))]
    try:
        junior = [c for c, label in api.labels("seniorities").items() if JUNIOR.search(label)]
        if not junior:
            raise RocketpunchError("로켓펀치 신입 코드 미확인")
        for word in words:
            attempts += 1
            data = api.get("/jobs", records=PAGE_SIZE, keyword=word, seniorities=junior, sort="DATE_DESC", pageSize=PAGE_SIZE)
            if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                raise RocketpunchError("로켓펀치 목록 응답 형식 변경")
            success += 1
            for job in data["items"]:
                try:
                    out[job_url(job)] = " ".join(str(job.get("title") or "").split())
                except RocketpunchError as exc:
                    errors.append(str(exc))
    except Exception as exc:
        errors.append(describe(exc))
    return out, list(dict.fromkeys(errors)), attempts, success


def text(value):
    value = re.sub(r"<(?:br|/?(?:p|li|ul|ol|div|h\d))\b[^>]*>", "\n", str(value or ""), flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", " ", value)).strip()


def detail_html(url, api=None):
    """The job as a small HTML page with JobPosting data, for the shared classifier."""
    api = api or client()
    if api is None:
        raise RocketpunchError("로켓펀치 API 키 미등록")
    number = re.search(r"/jobs/(\d+)", url)[1]
    job = api.get("/jobs/"+number, records=1)
    if not isinstance(job, dict) or str(job.get("jobId")) != number or not isinstance(job.get("company"), dict):
        raise RocketpunchError("로켓펀치 상세 응답 형식 변경")
    seniority = [api.labels("seniorities").get(str(c), "") for c in job.get("seniorities") or []]
    kinds = [api.labels("employment-types").get(str(c), str(c)) for c in job.get("employmentTypes") or []]
    kind = ", ".join(next((k for k in ("정규직", "인턴", "계약직", "기간제") if k in label), label) for label in kinds)
    sections = [("", job.get("description")), ("주요업무", job.get("duty")), ("자격요건", job.get("minimumQualification")),
                ("우대사항", job.get("preferredQualification")), ("안내", job.get("hireNotes"))]
    body = "\n".join(f"{head}\n{text(value)}" for head, value in sections if text(value))
    place = PLACE.search(body)
    where = "재택" if job.get("workType") == "REMOTE" else " ".join(place[1].split()) if place else ""
    posting = {"@type": "JobPosting", "title": job.get("title"), "hiringOrganization": {"name": job["company"].get("name")},
               "description": html.escape(body).replace("\n", "<br>"), "employmentType": kind,
               "experienceRequirements": "신입" if any(JUNIOR.search(x) for x in seniority) else ", ".join(seniority),
               "validThrough": job.get("endAt") or "수시", "datePosted": job.get("startAt") or job.get("createdAt")}
    if where:
        posting["jobLocation"] = {"address": {"addressCountry": "KR", "addressLocality": where}}
    closed = "" if job.get("status") == "published" and job.get("hiring") is True else " 마감된 공고"
    data = json.dumps(posting, ensure_ascii=False).replace("<", "\\u003c")
    return (f"<h1>{html.escape(str(job.get('title') or ''))}</h1><p>{closed}</p><p>{html.escape(body)}</p>"
            f'<script type="application/ld+json">{data}</script>')
