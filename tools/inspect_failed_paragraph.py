"""Read a pinned official failed paragraph from the immutable production cache.
Recreates the exact original source rows and post-policy PCM, then gathers actual
recognizer observations. Never guesses boundaries or calls an audio generator.
"""
from pathlib import Path
import argparse,hashlib,json,re
import numpy as np
from continuous_voice import ParaformerAnchorAligner,cue_rows,group_plan,raw_pairs,acoustic_boundaries,sha,digest_file
from paragraph_recovery import key,aspcm
from natural_voice_provider import reduce_excess_quiet
from retry_window_alignment import LocalRetryAligner
from restore_production_cache import rawrec,need

def pairs(beat):
    def fix(s):
        return re.sub(r"(?<![A-Za-z])Redis(?![A-Za-z])","R E D I S",
            re.sub(r"(?<![A-Za-z])SOAP(?![A-Za-z])","S O A P",s.translate(str.maketrans('', '', '“”‘’「」『』'))))
    return [(c,fix(t)) for c,t in raw_pairs(beat)]
def gather(source,bank_file,model,report):
    # Use exact Git blob SHA, not a mutable pathname or unverified fixture.
    b=source.read_bytes();need(hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()=='eacdab96ae2583a4872f309f9b49fe6729fe13d7','wrong course source')
    lid=bank_file.parent.name;met=rawrec(bank_file.read_bytes(),bank_file.name,lid)
    ls=[l for l in json.loads(b) if l['id']==lid];need(len(ls)==1,'lesson unknown')
    groups=group_plan(cue_rows(ls[0],pairs))
    gs=[(i,g) for i,g in enumerate(groups) if [r['cue'] for r in g]==met['cue_ids']];need(len(gs)==1,'not exact original context group')
    gi,g=gs[0]
    parts=[r['speech'].strip() for r in g]
    text=''.join(s if j==len(g)-1 or re.search(r'[，。！？；：,.!?;:…][”’」』]*$',s) else s+'。' for j,s in enumerate(parts))
    need(sha(text.encode())==met['text_sha256'],'source text differs from actual checkpoint')
    with np.load(bank_file,allow_pickle=False) as z:y,pause=reduce_excess_quiet(z['pcm'].astype(np.float32)/32768,24000)
    engine=ParaformerAnchorAligner(model,threads=2)
    tokens,times=engine.observe(y,24000);need(len(tokens)==len(times) and len(tokens)>0,'no fresh token timestamps')
    o={'schema':'v3-original-failed-paragraph-inspection/1','lesson':lid,'group':gi,'cue_ids':met['cue_ids'],'source_text':text,'cue_words':[{'cue':r['cue'],'caption':r['caption'],'speech':r['speech']} for r in g],
       'prior_seed':met['seed'],'raw_provider_pcm16_sha256':met['raw_pcm16_sha256'],'actual_edited_pcm16_sha256':sha(aspcm(y,24000).tobytes()),
       'actual_source_samples':met['samples'],'played_samples':len(y),'sample_rate':24000,'physical_pause_policy':pause,
       'fresh_lexical_tokens':[{'token':t,'onset':float(s)} for t,s in zip(tokens,times)],'new_tts_calls':0,'human_listened':False}
    try:
        cuts,receipt=acoustic_boundaries(g,tokens,times,len(y),24000,y)
        o['primary_alignment']={'status':'success','cuts':cuts,'evidence':receipt}
    except ValueError as e:
        o['primary_alignment']={'status':'failure','error':str(e)}
        try:
            cuts,receipt=LocalRetryAligner(engine).align(y,24000,g)
            o['strict_local_retry']={'status':'success','cuts':cuts,'evidence':receipt}
        except ValueError as e:o['strict_local_retry']={'status':'failure','error':str(e)}
    need(not report.exists(),'diagnosis output exists')
    with report.open('x',encoding='utf8') as f:json.dump(o,f,ensure_ascii=False,indent=2);f.write('\n')
    return {k:o[k] for k in ('lesson','group','cue_ids','prior_seed','actual_source_samples','played_samples','new_tts_calls','human_listened')}|{'primary':o['primary_alignment']['status'],'retry':o.get('strict_local_retry',{}).get('status')}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True)
    p.add_argument('--bank-file',type=Path,required=True);p.add_argument('--model',type=Path,required=True);p.add_argument('--report',type=Path,required=True)
    a=p.parse_args();print(json.dumps(gather(a.source,a.bank_file,a.model,a.report)))
if __name__=='__main__':main()
