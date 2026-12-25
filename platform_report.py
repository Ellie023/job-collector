"""Authenticated, minimal recovery checkpoint and public aggregate summary."""
import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

FIELDS=("name","write_enabled","pending","seen")
COUNTS=("detail_links","known_skipped","details","found","saved","duplicates","list_attempts","lists_with_links")
STATUSES={"부분 확인","접근 실패","목록 미확인","실행 오류","저장 미완료","기록 미완료","최종 재조회 불일치","최종 재조회 오류","DB 초기화 실패"}
UNREACHED={"접근 실패","목록 미확인"}
ERROR_TYPES={"HTTPError","HttpError","URLError","TimeoutError","ConnectionError","ConnectionResetError","RemoteDisconnected","RuntimeError","ValueError","TypeError","KeyError","OSError","ProviderError","ReportError","JSONDecodeError","SSLError","Error","PlaywrightTimeoutError","PermissionError","FileNotFoundError","IndexError","AttributeError"}
FIXED_ERRORS=("복구 암호화 설정 오류","시간 예산으로 나머지 목록 미조회","시간 예산으로 나머지 상세 미조회","시간 예산으로 나머지 API 검색 미조회","검색 0건 응답이나 필터 적용 미확인","목록 링크 미확보","허가된 대체 검색 API 미설정","로켓펀치 API 키 미등록","로켓펀치 API 채용공고 조회 승인 필요 HTTP 403","로켓펀치 신입 코드 미확인","로켓펀치 공고 링크 형식 미확인","로켓펀치 목록 응답 형식 변경","로켓펀치 상세 응답 형식 변경","로켓펀치 코드 응답 형식 변경")
class ReportError(RuntimeError):pass

def load_key(required=False):
    value=os.getenv("REPORT_ENCRYPTION_KEY")
    if not value:
        if required:raise ReportError("missing recovery key")
        return None
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}=",value):raise ReportError("invalid recovery key")
    try:return Fernet(value.encode("ascii"))
    except (ValueError,UnicodeError,TypeError) as e:raise ReportError("invalid recovery key") from None

def atomic_bytes(path,data):
    path=Path(path);tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix=".recovery-",delete=False) as f:
            tmp=Path(f.name);f.write(data);f.flush();os.fsync(f.fileno())
        tmp.replace(path)
    except OSError:raise ReportError("checkpoint write failed") from None
    finally:
        if tmp is not None:tmp.unlink(missing_ok=True)

def minimal(rows):
    result=[]
    for r in rows:
        if not isinstance(r,dict) or not isinstance(r.get("name"),str):raise ReportError("invalid recovery row")
        record={"name":r["name"],"write_enabled":r.get("write_enabled",False),"pending":r.get("pending",[]),"seen":r.get("seen",{})}
        if type(record["write_enabled"]) is not bool or not isinstance(record["pending"],list) or not isinstance(record["seen"],dict):raise ReportError("invalid recovery fields")
        if not all(isinstance(x,list) and len(x)==19 for x in record["pending"]):raise ReportError("invalid pending row")
        if not all(isinstance(u,str) and isinstance(t,str) for u,t in record["seen"].items()):raise ReportError("invalid seen")
        result.append(record)
    return result

def write_recovery(path,rows,key):
    if key is None:raise ReportError("missing recovery key")
    atomic_bytes(path,key.encrypt(json.dumps(minimal(rows),ensure_ascii=False,separators=(",",":")).encode("utf-8")))

def read_recovery(path,key):
    if key is None:raise ReportError("missing recovery key")
    try:
        data=json.loads(key.decrypt(Path(path).read_bytes()))
        if not isinstance(data,list) or any(not isinstance(r,dict) or set(r)!=set(FIELDS) for r in data):raise ReportError("invalid recovery schema")
        return minimal(data)
    except (OSError,InvalidToken,ValueError,TypeError):raise ReportError("recovery authentication or read failed") from None

def error_type(value):
    # Never output arbitrary exception text, URLs, titles, candidate IDs, or tracebacks.
    v=str(value)
    if v in FIXED_ERRORS:return v
    if re.fullmatch(r"상세 접근 차단으로 \d+건 미조회",v):return "상세 접근 차단"
    m=re.search(r"\bHTTP ([1-5]\d\d)\b",v)
    if m:return "HTTP "+m[1]
    for name in ERROR_TYPES:
        if re.search(r"\b"+re.escape(name)+r"\b",v):return name
    return "기타 오류"

def aggregate(row,source):
    r={"name":source,"status":row.get("status") if row.get("status") in STATUSES else "실행 오류"}
    r.update({k:row[k] if type(row.get(k)) is int and row[k]>=0 else 0 for k in COUNTS})
    r.update({k:len(row.get(k,[])) if isinstance(row.get(k),list) else 0 for k in ("review","pending","dropped")})
    errors=row.get("errors",[])
    if row.get("final_verification_error"):errors=[*errors,row["final_verification_error"]]
    r["errors"]=list(dict.fromkeys(error_type(x) for x in errors)) if isinstance(errors,list) else ["기타 오류"]
    return r

def verify(folder,matrix):
    """0 when every planned source reported and at least one was really checked, else 3.

    matrix is the plan job's output, so a missing or unreadable report never passes."""
    planned=[str(x["id"]) for x in json.loads(matrix)["include"]]
    statuses={}
    for i in planned:
        try:statuses[i]=json.loads((Path(folder)/f"platform-status-{i}.json").read_text(encoding="utf-8"))
        except (OSError,ValueError):pass
    checked=sum("부분 확인" in s for s in statuses.values())
    print(f"보고된 출처 {len(statuses)}/{len(planned)}; 확인된 출처 {checked}/{len(planned)}")
    return 0 if checked and len(statuses)==len(planned) else 3

def summarize(path,source,status_out=None):
    rows=json.loads(Path(path).read_text()) if Path(path).exists() else []
    safe=[aggregate(r,source) for r in rows if isinstance(r,dict)] or [aggregate({"errors":["ReportError"]},source)]
    if status_out:Path(status_out).write_text(json.dumps([r["status"] for r in safe],ensure_ascii=False),encoding="utf-8")
    for r in safe:print("RESULT",json.dumps(r,ensure_ascii=False))
    keys=("name","status","detail_links","known_skipped","details","found","saved","duplicates","review","pending","dropped")
    out=["|출처|상태|링크|기존 제외|상세|후보|저장|중복|검토|미저장|복구 종료|","|"+"---|"*len(keys)]
    for r in safe:
        out.append("|"+"|".join(str(r[k]) for k in keys)+"|")
        out.append("\n오류 유형: "+("; ".join(r["errors"]) or "없음"))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as f:f.write("\n".join(out)+"\n")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("command",choices=("check-key","check","summarize","verify"))
    p.add_argument("--path",type=Path)
    p.add_argument("--source")
    p.add_argument("--status-out",type=Path)
    a=p.parse_args()
    try:
        if a.command=="check-key":load_key(required=True);return 0
        if a.command=="check":
            rows=read_recovery(a.path,load_key(required=True))
            if not rows or any(r["name"]!=a.source for r in rows):raise ReportError("wrong source")
            return 0 if any(r["write_enabled"] for r in rows) else 2
        if a.command=="verify":return verify(a.path,os.environ["MATRIX"])
        summarize(a.path,a.source,a.status_out);return 0
    except Exception:
        print("보고서 처리 오류",file=sys.stderr);return 3
if __name__=="__main__":sys.exit(main())
