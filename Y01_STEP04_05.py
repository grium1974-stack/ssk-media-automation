"""Offline TEST ONLY renderer. No upload, network, or production mode.
Run: python Y01_STEP04_05.py --out ./y01_test
Requires ffmpeg, ffprobe, Pillow, Korean font; optional espeak Korean test voice.
"""
import argparse, json, subprocess, tempfile, shutil, wave, re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

def run(*args):
    return subprocess.check_output([str(x) for x in args], stderr=subprocess.PIPE)
def probe(p):
    return json.loads(run('ffprobe','-v','error','-show_streams','-show_format','-of','json',p))
WORDS={'PAGASA':'파가사','PNA':'피엔에이','Manila':'마닐라','Cebu':'세부','Kanlaon':'칸라온','BI':'필리핀 이민국'}
def normalize(s):
    return re.sub(r'\b(?:'+ '|'.join(WORDS)+r')\b',lambda m:WORDS[m[0]],s)
class Voice:
    def synthesize(self,text,path): raise NotImplementedError
class EspeakTest(Voice):
    def synthesize(self,text,path):
        run('espeak','-v','ko','-s','145','-w',path,normalize(text))
class SilentTest(Voice):
    def synthesize(self,text,path):
        with wave.open(str(path),'wb') as f:
            f.setparams((1,2,48000,0,'NONE','not compressed')); f.writeframes(b'\0\0'*96000)
def stamp(ms):
    h,r=divmod(ms,3600000); m,r=divmod(r,60000); s,x=divmod(r,1000); return f'{h:02}:{m:02}:{s:02},{x:03}'
def render(out,mode,voice,font):
    w,h=(1080,1920) if mode=='short' else (1920,1080)
    lines=['필리핀 뉴스 영상 제작 테스트입니다.','마닐라와 세부의 발음 및 자막을 확인합니다.','실제 뉴스가 아니며 공개 발행하지 않습니다.']
    with tempfile.TemporaryDirectory() as tmp:
        t=Path(tmp); clips=[]; cues=[]; samples=0
        for i,line in enumerate(lines):
            raw=t/f'{i}_raw.wav'; wav=t/f'{i}.wav'; png=t/f'{i}.png'; clip=t/f'{i}.mp4'
            voice.synthesize(line,raw)
            run('ffmpeg','-v','error','-y','-i',raw,'-ar','48000','-ac','1','-c:a','pcm_s16le',wav)
            with wave.open(str(wav),'rb') as f: n=f.getnframes()
            assert n>0
            start=round(samples/48); samples+=n; end=round(samples/48); cues.append(f'{i+1}\n{stamp(start)} --> {stamp(end)}\n{line}\n')
            im=Image.new('RGB',(w,h),'#10243b'); d=ImageDraw.Draw(im)
            def txt(y,s,size,color): d.text((w//2,y),s,font=ImageFont.truetype(font,size),fill=color,anchor='mm')
            txt(int(h*.13),'SS코필TV  |  Y01',52,'#8ee4d2'); txt(int(h*.32),'필리핀 뉴스',90,'white'); txt(int(h*.44),f'테스트 {i+1} / 3',55,'#8ee4d2'); txt(int(h*.62),'실제 뉴스 아님 · TEST ONLY',44,'#ffd078')
            for j in range(0,len(line),19): txt(int(h*.78)+(j//19)*60,line[j:j+19],46,'white')
            im.save(png)
            run('ffmpeg','-v','error','-y','-loop','1','-framerate','25','-i',png,'-i',wav,'-c:v','libx264','-preset','ultrafast','-threads','2','-pix_fmt','yuv420p','-c:a','aac','-ar','48000','-shortest',clip); clips.append(clip)
        listing=t/'list.txt'; listing.write_text(''.join(f"file '{p.name}'\n" for p in clips)); target=out/f'Y01_{mode}_TEST.mp4'
        run('ffmpeg','-v','error','-y','-f','concat','-safe','1','-i',listing,'-c','copy','-movflags','+faststart',target)
        p=probe(target); v=next(s for s in p['streams'] if s['codec_type']=='video'); a=next(s for s in p['streams'] if s['codec_type']=='audio'); assert (v['width'],v['height'],v['codec_name'],a['codec_name'],a['sample_rate'])==(w,h,'h264','aac','48000')
        duration=float(p['format']['duration']); assert abs(duration-samples/48000)<.35
        print(json.dumps(dict(mode=mode,width=w,height=h,duration=duration,pcm_seconds=samples/48000,subtitle_end_ms=round(samples/48),voice=type(voice).__name__,publicationAllowed=False)))
        return '\n'.join(cues)
if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--out',type=Path,required=True); ap.add_argument('--voice',choices=['espeak-test','silent'],default='espeak-test'); ap.add_argument('--font',default='/usr/share/fonts/truetype/nanum/NanumSquareRoundB.ttf'); args=ap.parse_args(); args.out.mkdir(parents=True,exist_ok=True)
    voice=EspeakTest() if args.voice=='espeak-test' else SilentTest()
    for mode in ('short','long'): render(args.out,mode,voice,args.font)
