import contextlib, io, unittest
from collector import DB, HEAD, HISTORY, Sheet

class Op:
    def __init__(self,result): self.result=result
    def execute(self,**kw):
        if isinstance(self.result,Exception): raise self.result
        return self.result

class Values:
    def __init__(self,row,number): self.row=row; self.number=number
    def append(self,**kw): return Op({"updates":{"updatedRange":f"'{DB}'!A{self.number}:S{self.number}"}})
    def get(self,**kw): return Op({"values":[self.row]})

class Api:
    def __init__(self,row,number=44,error=None): self.v=Values(row,number); self.error=error; self.requests=[]
    def values(self): return self.v
    def get(self,**kw): return Op({"sheets":[{"properties":{"sheetId":5,"title":"other"}},{"properties":{"sheetId":77,"title":DB}}]})
    def batchUpdate(self,**kw):
        self.requests+=kw["body"]["requests"]; return Op(self.error or {})

def row_with(end,note=""):
    row=["x"]*len(HEAD); row[8]=end; row[17]=note; return row

class DeadlineFormatTests(unittest.TestCase):
    def append(self,row,tab=DB,**kw):
        sheet=Sheet.__new__(Sheet); sheet.id="fake"; sheet.api=Api(row,**kw)
        target=sheet.append_verified(tab,"A:S",row)
        return target,sheet.api.requests
    def pattern(self,row):
        return self.append(row)[1][0]["repeatCell"]["cell"]["userEnteredFormat"]["numberFormat"]["pattern"]
    def test_time(self): self.assertEqual(self.pattern(row_with(46384.99931)),"yyyy-mm-dd hh:mm")
    def test_date_only(self): self.assertEqual(self.pattern(row_with(46387,"마감 시각 미공개")),"yyyy-mm-dd")
    def test_stated_midnight(self): self.assertEqual(self.pattern(row_with(46384.0,"마감 시각 표기 확인")),"yyyy-mm-dd hh:mm")
    def test_only_deadline_cell(self):
        r=self.append(row_with(46387))[1][0]["repeatCell"]
        self.assertEqual(r["range"],{"sheetId":77,"startRowIndex":43,"endRowIndex":44,"startColumnIndex":8,"endColumnIndex":9})
        self.assertEqual(r["fields"],"userEnteredFormat.numberFormat")
    def test_text_deadline_and_history_untouched(self):
        self.assertEqual(self.append(row_with("수시"))[1],[])
        self.assertEqual(self.append(["t"]*8+[1],tab=HISTORY)[1],[])
    def test_format_error_does_not_fail_saved_row(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(self.append(row_with(46387),error=RuntimeError("x"))[0])

if __name__=="__main__": unittest.main()
