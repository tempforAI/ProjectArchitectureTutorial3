"""Use real immutable pilot and frozen course. Native prefix/suffix are explicitly
synthetic test alignment padding, not other course lessons or final publication.
"""
from pathlib import Path
import copy,json,tempfile
import numpy as np
from approved_erp_excerpt import ApprovedERP,LID,aspcm,join,h,wavbytes,VOICE
from paragraph_recovery import ParagraphBank
from continuous_voice import cached_synthesizer,group_plan,cue_rows
from restore_repair_cache import exactpairs
from natural_voice_provider import reduce_excess_quiet
ROOT=Path('/tmp/v3-full-recovery-53205759817')
def main():
 pilot=Path('/tmp/v3-prosody-align/pilot-53203091941.zip');c=ROOT/'lessons.json';m=json.load(open(ROOT/'approved-erp-meta.json'))['artifacts'];app=ApprovedERP(pilot,m,c)
 lesson=next(l for l in json.load(open(c)) if l['id']==LID);rows=cue_rows(lesson,exactpairs);assert len(rows)==78
 def none(*a):raise AssertionError('unexpected new TTS or ASR')
 class Dummy:
    basis='continuous paragraph audio > Paraformer lexical token onsets > monotone text alignment; zero estimated-duration cuts'
    original_aligner=None
    align=staticmethod(none)
 with tempfile.TemporaryDirectory() as s:
    s=Path(s);bank=ParagraphBank(s/'raw',LID,VOICE,'f'*64);a=app.wrap_alignment(bank,Dummy());raw=bank.synthesizer(cached_synthesizer(app.wrap_raw(none),s/'candidate',VOICE))
    prefix=np.zeros(13200,dtype='<i2');suffix=np.zeros(8400,dtype='<i2');pcm=[prefix];pos=len(prefix);lines=[{**rows[0],'start_sample':0,'end_sample':pos}];proofs=[]
    for n,r in enumerate((rows[1:5],rows[5:9]),1):
        t=join(r);ctx={'id':LID,'group':n,'cues':[x['cue'] for x in r],'scene':0,'capture_text_sha256':h(t.encode()),'seed':20270101};x,fs=raw(t,ctx);y,_=reduce_excess_quiet(x,fs);cuts,ev=a.align(y,fs,r)
        assert all(o['cue']==q['cue'] for o,q in zip(ev['boundary_evidence'],r)) and bank.prev['alignment_reused']
        e=aspcm(y,fs);pcm.append(e);proofs.append(ev['human_selected_erp_archive_replay'])
        for rr,lo,hi in zip(r,cuts,cuts[1:]+[len(e)]):lines.append({**rr,'start_sample':pos+lo,'end_sample':pos+hi})
        pos+=len(e)
    pcm.append(suffix);lines.append({**rows[9],'start_sample':pos,'end_sample':pos+len(suffix)})
    out=s/'fixture.wav';out.write_bytes(wavbytes(np.concatenate(pcm)));report=app.verify_native(out,{'id':LID,'lines':lines})
    bad=copy.deepcopy(lines);bad[2]['start_sample']+=1
    try:app.verify_native(out,{'id':LID,'lines':bad});raise AssertionError('changed cut not refused')
    except ValueError:pass
    x=np.concatenate(pcm);x[len(prefix)+40]+=1;out2=s/'bad.wav';out2.write_bytes(wavbytes(x))
    try:app.verify_native(out2,{'id':LID,'lines':lines});raise AssertionError('changed waveform not refused')
    except ValueError:pass
    print(json.dumps({'real_course_cues':len(rows),'approved_cues':report['actual_source_cues'],'native_samples_bit_identical':report['native_samples_bit_identical'],'output_excerpt_wav_sha256':report['approved_excerpt_wav_sha256'],
       'new_tts_or_asr':0,'changed_cuts_and_sound_negative_tests':2,'fixture_offset_samples_only':len(prefix),'actual_old_and_new_cue_ids':[[z['source_pilot_cues'],z['original_course_cues']] for z in proofs],'not_final_course':True}))
if __name__=='__main__':main()
