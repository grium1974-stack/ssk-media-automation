"""Offline analytics and export contract. No network, publishing or credentials."""
import sqlite3, json, unittest, tempfile, hashlib
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
import Y01_STEP07_FINAL as previous
CHANNEL=previous.CHANNEL
HOLDS=('STEP02','TTS_RIGHTS','OAUTH_LIVE','PERSISTENT_HOSTED_STATE','PRODUCTION_APPROVAL')
FIELDS=('views','watch_minutes','gained','lost','revenue','ad_revenue','subscribers')
def number(v):
    if v is None:return None
    if isinstance(v,bool):raise ValueError('NUMBER')
    n=Decimal(str(v))
    if not n.is_finite() or n<0:raise ValueError('NUMBER')
    return n
class Analytics:
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.execute('CREATE TABLE IF NOT EXISTS daily(day TEXT PRIMARY KEY, payload TEXT NOT NULL)')
    def put(self,row):
        if row.get('channel')!=CHANNEL or row.get('source')!='MOCK':raise ValueError('CHANNEL_OR_SOURCE')
        day=date.fromisoformat(row['day']).isoformat(); clean={'day':day,'channel':CHANNEL,'source':'MOCK'}
        for k in FIELDS+('krw_per_unit',):
            n=number(row.get(k)); clean[k]=str(n) if n is not None else None
        for k in ('views','gained','lost','subscribers'):
            if clean[k] is not None and Decimal(clean[k])%1:raise ValueError('INTEGER')
        clean['currency']=row.get('currency'); clean['fx_source']=row.get('fx_source')
        if clean['currency'] not in (None,'USD','PHP','KRW'):raise ValueError('CURRENCY')
        if any(clean[k] is not None for k in ('revenue','ad_revenue')) and not clean['currency']:raise ValueError('CURRENCY_REQUIRED')
        if clean['krw_per_unit'] is not None and (Decimal(clean['krw_per_unit'])<=0 or not clean['fx_source']):raise ValueError('FX')
        with self.db:self.db.execute('INSERT INTO daily VALUES(?,?) ON CONFLICT(day) DO UPDATE SET payload=excluded.payload',(day,json.dumps(clean)))
    def report(self,start,end):
        a,b=date.fromisoformat(start),date.fromisoformat(end)
        if b<a or (b-a).days>366:raise ValueError('RANGE')
        rows=[json.loads(x[0]) for x in self.db.execute('SELECT payload FROM daily WHERE day BETWEEN ? AND ? ORDER BY day',(start,end))]; expected=(b-a).days+1
        def total(k):return sum((Decimal(r[k]) for r in rows),Decimal(0)) if len(rows)==expected and all(r[k] is not None for r in rows) else None
        out={k:total(k) for k in FIELDS if k!='subscribers'}
        currencies={r['currency'] for r in rows}; currency=next(iter(currencies)) if len(currencies)==1 else None
        if not currency:out['revenue']=out['ad_revenue']=None
        out['rpm']=out['revenue']*1000/out['views'] if out['revenue'] is not None and out['views'] else None
        out['net_subscribers']=out['gained']-out['lost'] if out['gained'] is not None and out['lost'] is not None else None
        out['subscribers']=Decimal(rows[-1]['subscribers']) if rows and rows[-1]['day']==end and rows[-1]['subscribers'] is not None else None
        out['revenue_krw']=sum((Decimal(r['revenue'])*(Decimal(1) if r['currency']=='KRW' else Decimal(r['krw_per_unit'])) for r in rows),Decimal(0)) if len(rows)==expected and all(r['revenue'] is not None and (r['currency']=='KRW' or r['krw_per_unit'] is not None) for r in rows) else None
        return dict(out,channel=CHANNEL,currency=currency,days_present=len(rows),days_expected=expected,test_only=True,publicationAllowed=False)
    def period(self,day,kind):
        d=date.fromisoformat(day)
        if kind=='daily':a=b=d
        elif kind=='weekly':a=d-timedelta(days=d.weekday());b=a+timedelta(days=6)
        elif kind=='monthly':a=d.replace(day=1);b=(a.replace(day=28)+timedelta(days=4)).replace(day=1)-timedelta(days=1)
        else:raise ValueError('PERIOD')
        return self.report(a.isoformat(),b.isoformat())
def social_packet(video_id,title):
    if not video_id.startswith('MOCK-') or not title.strip():raise ValueError('MOCK_ONLY')
    return {'channel':CHANNEL,'video_id':video_id,'title':title,'targets':['CT01','CT03','CT08'],'idempotency_key':hashlib.sha256((CHANNEL+':'+video_id).encode()).hexdigest(),'status':'HOLD','publicationAllowed':False,'url':None,'holds':HOLDS}
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.a=Analytics(Path(self.tmp.name)/'test.db');self.addCleanup(self.a.db.close)
        self.r=dict(channel=CHANNEL,source='MOCK',day='2026-12-28',views=1000,watch_minutes=500,gained=10,lost=2,revenue=2,ad_revenue=1.5,subscribers=100,currency='USD',krw_per_unit=1400,fx_source='FIXTURE')
    def put(self,**kw):self.a.put(dict(self.r,**kw))
    def report(self):return self.a.period(self.r['day'],'daily')
    def test_rpm(self):self.put();self.assertEqual(self.report()['rpm'],2)
    def test_krw(self):self.put();self.assertEqual(self.report()['revenue_krw'],2800)
    def test_net(self):self.put();self.assertEqual(self.report()['net_subscribers'],8)
    def test_missing(self):self.put(revenue=None);self.assertIsNone(self.report()['rpm'])
    def test_zero(self):self.put(views=0);self.assertIsNone(self.report()['rpm'])
    def test_channel(self):self.assertRaises(ValueError,self.put,channel='wrong')
    def test_source(self):self.assertRaises(ValueError,self.put,source='LIVE')
    def test_upsert(self):self.put();self.put(views=2000);self.assertEqual(self.report()['views'],2000)
    def test_week(self):self.put();self.assertIsNone(self.a.period(self.r['day'],'weekly')['views'])
    def test_month(self):self.put();self.assertEqual(self.a.period(self.r['day'],'monthly')['days_expected'],31)
    def test_fx_missing(self):self.put(krw_per_unit=None);self.assertIsNone(self.report()['revenue_krw'])
    def test_social(self):self.assertFalse(social_packet('MOCK-1','test')['publicationAllowed']);self.assertRaises(ValueError,social_packet,'real','test')
    def test_week_complete(self):
        for i in range(7):self.put(day=(date(2026,12,28)+timedelta(days=i)).isoformat(),subscribers=100+i)
        r=self.a.period(self.r['day'],'weekly');self.assertEqual(r['views'],7000);self.assertEqual(r['subscribers'],106);self.assertEqual(r['rpm'],2)
if __name__=='__main__':unittest.main(verbosity=2)
