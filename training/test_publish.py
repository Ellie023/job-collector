import json, tempfile, unittest
from pathlib import Path
from training.publish import GROUPS, render

def result(source, live=()):
    return {"source":source,"primary_status":"evidence","primary_gaps":[],"live_signals":list(live),"closed_signals":0,"pages":[]}

SIGNAL={"state":"open","start":"2026-12-03","end":"2026-12-30","context":["클라우드 | 과정"],"text":"","reason":"","url":"https://example.com/a"}

class PublishTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir=Path(tmp.name)
    def put(self, group, results, expected=None):
        folder=self.dir/f"training-{group}-report"; folder.mkdir()
        (folder/f"{group}.json").write_text(json.dumps({"started_at":"2026-12-25T18:04:00+00:00","expected_sources":expected or [r["source"] for r in results],"results":results}),encoding="utf-8")
    def test_all_groups_and_signals_are_listed(self):
        for g in GROUPS: self.put(g,[result(g,[SIGNAL] if g=="bootcamp" else [])])
        text=render(self.dir,"https://example.com/run")
        self.assertIn("검토할 모집 신호: 1건",text); self.assertIn("보고서 없는 그룹: 없음",text)
        self.assertIn("2026-12-03 ~ 2026-12-30: 클라우드 \\| 과정",text)
        self.assertIn("수집 시작: 2026-12-26 03:04 KST",text)
        for name in GROUPS.values(): self.assertIn(f"## {name}",text)
    def test_missing_or_broken_report_is_not_reported_as_no_openings(self):
        self.put("bootcamp",[result("a")])
        broken=self.dir/"x"; broken.mkdir(); (broken/"career.json").write_text("{",encoding="utf-8")
        text=render(self.dir)
        self.assertIn("보고서 없는 그룹: 반도체 교육, 개발 일경험, CJ Careers",text)
        self.assertEqual(text.count("모집 여부 미확인."),3)
    def test_unfinished_sources_are_named(self):
        self.put("bootcamp",[result("a")],["a","b"])
        self.assertIn("확인하지 못한 출처: b",render(self.dir))

if __name__=="__main__": unittest.main()
