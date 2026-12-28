"""Offline scheduler only. No network, no upload, no production activation.
Persistent SQLite requires a persistent local volume; GitHub hosted runners do not provide one.
"""
import argparse, json, sqlite3, tempfile, unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
import Y01_STEP07_FINAL as previous
CHANNEL='UCp-o3Xorq5Ch9Qcfzz8BhfQ'
assert CHANNEL == previous.CHANNEL
PHT=ZoneInfo('Asia/Manila')
HOLDS=('STEP02','TTS_RIGHTS','OAUTH_LIVE','PERSISTENT_HOSTED_STATE','PRODUCTION_APPROVAL')
class Hold(ValueError): pass

def slots(now):
    if now.tzinfo is None: raise Hold('TIMEZONE')
    local=now.astimezone(PHT); day=local.date(); result=[]
    for mode,hour in [('SHORT',18),('LONG',20)]:
        if mode=='LONG' and day.weekday()!=6: continue
        publish=datetime.combine(day,datetime.min.time(),PHT).replace(hour=hour)
        if publish-timedelta(hours=1)<=local<publish-timedelta(minutes=15):
            result.append((f'{day}:{mode}',mode,publish.astimezone(timezone.utc)))
    return result

class Ledger:
    def __init__(self,path):
        self.db=sqlite3.connect(path,timeout=10,isolation_level=None)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''CREATE TABLE IF NOT EXISTS schedule(id TEXT PRIMARY KEY, mode TEXT, planned TEXT, state TEXT, attempts INTEGER, reserved INTEGER, month TEXT, updated TEXT); CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY, id TEXT, state TEXT, at TEXT);''')
    def close(self): self.db.close()
    def claim(self,now,mode,minutes=10):
        if type(minutes) is not int or not 1<=minutes<=15: raise Hold('BUDGET_INPUT')
        options=[x for x in slots(now) if x[1]==mode]
        if not options: raise Hold('OUTSIDE_WINDOW')
        key,mode,planned=options[0]; month=now.astimezone(PHT).strftime('%Y-%m'); stamp=now.isoformat()
        self.db.execute('BEGIN IMMEDIATE')
        try:
            row=self.db.execute('SELECT state,attempts FROM schedule WHERE id=?',(key,)).fetchone()
            if row and (row[0]!='RETRY_SAFE' or row[1]>=2): raise Hold('DUPLICATE_OR_UNCERTAIN')
            if self.db.execute("SELECT 1 FROM schedule WHERE state IN ('RUNNING','UNKNOWN') LIMIT 1").fetchone(): raise Hold('ACTIVE_OR_UNKNOWN')
            used=self.db.execute('SELECT COALESCE(SUM(reserved),0) FROM schedule WHERE month=?',(month,)).fetchone()[0]
            if used+minutes>300: raise Hold('LOCAL_BUDGET')
            if row: self.db.execute("UPDATE schedule SET state='RUNNING',attempts=attempts+1,reserved=reserved+?,updated=? WHERE id=?",(minutes,stamp,key))
            else: self.db.execute('INSERT INTO schedule VALUES(?,?,?,?,?,?,?,?)',(key,mode,planned.isoformat(),'RUNNING',1,minutes,month,stamp))
            self.db.execute('INSERT INTO audit(id,state,at) VALUES(?,?,?)',(key,'RUNNING',stamp)); self.db.commit(); return key,planned
        except Exception: self.db.rollback(); raise
    def finish(self,key,state,now):
        if state not in ('MOCK_DONE','RETRY_SAFE','UNKNOWN'): raise Hold('STATE')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            cur=self.db.execute("UPDATE schedule SET state=?,updated=? WHERE id=? AND state='RUNNING'",(state,now.isoformat(),key))
            if cur.rowcount!=1: raise Hold('NOT_RUNNING')
            self.db.execute('INSERT INTO audit(id,state,at) VALUES(?,?,?)',(key,state,now.isoformat())); self.db.commit()
        except Exception: self.db.rollback(); raise
    def recover(self,now):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            for key,stamp in self.db.execute("SELECT id,updated FROM schedule WHERE state='RUNNING'").fetchall():
                if now-datetime.fromisoformat(stamp)>timedelta(minutes=20):
                    self.db.execute("UPDATE schedule SET state='UNKNOWN',updated=? WHERE id=?",(now.isoformat(),key)); self.db.execute('INSERT INTO audit(id,state,at) VALUES(?,?,?)',(key,'UNKNOWN',now.isoformat()))
            self.db.commit()
        except Exception: self.db.rollback(); raise

def simulate_slot(ledger,now,mode,video,draft,events,api,jobdb,*,live=False):
    if live is not False: raise Hold('PRODUCTION_LOCK')
    if type(api) is not previous.MockAPI or api.mine()!=CHANNEL: raise Hold('CHANNEL_LOCK')
    previous.validate(draft)
    if draft['mode']!=mode: raise Hold('MODE_MISMATCH')
    key,planned=ledger.claim(now,mode)
    try:
        result=previous.simulate(jobdb,api,draft,video,key,events,planned,now)
    except Exception:
        ledger.finish(key,'UNKNOWN',now); raise
    ledger.finish(key,'MOCK_DONE',now)
    return {**result,'holds':HOLDS,'live':False}

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.path=Path(self.tmp.name)/'ledger.db'; self.l=Ledger(self.path); self.addCleanup(self.l.close); self.now=datetime(2026,12,28,9,0,tzinfo=timezone.utc)
    def test_short(self): self.assertEqual(slots(self.now)[0][2].hour,10)
    def test_long(self): self.assertEqual(slots(datetime(2027,1,3,11,tzinfo=timezone.utc))[0][1],'LONG')
    def test_late(self): self.assertEqual(slots(self.now+timedelta(minutes=46)),[])
    def test_persistence(self):
        k,_=self.l.claim(self.now,'SHORT'); self.l.finish(k,'MOCK_DONE',self.now); other=Ledger(self.path); self.addCleanup(other.close); self.assertRaises(Hold,other.claim,self.now,'SHORT')
    def test_concurrent(self):
        self.l.claim(self.now,'SHORT'); other=Ledger(self.path); self.addCleanup(other.close); self.assertRaises(Hold,other.claim,self.now,'SHORT')
    def test_retry(self):
        k,_=self.l.claim(self.now,'SHORT'); self.l.finish(k,'RETRY_SAFE',self.now); self.l.claim(self.now,'SHORT'); self.l.finish(k,'RETRY_SAFE',self.now); self.assertRaises(Hold,self.l.claim,self.now,'SHORT')
    def test_unknown(self):
        self.l.claim(self.now,'SHORT'); self.l.recover(self.now+timedelta(minutes=21)); self.assertEqual(self.l.db.execute('SELECT state FROM schedule').fetchone()[0],'UNKNOWN'); self.assertRaises(Hold,self.l.claim,self.now,'SHORT')
    def test_budget(self):
        self.l.db.execute("INSERT INTO schedule VALUES('old','SHORT','','MOCK_DONE',1,295,'2026-12','')"); self.assertRaises(Hold,self.l.claim,self.now,'SHORT')
    def test_integration(self):
        p=Path(self.tmp.name)/'fixture.mp4'; p.write_bytes(b'fake video'); db=sqlite3.connect(':memory:'); self.addCleanup(db.close); api=previous.MockAPI(); args=(self.l,self.now,'SHORT',p,previous.fixture(),['a','b','c'],api,db); self.assertRaises(Hold,simulate_slot,*args,live=True); result=simulate_slot(*args); self.assertEqual(result['actualUploads'],0); self.assertFalse(result['publicationAllowed']); self.assertEqual(api.calls,1)
    def test_wrong_channel(self):
        self.assertRaises(Hold,simulate_slot,self.l,self.now,'SHORT',None,previous.fixture(),[],previous.MockAPI('wrong'),None)
if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--self-test',action='store_true'); a=p.parse_args()
    if a.self_test: unittest.main(argv=['self-test'],verbosity=2)
    else: p.error('offline self-test only; no production entry point')
