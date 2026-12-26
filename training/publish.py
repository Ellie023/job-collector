"""Combine the group reports of one run into a single readable Markdown file."""
import argparse, json, os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from training.collector import summary

GROUPS={"bootcamp":"부트캠프","semiconductor":"반도체 교육","experience":"개발 일경험","career":"CJ Careers"}
KST=timezone(timedelta(hours=9))

def load(folder, group):
    """The report, or None when it is absent or unreadable."""
    found=sorted(Path(folder).rglob(f"{group}.json"))
    try: return json.loads(found[0].read_text(encoding="utf-8")) if found else None
    except (OSError,ValueError): return None

def kst(stamp):
    try: return datetime.fromisoformat(stamp.replace("Z","+00:00")).astimezone(KST).strftime("%Y-%m-%d %H:%M KST")
    except (AttributeError,ValueError): return "미확인"

def render(folder, run_url="", created=None):
    created=created or datetime.now(KST)
    reports={g:load(folder,g) for g in GROUPS}
    live=sum(len(r["live_signals"]) for d in reports.values() if d for r in d["results"])
    missing=[GROUPS[g] for g,d in reports.items() if not d]
    lines=["# 교육·일경험 수집 결과","",
           f"- 작성: {created.astimezone(KST):%Y-%m-%d %H:%M} KST",
           f"- 실행 기록: {run_url or '미확인'}",
           f"- 검토할 모집 신호: {live}건",
           f"- 보고서 없는 그룹: {', '.join(missing) or '없음'}","",
           "모집 신호는 지원 가능 확정이 아닙니다. 자격·마감·접수 여부는 공식 원문에서 확인하세요. 미확인 출처는 모집 없음이 아닙니다.",""]
    for group,name in GROUPS.items():
        lines+=[f"## {name}",""]
        data=reports[group]
        if not data:
            lines+=["보고서 없음: 수집 실패 또는 중단. 모집 여부 미확인.",""]; continue
        lines+=[f'수집 시작: {kst(data.get("started_at"))}',""]
        done={r["source"] for r in data["results"]}
        left=[s for s in data["expected_sources"] if s not in done]
        if left: lines+=[f"중간에 끝나 확인하지 못한 출처: {', '.join(left)}",""]
        lines+=[summary(data["results"])]
    return "\n".join(lines).rstrip()+"\n"

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--reports",required=True); ap.add_argument("--output",required=True)
    args=ap.parse_args()
    out=Path(args.output); out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(render(args.reports,os.environ.get("RUN_URL","")),encoding="utf-8")
if __name__=="__main__": main()
