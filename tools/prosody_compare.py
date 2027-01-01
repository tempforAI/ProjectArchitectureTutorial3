#!/usr/bin/env python3
"""Portable, independent measurements of actual same-text old/new recordings.

python prosody_compare.py --old old.wav --new new.wav --text input.txt --out report.json
Optional: --receipt provider.json --alignment cues.json --expected-cues source-cues.json
Requires Python, numpy and ffmpeg. Does not infer human naturalness from measurements.
"""
from pathlib import Path
import argparse,hashlib,json,subprocess,re
import numpy as np

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def check(v,why):
    if not v:raise ValueError(why)
def decode(p):
    sr=24000
    raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',str(p),'-map','0:a:0','-ac','1','-ar',str(sr),'-f','f32le','-'])
    x=np.frombuffer(raw,dtype='<f4')
    check(len(x)>sr and np.isfinite(x).all(),'invalid or too-short recording')
    return x,sr
def pitch(x,sr):
    step=sr//100;length=int(sr*.04);lo=int(sr/450);hi=int(sr/65);out=[]
    for a in range(0,max(0,len(x)-length),step):
        y=x[a:a+length].astype(np.float64);y-=y.mean()
        if np.sqrt(np.mean(y*y))<.006:continue
        y*=np.hanning(length);ac=np.correlate(y,y,'full')[length-1:];k=lo+int(np.argmax(ac[lo:hi+1]))
        if ac[0]>0 and ac[k]/ac[0]>=.60:out.append(sr/k)
    return {'method':'40ms autocorrelation, 10ms hop, 65–450Hz, corr>=.60; reference only',
            'voiced_frames':len(out),'p10_hz':float(np.percentile(out,10)) if out else None,
            'p50_hz':float(np.percentile(out,50)) if out else None,
            'p90_hz':float(np.percentile(out,90)) if out else None}
def features(p):
    x,sr=decode(p);hop=sr//200;n=len(x)//hop;frm=x[:n*hop].reshape(n,hop)
    rms=np.sqrt(np.mean(frm**2,axis=1));quiet=rms<10**(-50/20)
    bounds=np.diff(np.r_[False,quiet,False].astype(int));starts=np.where(bounds==1)[0];ends=np.where(bounds==-1)[0]
    spans=[{'start_seconds':float(a*hop/sr),'end_seconds':float(b*hop/sr),'duration_ms':float((b-a)*hop/sr*1000)} for a,b in zip(starts,ends) if b-a>=16]
    internal=[v for v in spans if v['start_seconds']>.05 and v['end_seconds']<len(x)/sr-.05];vals=[v['duration_ms'] for v in internal]
    pk=float(np.max(abs(x)));r=float(np.sqrt(np.mean(x*x)))
    return {'name':p.name,'bytes':p.stat().st_size,'sha256':sha(p),'decoded_pcm_sha256':hashlib.sha256(x.tobytes()).hexdigest(),'seconds':len(x)/sr,
            'sample_rate_decoded':sr,'peak_dbfs':float(20*np.log10(max(pk,1e-12))),'rms_dbfs':float(20*np.log10(max(r,1e-12))),
            'fraction_clipped_at_0_999':float(np.mean(abs(x)>=.999)),
            'quiet_method':'5ms frame RMS below -50dBFS, runs >=80ms; internal excludes head/tail',
            'internal_quiet_spans':internal,'internal_quiet_count':len(internal),
            'quiet_ms_median':float(np.median(vals)) if vals else None,'quiet_ms_p90':float(np.percentile(vals,90)) if vals else None,
            'quiet_ms_cv':float(np.std(vals)/np.mean(vals)) if vals and np.mean(vals)>0 else None,
            'internal_quiet_total_seconds':sum(v['duration_ms'] for v in internal)/1000,
            'quiet_350_400ms_count':sum(350<=v<=400 for v in vals),'internal_pauses_over_600ms':[v for v in internal if v['duration_ms']>600],
            'f0_reference_only':pitch(x,sr)}
def main():
    p=argparse.ArgumentParser();p.add_argument('--old',type=Path,required=True);p.add_argument('--new',type=Path,required=True)
    p.add_argument('--text',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--receipt',type=Path);p.add_argument('--alignment',type=Path);p.add_argument('--expected-cues',type=Path)
    p.add_argument('--expected-old-sha256');p.add_argument('--source-sha');p.add_argument('--id');a=p.parse_args()
    old=a.old.resolve(strict=True);new=a.new.resolve(strict=True);text=a.text.read_text(encoding='utf-8').strip();check(bool(text),'input text empty')
    if a.expected_old_sha256:check(sha(old)==a.expected_old_sha256,'old reference changed')
    if a.source_sha:check(re.fullmatch('[a-f0-9]{40}',a.source_sha),'source SHA is not immutable')
    receipt=json.loads(a.receipt.read_text(encoding='utf-8')) if a.receipt else None
    if receipt is not None:check(receipt.get('input_text','').strip()==text,'receipt differs from actual sample input text')
    oldf=features(old);newf=features(new)
    checks={'new_audio_nonempty':True,'new_audio_not_same_bytes':oldf['sha256']!=newf['sha256'],
            'new_audio_not_same_decoded_pcm':oldf['decoded_pcm_sha256']!=newf['decoded_pcm_sha256'],
            'new_audio_no_full_scale_clipping':newf['fraction_clipped_at_0_999']==0}
    align=None
    if a.alignment:
        al=json.loads(a.alignment.read_text(encoding='utf-8'));cs=al['cues'];check(bool(cs),'alignment has no cues')
        check(all(type(c['start']) in (int,float) and type(c['end']) in (int,float) and np.isfinite(c['start']) and np.isfinite(c['end']) and 0<=c['start']<c['end']<=newf['seconds']+.05 for c in cs),'invalid measured alignment boundary')
        check(all(cs[i]['end']<=cs[i+1]['start']+.02 for i in range(len(cs)-1)),'alignment is not monotonic')
        exact=False
        if a.expected_cues:
            e=json.loads(a.expected_cues.read_text(encoding='utf-8'));expected=e['cues'] if isinstance(e,dict) else e
            check([c['cue'] for c in cs]==[c['cue'] for c in expected] and [c['caption'] for c in cs]==[c['caption'] for c in expected],'source cue identities or captions changed');exact=True
        align={'method_declared':al.get('method'),'cues':len(cs),'range_checks_passed':True,'source_cues_exactly_matched':exact,'timestamp_origin_receipt':al.get('provenance'),'limits':'Range, text and order checks do not establish timestamp lexical accuracy.'}
    else:check(a.expected_cues is None,'expected cues supplied without actual alignment')
    result={'schema':1,'id':a.id,'source_commit':a.source_sha,'input_text_sha256':hashlib.sha256(text.encode()).hexdigest(),
            'input_han_characters':len(re.findall(r'[\u3400-\u9fff]',text)),'old':oldf,'new':newf,'duration_ratio':newf['seconds']/oldf['seconds'],
            'mechanical_checks':checks,'provider_receipt_declarations':receipt,'alignment':align,'human_listened':False,'naturalness_pass':None,
            'limits':['Acoustic pause distribution and F0 are measurements, not proof of natural prosody.','Native continuity provenance and accurate actual-audio alignment are additional requirements.','Long pauses are flagged for context review, never blindly removed.','ASR is only a word omission/content screening aid, not a listening score.']}
    check(not a.out.exists(),'refusing to overwrite comparison output');a.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'id':a.id,'old_seconds':oldf['seconds'],'new_seconds':newf['seconds'],'old_pause_ms_median':oldf['quiet_ms_median'],'new_pause_ms_median':newf['quiet_ms_median'],'mechanical_checks':checks,'human_listened':False,'naturalness_pass':None},ensure_ascii=False))
if __name__=='__main__':main()
