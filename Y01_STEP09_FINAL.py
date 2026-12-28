"""Offline seven-day integration audit; no network or production entry point."""
import tempfile, sqlite3, json
from pathlib import Path
from datetime import datetime, timedelta, timezone
import Y01_STEP08_FINAL as s
import Y01_STEP07_FINAL as p

def audit(root):
    root=Path(root); start=datetime(2026,12,28,9,tzinfo=timezone.utc); api=p.MockAPI(); checks=[]
    def check(name, condition):
        assert condition,name
        checks.append(name)
    def blocked(fn):
        try: fn()
        except (s.Hold,p.Hold): return True
        return False
    for i in range(7):
        now=start+timedelta(days=i)
        for mode in (['SHORT','LONG'] if i==6 else ['SHORT']):
            t=now+timedelta(hours=2 if mode=='LONG' else 0); key=f'{i}-{mode}'
            video=root/(key+'.mp4'); video.write_bytes(('fixture '+key).encode())
            draft=p.fixture(); draft.update(mode=mode,duration=360 if mode=='LONG' else 54)
            ledger=s.Ledger(root/'schedule.db'); db=sqlite3.connect(root/'jobs.db')
            result=s.simulate_slot(ledger,t,mode,video,draft,[key+str(j) for j in range(3)],api,db)
            check(key,result['actualUploads']==0 and result['publicationAllowed'] is False and result['channelId']==s.CHANNEL)
            ledger.close(); db.close()
    ledger=s.Ledger(root/'schedule.db'); db=sqlite3.connect(root/'jobs.db')
    check('persistent eight jobs',db.execute('select count(*) from jobs').fetchone()[0]==8)
    check('persistent eight slots',ledger.db.execute("select count(*) from schedule where state='MOCK_DONE'").fetchone()[0]==8)
    check('duplicate after reopen',blocked(lambda:ledger.claim(start,'SHORT')))
    check('budget 80 reserved',ledger.db.execute('select sum(reserved) from schedule').fetchone()[0]==80)
    nextday=start+timedelta(days=7); k,_=ledger.claim(nextday,'SHORT'); ledger.finish(k,'RETRY_SAFE',nextday); ledger.claim(nextday,'SHORT'); ledger.recover(nextday+timedelta(minutes=21))
    check('unknown recovery',ledger.db.execute('select state from schedule where id=?',(k,)).fetchone()[0]=='UNKNOWN')
    check('unknown blocks next day',blocked(lambda:ledger.claim(nextday+timedelta(days=1),'SHORT')))
    check('mock only',api.calls==8)
    ledger.close(); db.close()
    return dict(checks=checks,passed=len(checks),simulated_days=7,mock_uploads=api.calls,actual_uploads=0,publicationAllowed=False,holds=s.HOLDS)
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp: print(json.dumps(audit(tmp),indent=2))
