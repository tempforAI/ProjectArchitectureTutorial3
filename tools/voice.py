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
# Phrase-level decisions independently phone-traced in the previous edition.
# No single-character override and no globally ambiguous 转 readings.
OVERRIDES.update({
  "重选": "ㄔ 中 2 ㄒ 元 3",
  "重来": "ㄔ 中 2 ㄌ ㄞ 2",
  "去重": "ㄑ ㄩ 4 ㄔ 中 2",
  "重置": "ㄔ 中 2 ㄓ 十 4",
  "重问": "ㄔ 中 2 文 4",
  "卖重": "ㄇ ㄞ 4 ㄔ 中 2",
  "重抄": "ㄔ 中 2 ㄔ ㄠ 1",
  "不重了": "ㄅ ㄨ 4 ㄔ 中 2 ㄌ ㄜ 5",
  "重做": "ㄔ 中 2 ㄗ 我 4",
  "重装": "ㄔ 中 2 ㄓ 王 1",
  "比重新": "ㄅ ㄧ 3 ㄔ 中 2 ㄒ 阴 1",
  "调慢": "ㄊ 要 2 ㄇ ㄢ 4",
  "写行": "ㄒ ㄝ 3 ㄏ ㄤ 2",
  "行文字": "ㄏ ㄤ 2 文 2 ㄗ ㄭ 4",
  "码长": "ㄇ ㄚ 3 ㄔ ㄤ 2",
  "应和扣": "应 1 ㄏ ㄜ 2 ㄎ ㄡ 4",
  "得分乘": "ㄉ ㄜ 2 ㄈ ㄣ 1 ㄔ ㄥ 2",
  "得到": "ㄉ ㄜ 2 ㄉ ㄠ 4",
  "各得": "ㄍ ㄜ 4 ㄉ ㄜ 2",
  "得一起": "ㄉ ㄟ 3 ㄧ 4 ㄑ ㄧ 3",
  "得隔": "ㄉ ㄟ 3 ㄍ ㄜ 2",
  "得沿": "ㄉ ㄟ 3 言 2",
  "得立刻": "ㄉ ㄟ 3 ㄌ ㄧ 4 ㄎ ㄜ 4",
  "得挤进": "ㄉ ㄟ 2 ㄐ ㄧ 3 ㄐ 阴 4",
  "得让": "ㄉ ㄟ 3 ㄖ ㄤ 4",
  "得留": "ㄉ ㄟ 3 ㄌ 又 2",
  "得照顾": "ㄉ ㄟ 3 ㄓ ㄠ 4 ㄍ ㄨ 4",
  "得看芯": "ㄉ ㄟ 3 ㄎ ㄢ 4 ㄒ 阴 1",
  "得会": "ㄉ ㄟ 3 ㄏ 为 4",
  "得暂缓": "ㄉ ㄟ 3 ㄗ ㄢ 4 ㄏ 万 3",
  "得是": "ㄉ ㄟ 3 ㄕ 十 4",
  "得认得": "ㄉ ㄟ 3 ㄖ ㄣ 4 ㄉ ㄜ 5",
  "得处理": "ㄉ ㄟ 3 ㄔ ㄨ 2 ㄌ ㄧ 3",
  "得请": "ㄉ ㄟ 2 ㄑ 应 3",
  "得去": "ㄉ ㄟ 3 ㄑ ㄩ 4",
  "得把": "ㄉ ㄟ 2 ㄅ ㄚ 3",
  "得分开": "ㄉ ㄟ 3 ㄈ ㄣ 1 ㄎ ㄞ 1",
  "得当场": "ㄉ ㄟ 3 ㄉ ㄤ 1 ㄔ ㄤ 3",
  "得知道": "ㄉ ㄟ 3 ㄓ 十 1 ㄉ ㄠ 4",
  "占着数": "ㄓ ㄢ 4 ㄓ ㄜ 5 ㄕ ㄨ 4",
  "为零": "为 2 ㄌ 应 2",
  "为准": "为 2 ㄓ 文 3",
  "干等": "ㄍ ㄢ 1 ㄉ ㄥ 3",
  "得了多少": "ㄉ ㄜ 5 ㄌ 要 3 ㄉ 我 1 ㄕ ㄠ 5",
  "用不着": "用 4 ㄅ ㄨ 4 ㄓ ㄠ 2",
  "用得着": "用 4 ㄉ ㄜ 5 ㄓ ㄠ 2"
})
# Actual V3 context errors found in the fixed model's lexical debug traces.
OVERRIDES.update({
  "重写": "ㄔ 中 2 ㄒ ㄝ 3",
  "重填": "ㄔ 中 2 ㄊ 言 2",
  "重领": "ㄔ 中 2 ㄌ 应 3",
  "重送": "ㄔ 中 2 ㄙ 中 4",
  "重记": "ㄔ 中 2 ㄐ ㄧ 4",
  "重看": "ㄔ 中 2 ㄎ ㄢ 4",
  "查重": "ㄔ ㄚ 2 ㄔ 中 2",
  "防重": "ㄈ ㄤ 2 ㄔ 中 2",
  "判重": "ㄆ ㄢ 4 ㄔ 中 2",
  "不重不漏": "ㄅ ㄨ 4 ㄔ 中 2 ㄅ ㄨ 2 ㄌ ㄡ 4",
  "长事务": "ㄔ ㄤ 2 ㄕ 十 4 ㄨ 4",
  "长任务": "ㄔ ㄤ 2 ㄖ ㄣ 4 ㄨ 4",
  "长时间": "ㄔ ㄤ 2 ㄕ 十 2 ㄐ 言 1",
  "长请求": "ㄔ ㄤ 2 ㄑ 应 3 ㄑ 又 2",
  "长轮询": "ㄔ ㄤ 2 ㄌ 文 2 ㄒ 云 2",
  "最长": "ㄗ 为 4 ㄔ ㄤ 2",
  "时间一长": "ㄕ 十 2 ㄐ 言 1 ㄧ 4 ㄔ ㄤ 2",
  "很长": "ㄏ ㄣ 3 ㄔ ㄤ 2",
  "还长": "ㄏ ㄞ 2 ㄔ ㄤ 2",
  "多长": "ㄉ 我 1 ㄔ ㄤ 2",
  "越长": "月 4 ㄔ ㄤ 2",
  "多行": "ㄉ 我 1 ㄏ ㄤ 2",
  "第二行": "ㄉ ㄧ 4 ㄦ 4 ㄏ ㄤ 2",
  "十行": "ㄕ 十 2 ㄏ ㄤ 2",
  "调参": "ㄊ 要 2 ㄘ ㄢ 1",
  "调到七档": "ㄊ 要 2 ㄉ ㄠ 4 ㄑ ㄧ 1 ㄉ ㄤ 4",
  "得出": "ㄉ ㄜ 2 ㄔ ㄨ 1"
})
ENGLISH_OVERRIDES={
  "redis": "ɹ ˈ ɛ d ɪ s",
  "kafka": "k ˈ ɑ f k ə",
  "nacos": "n ˈ ɑ k O s",
  "kubernetes": "k u b ə ɹ n ˈ ɛ t i z",
  "grafana": "ɡ ɹ ə f ˈ ɑ n ə",
  "postgres": "p ˈ O s t ɡ ɹ ɛ s",
  "memcached": "m ɛ m k ˈ æ ʃ t",
  "kong": "k ˈ ɑ ŋ",
  "debezium": "d ə b ˈ i z i ə m",
  "seata": "s ˈ i t ə"
}
_KEEP=[]
def lecture_english_lexicon(p):
    window=tempfile.TemporaryDirectory(prefix='arch-v3-en-');_KEEP.append(window)
    out=Path(window.name)/'lecture-en.lex'
    tokens={line.rsplit(maxsplit=1)[0] for line in (p/'tokens.txt').read_text().splitlines() if line.strip()}
    needed=set(' '.join(ENGLISH_OVERRIDES.values()).split())
    if needed-tokens:raise ValueError(f'English phones not in fixed model: {sorted(needed-tokens)}')
    with out.open('w',encoding='utf-8') as dst:
        for line in (p/'lexicon-us-en.txt').read_text().splitlines():
            w,_,_=line.partition(' ')
            if w.lower() not in ENGLISH_OVERRIDES:dst.write(line+'\n')
        for word,phones in sorted(ENGLISH_OVERRIDES.items()):
            if not re.fullmatch(r'[a-z][a-z0-9-]*',word):raise ValueError('invalid English lexeme')
            dst.write(f'{word} {phones}\n')
    return out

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
    # Ordinary Chinese speech, with precise English names pronounced instead of omitted.
    terms=[
        ('HTTPS','H T T P S'),('HTTP','H T T P'),('XML','X M L'),('ERP','E R P'),('SOAP','Soap'),
        ('SOA','S O A'),('ESB','E S B'),('API','A P I'),('JSON','Jason'),('CPU','C P U'),
        ('SQL','S Q L'),('RPC','R P C'),('CQRS','C Q R S'),('DDD','D D D'),('DTO','D T O'),('CAP','C A P'),
        ('BASE','Base'),('ID','I D'),('UUID','U U I D'),('URL','U R L'),('JWT','J W T'),
        ('TLS','T L S'),('SLA','S L A'),('SLO','S L O'),('SLI','S L I'),('TTL','T T L'),('ACID','Acid'),
        ('L1','L 1'),('L2','L 2'),('P99','P 九十九'),('P95','P 九十五'),('QPS','Q P S'),('ADR','A D R'),
        ('SOLID','Solid'),('CI/CD','C I C D'),('Nginx','Engine X'),('NGINX','Engine X'),('K8s','K 八 S'),
        ('ES','E S'),('MySQL','My S Q L'),('PostgreSQL','Postgres'),('RabbitMQ','Rabbit M Q'),
        ('RocketMQ','Rocket M Q'),('MongoDB','Mongo D B'),('Elasticsearch','Elastic Search'),
        ('OpenTelemetry','Open Telemetry'),('TCC','T C C'),('gRPC','G R P C'),
        ('Serverless','Server less'),('ZooKeeper','Zoo Keeper'),('BSON','B S O N'),('JSONB','Jason B'),('TiDB','Tie D B'),('IP','I P'),('APISIX','A P I Six'),('JDK','J D K'),('Dockerfile','Docker file'),('SKU','S K U'),
        ('RDB','R D B'),('AOF','A O F'),('CDC','C D C'),('MVCC','M V C C'),('LRU','L R U'),
        ('LFU','L F U'),('IO','I O'),('I/O','I O'),('DNS','D N S'),('TCP','T C P'),('UDP','U D P'),
        ('FastAPI','Fast A P I'),('SpringBoot','Spring Boot'),('OpenSearch','Open Search'),
        ('MCP','M C P'),('REST','Rest'),('P50','P 五十'),('P90','P 九十'),('TPS','T P S')]
    for a,b in terms:s=re.sub(r'(?<![A-Za-z])'+re.escape(a)+r'(?![A-Za-z])',b,s)
    return s.replace('〇','零').translate(str.maketrans('', '', '“”‘’「」『』'))
def sentences(s):
    return re.findall(r'[^。！？；!?;\n]+[。！？；!?;]*[”’」』）】]*',s.strip())
def paired(beat):
    cs=sentences(beat['say']); vs=sentences(beat.get('speech',beat['say']))
    if len(cs)!=len(vs): return [(beat['say'],terms(beat.get('speech',beat['say'])))]
    return [(a,terms(b)) for a,b in zip(cs,vs)]
def make_tts(model,threads):
    p=Path(model)
    k=sk.OfflineTtsKokoroModelConfig(model=str(p/'model.int8.onnx'),voices=str(p/'voices.bin'),tokens=str(p/'tokens.txt'),lexicon=str(lecture_english_lexicon(p))+','+str(lecture_lexicon(p)))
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
                en_sig=';'.join(f'{word}:{phones}' for word,phones in sorted(ENGLISH_OVERRIDES.items()) if re.search(r'(?<![a-z])'+re.escape(word)+r'(?![a-z])',speech.lower()))
                tag='v3:2'+(('|lex:'+lex_sig) if lex_sig else '')+(('|en:'+en_sig) if en_sig else '')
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
