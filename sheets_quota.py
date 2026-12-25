"""Keep every Google Sheets call inside the per-minute quota shared by all collectors.

Google allows 60 reads and 60 writes a minute per account. One saved posting costs
about three reads and two writes, so a large source runs into the limit by itself.
"""
import time
from collections import deque

WINDOW=60; LIMIT=50  # Below 60: another collector job may use the same account.
RETRY_WAITS=(61,61,61)

class Quota:
    def __init__(self,limit=LIMIT,window=WINDOW):
        self.limit=limit; self.window=window; self.sent={"read":deque(),"write":deque()}
        self.waited=0.0  # Seconds spent waiting, so per-source time limits can leave it out.
    def sleep(self,seconds):
        time.sleep(seconds); self.waited+=seconds
    def take(self,kind):
        sent=self.sent[kind]
        while True:
            t=time.monotonic()
            while sent and t-sent[0]>=self.window: sent.popleft()
            if len(sent)<self.limit: break
            self.sleep(self.window-(t-sent[0])+.05)
        sent.append(time.monotonic())

QUOTA=Quota()

def run(call,kind,quota=None):
    """Make one Sheets call. Only a 429 is repeated: Google refused it, so nothing was written.

    Any other failure may have reached the sheet and is left to the caller."""
    quota=quota or QUOTA
    for wait in (*RETRY_WAITS,None):
        quota.take(kind)
        try: return call()
        except Exception as exc:
            if getattr(getattr(exc,"resp",None),"status",None)!=429 or wait is None: raise
            quota.sleep(wait)

def request_builder():
    from googleapiclient.http import HttpRequest
    class SheetRequest(HttpRequest):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs)
            self.quota_kind="read" if self.method=="GET" else "write"
        def execute(self,http=None,num_retries=0):
            parent=super()
            return run(lambda:parent.execute(http=http,num_retries=num_retries),self.quota_kind)
    return SheetRequest
