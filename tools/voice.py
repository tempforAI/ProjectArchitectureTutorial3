"""Render spoken Mandarin line by line with sample-accurate captions. No music."""
from __future__ import annotations
import argparse, hashlib, json, os, re, tempfile, wave
from pathlib import Path
import numpy as np
import sherpa_onnx as sk

RATE=24000
MODEL_ID='kokoro-int8-multi-lang-v1_1'
MODEL_SHA='6ea79a9e7384721688b715d0fd4075a057559ca98e82b17760ead993918c777c'
# Context entries use this ONNX export's own Bopomofo-derived vocabulary.
# They apply to this course only; e.g. 一行记录 is a row, never 一行人.
OVERRIDES={
    '一行':'ㄧ 4 ㄏ ㄤ 2','每行':'ㄇ ㄟ 3 ㄏ ㄤ 2','两行':'ㄌ 阳 3 ㄏ ㄤ 2','几行':'ㄐ ㄧ 3 ㄏ ㄤ 2',
    '旧行':'ㄐ 又 4 ㄏ ㄤ 2','订单行':'ㄉ 应 4 ㄉ ㄢ 1 ㄏ ㄤ 2','行数':'ㄏ ㄤ 2 ㄕ ㄨ 4',
    '重试':'ㄔ 中 2 ㄕ 十 4','重发':'ㄔ 中 2 ㄈ ㄚ 1','重放':'ㄔ 中 2 ㄈ ㄤ 4','重算':'ㄔ 中 2 ㄙ 万 4',
    '重构':'ㄔ 中 2 ㄍ ㄡ 4','重读':'ㄔ 中 2 ㄉ ㄨ 2','重跑':'ㄔ 中 2 ㄆ ㄠ 3','重连':'ㄔ 中 2 ㄌ 言 2',
    '得先':'ㄉ ㄟ 3 ㄒ 阴 1','就得':'ㄐ 又 4 ㄉ ㄟ 3','都得':'ㄉ ㄡ 1 ㄉ ㄟ 3',
    '还得':'ㄏ ㄞ 2 ㄉ ㄟ 3','得问':'ㄉ ㄟ 3 文 4','得等':'ㄉ ㄟ 2 ㄉ ㄥ 3',
    '得查':'ㄉ ㄟ 3 ㄔ ㄚ 2','得放':'ㄉ ㄟ 3 ㄈ ㄤ 4','非得':'ㄈ ㄟ 1 ㄉ ㄟ 3',
    '应付金额':'应 1 ㄈ ㄨ 4 ㄐ 阴 1 ㄜ 2','应付五百':'应 1 ㄈ ㄨ 4 ㄨ 2 ㄅ ㄞ 3',
    '调高':'ㄊ 要 2 ㄍ ㄠ 1','长起来':'ㄓ ㄤ 2 ㄑ ㄧ 3 ㄌ ㄞ 2','幂等':'ㄇ ㄧ 4 ㄉ ㄥ 3',
}
_KEEP=[]
def lecture_lexicon(p):
    window=tempfile.TemporaryDirectory(prefix='arch-zh-lex-');_KEEP.append(window)
    output=Path(window.name)/'lecture-zh.lex'
    tokens={line.rsplit(maxsplit=1)[0] for line in (p/'tokens.txt').read_text().splitlines() if line.strip()}
    required=set(' '.join(OVERRIDES.values()).split());missing=required-tokens
    if missing:raise ValueError(f'phoneme not in fixed model: {sorted(missing)}')
    with output.open('w',encoding='utf-8') as dst:
        for line in (p/'lexicon-zh.txt').read_text().splitlines():
            word,sep,_=line.partition(' ')
            if word not in OVERRIDES:dst.write(line+'\n')
        for word,phones in sorted(OVERRIDES.items()):dst.write(f'{word} {phones}\n')
    return output
def terms(s):
    # Pronunciation normalisation only, never substitute a different explanation.
    for a,b in [('XML','X M L'),('ERP','E R P'),('SOAP','Soap'),('SOA','S O A'),('ESB','E S B'),('API','A P I'),('JSON','Jason'),('CPU','C P U'),('SQL','S Q L'),('HTTP','H T T P')]:
        s=re.sub(r'(?<![A-Za-z])'+a+r'(?![A-Za-z])',b,s)
    return s.translate(str.maketrans('', '', '“”‘’「」『』'))
def sentences(s):
    return re.findall(r'[^。！？；!?;\n]+[。！？；!?;]*[”’」』）】]*',s.strip())
def paired(beat):
    cs=sentences(beat['say']); vs=sentences(beat.get('speech',beat['say']))
    if len(cs)!=len(vs): return [(beat['say'],terms(beat.get('speech',beat['say'])))]
    return [(a,terms(b)) for a,b in zip(cs,vs)]
def make_tts(model,threads):
    p=Path(model)
    k=sk.OfflineTtsKokoroModelConfig(model=str(p/'model.int8.onnx'),voices=str(p/'voices.bin'),tokens=str(p/'tokens.txt'),lexicon=str(p/'lexicon-us-en.txt')+','+str(lecture_lexicon(p)))
    c=sk.OfflineTtsConfig(model=sk.OfflineTtsModelConfig(kokoro=k,num_threads=threads))
    if not c.validate(): raise ValueError('invalid Kokoro Mandarin model config')
    return sk.OfflineTts(c)
def write_wav(path,x):
    with wave.open(str(path),'wb') as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(RATE); f.writeframes((np.clip(x,-.99,.99)*32767).astype('<i2').tobytes())
def read_wav(path):
    with wave.open(str(path),'rb') as f:
        assert f.getnchannels()==1 and f.getsampwidth()==2 and f.getframerate()==RATE
        return np.frombuffer(f.readframes(f.getnframes()),dtype='<i2').astype(np.float32)/32768
def clean(x):
    x=np.asarray(x,dtype=np.float32)
    assert len(x)>RATE*.15 and np.isfinite(x).all() and np.max(abs(x))>.035
    engaged=np.flatnonzero(np.abs(x)>.006)
    assert len(engaged)>RATE*.025
    x=x[max(0,engaged[0]-int(RATE*.06)):min(len(x),engaged[-1]+int(RATE*.10)+1)].copy()
    # Keep articulation; apply short de-click envelopes only at the cut.
    ramp=min(100,len(x)//3)
    x[:ramp]*=np.linspace(0,1,ramp);x[-ramp:]*=np.linspace(1,0,ramp)
    return x
def stamp(t):
    ms=round(t*1000); return f'{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}'
def narrate(lesson,tts,work,sid,cache):
    work=Path(work);work.mkdir(parents=True,exist_ok=True);cache=Path(cache);cache.mkdir(parents=True,exist_ok=True)
    lines=[]; parts=[]; pos=0
    for si,scene in enumerate(lesson['scenes']):
        for bi,beat in enumerate(scene['beats']):
            pairs=paired(beat)
            for ci,(caption,speech) in enumerate(pairs):
                speed=.96 if not speech.endswith(('？','?')) else .94
                lex_sig=';'.join(f'{word}:{phones}' for word,phones in sorted(OVERRIDES.items()) if word in speech)
                tag='v3:1'+(('|lex:'+lex_sig) if lex_sig else '')
                key=hashlib.sha256(f'{tag}|{MODEL_SHA}|{sid}|{speed}|{speech}'.encode()).hexdigest()
                wav=cache/(key+'.wav')
                if wav.exists(): x=read_wav(wav)
                else:
                    gen=tts.generate(text=speech,sid=sid,speed=speed)
                    assert gen.sample_rate==RATE
                    x=clean(gen.samples)
                    tmp=wav.with_suffix('.tmp.wav');write_wav(tmp,x);os.replace(tmp,wav)
                start=pos;parts.append(x);pos+=len(x);end=pos
                last=bi==len(scene['beats'])-1 and ci==len(pairs)-1
                gap=.44 if last else (.31 if caption.endswith(('？','?')) else (.23 if ci==len(pairs)-1 else .145))
                silence=np.zeros(round(RATE*gap),np.float32); parts.append(silence);pos+=len(silence)
                lines.append(dict(scene=si,beat=bi,caption=caption,speech=speech,start_sample=start,end_sample=end,next_sample=pos,focus=beat['focus'],transfer=[beat['from'],beat['to']] if 'from' in beat and 'to' in beat else None))
    signal=np.concatenate(parts)
    write_wav(work/'speech.wav',signal)
    (work/'timing.json').write_text(json.dumps(dict(id=lesson['id'],model=MODEL_ID,speaker=sid,sample_rate=RATE,total_samples=len(signal),lines=lines),ensure_ascii=False,indent=2)+'\n')
    (work/(lesson['id']+'.srt')).write_text('\n\n'.join(f'{i}\n{stamp(c["start_sample"]/RATE)} --> {stamp(c["end_sample"]/RATE)}\n{c["caption"]}' for i,c in enumerate(lines,1))+'\n')
    print(f'{lesson["id"]}: {len(lines)} actual synthesized utterances, {len(signal)/RATE:.3f} seconds, peak {np.max(abs(signal)):.3f}',flush=True)
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('lessons',type=Path);a.add_argument('--id',required=True);a.add_argument('--model',required=True);a.add_argument('--out',type=Path,required=True);a.add_argument('--cache',type=Path,required=True);a.add_argument('--sid',type=int,default=14);a.add_argument('--threads',type=int,default=2);args=a.parse_args()
    lessons=json.loads(args.lessons.read_text());ls=next(x for x in lessons if x['id']==args.id)
    narrate(ls,make_tts(args.model,args.threads),args.out,args.sid,args.cache)
