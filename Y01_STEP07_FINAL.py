"""Offline integration only. Requires unchanged Y01_STEP04_05.py beside this file.
Run python Y01_STEP07_FINAL.py --self-test. No network client or live mode.
"""
import argparse, json, hashlib, sqlite3, tempfile, unittest, subprocess, wave
from pathlib import Path
from datetime import datetime, timezone, timedelta
import Y01_STEP04_05 as media
from PIL import Image, ImageDraw, ImageFont
CHANNEL='UCp-o3Xorq5Ch9Qcfzz8BhfQ'
FONT='/usr/share/fonts/truetype/nanum/NanumSquareRoundB.ttf'
class Hold(ValueError): pass

def validate(d):
    if d.get('publicationAllowed') is not False or d.get('status')!='EDITOR_REVIEW_REQUIRED': raise Hold('DRAFT_LOCK')
    if d.get('mode') not in ('SHORT','LONG'): raise Hold('MODE')
    for k in ('title','description','script','srt'):
        if not isinstance(d.get(k),str) or not d[k].strip(): raise Hold(k)
    if len(d['title'])>100 or len(d['description'].encode())>5000: raise Hold('SEO')
    if not isinstance(d.get('tags'),list) or not all(isinstance(x,str) for x in d['tags']) or len(','.join(d['tags']))>500: raise Hold('TAGS')
    if not isinstance(d.get('hashtags'),list) or not 3<=len(d['hashtags'])<=5 or not all(isinstance(x,str) and x.startswith('#') for x in d['hashtags']): raise Hold('HASHTAGS')
    if not isinstance(d.get('thumbnail'),list) or len(d['thumbnail'])!=2 or not all(isinstance(x,str) for x in d['thumbnail']): raise Hold('THUMBNAIL')
    lines=d['script'].splitlines(); lo,hi=(45,60) if d['mode']=='SHORT' else (300,480)
    if not isinstance(d.get('duration'),int) or not lo<=d['duration']<=hi or not 1<=len(lines)<=160 or any(not x.strip() or len(x)>250 for x in lines): raise Hold('SCRIPT')
    return lines

def render(d,out,voice=None,font=FONT):
    lines=validate(d); voice=voice or media.SilentTest()
    if type(voice) not in (media.SilentTest,media.EspeakTest): raise Hold('TEST_VOICE_ONLY')
    out=Path(out); out.mkdir(parents=True,exist_ok=True); w,h=(1080,1920) if d['mode']=='SHORT' else (1920,1080)
    with tempfile.TemporaryDirectory() as tmp:
        t=Path(tmp); clips=[]; cues=[]; elapsed=0
        for i,line in enumerate(lines):
            raw=t/f'{i}.wav'; pcm=t/f'{i}p.wav'; png=t/f'{i}.png'; clip=t/f'{i}.mp4'
            voice.synthesize(line,raw); media.run('ffmpeg','-v','error','-y','-i',raw,'-ar','48000','-ac','1','-c:a','pcm_s16le',pcm)
            with wave.open(str(pcm),'rb') as f: n=f.getnframes()
            if n<=0: raise Hold('EMPTY_AUDIO')
            start=round(elapsed/48); elapsed+=n; end=round(elapsed/48)
            cues.append(f'{i+1}\n{media.stamp(start)} --> {media.stamp(end)}\n{line}\n')
            im=Image.new('RGB',(w,h),'#10243b'); draw=ImageDraw.Draw(im)
            def txt(y,s,size): draw.text((w//2,y),s,font=ImageFont.truetype(font,size),fill='white',anchor='mm')
            txt(h//6,'SS코필TV | Y01 | TEST ONLY',42)
            for j in range(0,len(line),18): txt(h//3+(j//18)*45,line[j:j+18],36)
            im.save(png); media.run('ffmpeg','-v','error','-y','-loop','1','-framerate','25','-i',png,'-i',pcm,'-c:v','libx264','-preset','ultrafast','-threads','2','-pix_fmt','yuv420p','-c:a','aac','-shortest',clip); clips.append(clip)
        listing=t/'list.txt'; listing.write_text(''.join(f"file '{p.name}'\n" for p in clips)); target=out/'Y01_TEST.mp4'; media.run('ffmpeg','-v','error','-y','-f','concat','-safe','1','-i',listing,'-c','copy',target)
        srt=out/'Y01_TEST.srt'; srt.write_text('\n'.join(cues),encoding='utf-8'); p=media.probe(target); v=next(x for x in p['streams'] if x['codec_type']=='video'); a=next(x for x in p['streams'] if x['codec_type']=='audio'); duration=float(p['format']['duration'])
        if (v['width'],v['height'],v['codec_name'],a['codec_name'])!=(w,h,'h264','aac') or abs(duration-elapsed/48000)>.1: raise Hold('MEDIA_CHECK')
        return target,srt,duration

class MockAPI:
    def __init__(self,channel=CHANNEL): self.channel=channel; self.calls=0
    def mine(self): return self.channel
    def insert(self,payload):
        if payload['privacyStatus']!='private' or 'publishAt' in payload: raise Hold('PUBLIC_LOCK')
        self.calls+=1; return 'MOCK-'+str(self.calls)

def simulate(db,api,d,video,content_id,events,when,now):
    validate(d)
    if type(api) is not MockAPI or api.mine()!=CHANNEL: raise Hold('CHANNEL_LOCK')
    if not content_id or len(events)!=3 or len(set(events))!=3 or not all(isinstance(e,str) and e for e in events): raise Hold('EVENTS')
    if when.tzinfo is None or now.tzinfo is None or when<=now: raise Hold('SCHEDULE')
    sha=hashlib.sha256(Path(video).read_bytes()).hexdigest(); db.execute('CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,sha TEXT UNIQUE,events TEXT,created TEXT,state TEXT,video_id TEXT,planned TEXT)'); db.commit()
    db.execute('BEGIN IMMEDIATE')
    try:
        for row in db.execute('SELECT id,sha,events,created,state FROM jobs'):
            if row[0]==content_id or row[1]==sha or row[4]=='PENDING' or (datetime.fromisoformat(row[3])>=now-timedelta(days=14) and set(events)&set(json.loads(row[2]))): raise Hold('DUPLICATE_OR_PENDING')
        db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?)',(content_id,sha,json.dumps(events),now.isoformat(),'PENDING',None,when.isoformat())); db.commit()
    except Exception: db.rollback(); raise
    vid=api.insert({'privacyStatus':'private','title':d['title']}); db.execute('UPDATE jobs SET state=?,video_id=? WHERE id=?',('MOCK_DONE',vid,content_id)); db.commit()
    return {'channelId':CHANNEL,'videoId':vid,'plannedAt':when.isoformat(),'publicationAllowed':False,'actualUploads':0,'holds':['STEP02','TTS_RIGHTS','OAUTH_LIVE'],'analytics':{'views':None,'subscribers':None,'estimatedRevenue':None,'currency':None,'status':'NOT_CONNECTED'}}

def fixture():
    return dict(status='EDITOR_REVIEW_REQUIRED',mode='SHORT',duration=54,title='가상 뉴스',description='테스트 전용',tags=['테스트'],hashtags=['#가상','#뉴스','#테스트'],thumbnail=['가상','테스트'],script='가상 교통 안내입니다.\n가상 기상 안내입니다.\n가상 생활 안내입니다.',srt='fixture',publicationAllowed=False)

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.p=Path(self.tmp.name); self.v=self.p/'fake.mp4'; self.v.write_bytes(b'fixture'); self.db=sqlite3.connect(':memory:'); self.addCleanup(self.db.close); self.api=MockAPI(); self.now=datetime.now(timezone.utc)
    def go(self,**kw):
        args=dict(db=self.db,api=self.api,d=fixture(),video=self.v,content_id='test1',events=['a','b','c'],when=self.now+timedelta(hours=1),now=self.now); args.update(kw); return simulate(**args)
    def test_mock(self): self.assertEqual(self.go()['actualUploads'],0); self.assertEqual(self.api.calls,1)
    def test_channel(self): self.assertRaises(Hold,self.go,api=MockAPI('wrong'))
    def test_past(self): self.assertRaises(Hold,self.go,when=self.now)
    def test_duplicate(self): self.go(); self.assertRaises(Hold,self.go,content_id='test2'); self.assertEqual(self.api.calls,1)
    def test_event(self): self.go(); self.v.write_bytes(b'other'); self.assertRaises(Hold,self.go,content_id='test2',events=['a','d','e'])
    def test_lock(self): self.assertRaises(Hold,self.go,d={**fixture(),'publicationAllowed':True})
    def test_pending(self): self.go(); self.db.execute("UPDATE jobs SET state='PENDING'"); self.db.commit(); self.v.write_bytes(b'other'); self.assertRaises(Hold,self.go,content_id='test2',events=['d','e','f'])
    def test_metrics(self): self.assertIsNone(self.go()['analytics']['estimatedRevenue'])
    def test_render(self):
        v,s,d=render(fixture(),self.p); self.assertTrue(v.exists()); self.assertIn('00:00:06,000',s.read_text()); self.assertLess(abs(d-6),.1); self.assertEqual(self.go(video=v)['actualUploads'],0)
if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--self-test',action='store_true'); ap.add_argument('--draft',type=Path); ap.add_argument('--out',type=Path); a=ap.parse_args()
    if a.self_test: unittest.main(argv=['self-test'],verbosity=2)
    elif a.draft and a.out:
        v,s,d=render(json.loads(a.draft.read_text()),a.out); print(json.dumps({'video':str(v),'srt':str(s),'duration':d,'publicationAllowed':False}))
    else: ap.error('use --self-test or --draft JSON --out DIRECTORY')
