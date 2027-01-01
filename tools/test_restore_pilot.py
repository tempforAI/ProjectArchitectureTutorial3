"""Rehearse byte-exact restoration on the actual user-selected 45.111s ERP audio.
The test builds LOCAL FIXTURE artifact metadata and does not represent a full-run success.
No network, TTS/ASR model invocation or resampling is necessary.
"""
from pathlib import Path
import argparse,io,json,tempfile,wave,zipfile
import numpy as np
import restore_production_cache as rr
from adaptive_cadence import choose,POLICY,pcmsha
from continuous_voice import cached_synthesizer,sha
from paragraph_recovery import ParagraphBank,key
from natural_voice_provider import reduce_excess_quiet

PILOT_ZIP_SHA='82b3e3113f81d0fd3310380f6172b2034ef406c7a1d587cd150d674c52f24b90'
LID='ch02-05-soa-esb'
def fail(*a,**kw): raise AssertionError('attempt to regenerate from TTS or ASR')
def test(pilot):
    assert rr.digest(pilot)==PILOT_ZIP_SHA
    with zipfile.ZipFile(pilot) as z, tempfile.TemporaryDirectory() as temp:
        temp=Path(temp)
        def get(n):return z.read(LID+'/'+n)
        def wave_x(i):
            with wave.open(io.BytesIO(get(f'raw-group-{i}.wav')),'rb') as w:return np.frombuffer(w.readframes(w.getnframes()),'<i2').astype(np.float32)/32768,w.getframerate()
        old=json.loads(get(LID+'.speech.json'));timing=json.loads(get('timing.json'));groups=old['groups']
        voice=rr.h(b'test stock ERP source identity fixture; not a full production run')
        alignment=rr.h(b'previous immutable ERP observed token receipts fixture')
        bank=ParagraphBank(temp/'original',LID,voice,alignment)
        def getold(text,ctx):
            assert ctx['seed']==20270101 and text==groups[ctx['group']]['text']
            return wave_x(ctx['group'])
        tk=cached_synthesizer(getold,temp/'takes',voice)
        raw=bank.synthesizer(tk)
        class Original:
            basis=old['alignment_basis']
            def __init__(self,replay): self.replay=replay
            def align(self,y,rate,rows):
                if not self.replay:fail()
                g=next(g for g in groups if g['cues']==[r['cue'] for r in rows])
                assert pcmsha(y)==g['pcm16_sha256'] and rate==24000
                return [r['start_sample']-g['start_sample'] for r in rows],{k:g[k] for k in ('boundary_evidence','token_timestamps')}
        oldalign=bank.aligner(Original(True))
        class NoObserver:
            def observe(self,*a):fail()
        def apply_group(g,raw,align,bank,make,tk):
            ctx={k:g[k] for k in ('id','group','scene','cues','capture_text_sha256')}
            path=bank.root/('choice-'+key({'voice_identity':voice,'text_sha256':ctx['capture_text_sha256'],'cues':ctx['cues'],'policy':POLICY})+'.json')
            if make: choose(tk,NoObserver(),g['text'],ctx,path)
            c=json.loads(path.read_text());x,fs=raw(g['text'],{**ctx,'seed':c['selected_seed']})
            assert pcmsha(x)==c['selected_raw_pcm16_sha256']
            y,p=reduce_excess_quiet(x,fs)
            assert pcmsha(y)==g['pcm16_sha256']
            rows=[r for r in timing['lines'] if r['cue'] in g['cues']]
            cuts,ev=align.align(y,fs,rows)
            assert cuts==[r['start_sample']-g['start_sample'] for r in rows]
            return np.rint(y*32768).astype('<i2')
        for g in groups:apply_group(g,raw,oldalign,bank,True,tk)
        arcs=[];metadata=[]
        for j,(source,prefix,kind) in enumerate([(temp/'original','', 'cache'),(temp/'takes','_temp/v3-render/candidate-take-cache/','debug')]):
            fn=temp/f'{kind}.zip'
            with zipfile.ZipFile(fn,'w') as o:
                for p in source.rglob('*'):
                    if p.is_file():o.write(p,prefix+p.relative_to(source).as_posix())
            arcs.append(fn);metadata.append({'id':j+1,'name':'natural-voice-v3-'+kind+'-02','expired':False,'size_in_bytes':fn.stat().st_size,'digest':'sha256:'+rr.digest(fn),
                'workflow_run':{'id':rr.PARENT_RUN,'repository_id':rr.REPO_ID,'head_repository_id':rr.REPO_ID,'head_sha':rr.PARENT_SHA}})
        out=temp/'restored';rep=rr.restore(*arcs,metadata,'02',out)
        assert rep['restored_counts']=={'raw':2,'choice':2,'alignment':2,'candidate':2} and rep['lessons'][LID]['raw_without_alignment']==[]
        replay=ParagraphBank(out/'paragraph-cache',LID,voice,alignment);raw=replay.synthesizer(fail);al=replay.aligner(Original(False))
        x=np.concatenate([apply_group(g,raw,al,replay,False,fail) for g in groups])
        # Compare actual entire voice waveform and actual cuts, not just file names or counts.
        with wave.open(io.BytesIO(get('new-edited.wav')),'rb') as w:assert len(x)==w.getnframes() and x.tobytes()==w.readframes(w.getnframes())
        assert all(e['raw_reused'] and e['alignment_reused'] for e in replay.events)
        rejects=0
        for field,mut in [('digest','sha256:'+'0'*64),('size_in_bytes',1),('name','natural-voice-v3-cache-01'),('expired',True)]:
            meta=[{**metadata[0],field:mut},metadata[1]]
            try:rr.restore(*arcs,meta,'02',out.with_name('bad-'+field))
            except ValueError:rejects+=1
        assert rejects==4
        print(json.dumps({'fixture_source':'true official user-selected ERP pilot','input_zip_sha256':PILOT_ZIP_SHA,
            'restored':rep['restored_counts'],'real_output_samples':len(x),'real_wav_sha256':rr.h(get('new-edited.wav')),
            'raw_pcm16_sha256':rr.h(x.tobytes()),'bit_identical_source':True,'source_cuts_restored':sum(len(g['cues']) for g in groups),
            'new_tts_or_asr_calls':0,'negative_metadata_fixtures_rejected':rejects,'production_run_media_verified_by_fixture':False}))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('pilot',type=Path);test(p.parse_args().pilot)
