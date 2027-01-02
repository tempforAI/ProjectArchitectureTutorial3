"""Verify the actual encoded narration tail; does not judge voice naturalness."""
from pathlib import Path
import hashlib,json,subprocess,wave
import numpy as np
def require(v,why):
    if not v:raise ValueError(why)
def verify_encoded_terminal_guard(folder,lesson_id,min_correlation=.95):
    folder=Path(folder);r=json.loads((folder/'terminal-guard.json').read_text(encoding='utf8'));tm=json.loads((folder/'timing.json').read_text(encoding='utf8'))
    e=json.loads((folder/(lesson_id+'.speech.json')).read_text(encoding='utf8'));rate=24000;n=r['native_generated_samples'];g=r['added_zero_samples']
    require(r['application_count']==1 and r['sample_rate']==rate and g==4800 and r['between_cue_inserted_silence_samples']==0,'incorrect guard provenance')
    with wave.open(str(folder/'speech.wav'),'rb') as w:
        require((w.getframerate(),w.getnchannels(),w.getsampwidth())==(rate,1,2),'guard input codec');raw=w.readframes(w.getnframes())
    require(len(raw)==(n+g)*2 and raw[n*2:]==b'\0\0'*g,'missing exact final guard')
    require(hashlib.sha256(raw[:n*2]).hexdigest()==r['native_pcm16_sha256'] and hashlib.sha256(raw).hexdigest()==r['output_pcm16_sha256'],'native PCM changed')
    require(tm['terminal_guard']==e['terminal_guard']==r and tm['total_samples']==e['total_samples']==n+g,'evidence and encoding clocks differ')
    require(tm['lines'][-1]['next_sample']==n+g and all(c['end_sample']<=n for c in tm['lines']) and all(c['next_sample']<=n for c in tm['lines'][:-1]),'guard changed spoken cue clock')
    require(e['between_cue_inserted_silence_samples']==0 and e['inserted_silence_samples']==g and e['native_generation_audio']['total_samples']==n,'guard confused with speech pauses')
    native=np.frombuffer(raw[:n*2],dtype='<i2').astype(np.float64)/32768
    decoded=np.frombuffer(subprocess.check_output(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(folder/(lesson_id+'.mp4')),'-map','0:a:0','-ac','1','-ar',str(rate),'-f','f32le','-']),dtype='<f4')
    require(np.isfinite(decoded).all() and len(decoded)>=n,'encoded audio cuts original native clock')
    # A generator may already end in quiet. Compare the last genuinely active
    # 200ms window, not an all-zero final window whose correlation is undefined.
    active=np.flatnonzero(abs(native)>10**(-45/20));require(len(active)>0,'no active narration')
    b=int(active[-1])+1;a=max(0,b-4800);x=native[a:b];y=decoded[a:b].astype(np.float64)
    require(np.std(x)>1e-6 and np.std(y)>1e-6,'invalid active-tail comparison')
    corr=float(np.corrcoef(x,y)[0,1]);require(np.isfinite(corr) and corr>=min_correlation,'encoded active tail differs or is mis-timed')
    return {'id':lesson_id,'sample_rate':rate,'native_generated_samples':n,'guard_samples':g,'decoded_audio_samples':len(decoded),
            'original_native_clock_covered':True,'decoded_surplus_after_native_ms':(len(decoded)-n)/24,
            'active_tail_window_start_sample':a,'active_tail_window_end_sample':b,'active_tail_pcm_aac_correlation':corr,
            'native_pcm_preserved_sample_exact':True,'one_terminal_guard_only':True,'human_listened':False,'naturalness_verified':False}
