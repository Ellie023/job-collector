"""One-source storage test: save real candidates, then replay and expect no new row.

Writes only to the job DB. Never touches the coverage or history sheets, so the source is
not marked as collected for the week.
"""
import argparse
import json
import sys
import deep_collector as d

MAX_ROWS = 10


def run(src, args, db):
    first = d.collect_source(src, args)
    rows = first["candidates"]
    print("collected", first["status"], len(rows), first["reason"], flush=True)
    if first["status"] != "검색 성공" or not 0 < len(rows) <= MAX_ROWS:
        print("STOP: unexpected collection result, nothing written"); return 1
    count = lambda: sum(len(r) > 1 and r[1] == src["company"] for r in db.read(d.DB, "A:S")[1:])
    before = count(); saved = 0
    for row in rows:
        new = db.save(row); saved += new
        print("SAVED" if new else "DUPLICATE", json.dumps([row[1], row[3], row[4]], ensure_ascii=False), flush=True)
    middle = count()
    again = d.collect_source(src, args, db)
    after = count()
    print(f"company rows before {before}, after save {middle}, after replay {after}; saved {saved}; replay saved {again['saved']} duplicates {again['duplicates']} {again['status']}", flush=True)
    ok = middle == before + saved and after == middle and again["saved"] == 0 and not again["store_error"]
    print("PASS" if ok else "FAIL"); return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("source"); a = ap.parse_args()
    src = next(s for s in json.loads((d.ROOT/"deep_sources.json").read_text()) if s["company"] == a.source)
    args = argparse.Namespace(browser=True, max_pages=3, max_details=100, source_seconds=240)
    try: sys.exit(run(src, args, d.DeepSheet()))
    except Exception as exc:
        print("ERROR " + d.db_error(exc)); sys.exit(1)
