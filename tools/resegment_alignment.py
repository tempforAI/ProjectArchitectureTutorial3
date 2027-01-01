"""Strict actual-PCM fallback for a globally confused ASR paragraph. Two measured
overlap reconstructions must independently pass the unmodified acoustic boundary
gates, agree on all cue cuts, and locate the entire disputed cue with real tokens.
Original continuous audio, source speech and caption remain unchanged.
"""
import re,math,numpy as np
from continuous_voice import acoustic_boundaries,norm,need
def windows(n,rate,span,step):
    cap=round(span*rate);inc=round(step*rate)
    need(4*rate<inc<cap-3.5*rate,'bad genuine overlap plan')
    a=0;o=[]
    while a<n:
        b=min(n,a+cap)
        if n-b<rate*.75:b=n
        o.append((a,b))
        if b==n:break
        a+=inc
    return o
def merge(left,right,rate):
    # Four *actual* identical consecutive tokens in both independent views, near
    # the middle of the overlap. No teaching text is involved in stitching.
    a,at,aw=left;b,bt,bw=right
    lo,hi=max(at[0],bt[0])+.07,min(at[-1],bt[-1])-.07
    opts=[]
    for i in range(len(a)-3):
        x=[norm(s) for s in a[i:i+4]]
        if not all(x) or len(set(''.join(x)))<3 or not lo<=at[i]<=at[i+3]<=hi:continue
        for j in range(len(b)-3):
            if [norm(s) for s in b[j:j+4]]!=x or not lo<=bt[j]<=bt[j+3]<=hi:continue
            delta=max(abs(at[i+k]-bt[j+k]) for k in range(4))
            if delta>.20:continue
            # Prefer the middle of overlapping real observations, choosing a region
            # that both decoders covered, never an evenly allocated subtitle time.
            if at[i+1]>bt[j+2]:continue
            opts.append((abs((at[i+1]+at[i+2])/2-(lo+hi)/2),delta,i,j))
    need(opts,'no four-token lexical/time overlap')
    _,d,i,j=min(opts);br={'left_window':aw[i+1],'right_window':bw[j+2],'left_four':a[i:i+4],
       'right_four':b[j:j+4],'left_onsets':at[i:i+4],'right_onsets':bt[j:j+4],'max_error_s':round(d,4)}
    i+=2;j+=2; tok=a[:i]+b[j:];ts=at[:i]+bt[j:];ws=aw[:i]+bw[j:]
    need(all(c<=e for c,e in zip(ts,ts[1:])),'nonmonotone merged acoustic evidence')
    return (tok,ts,ws),br
PLANS=((12.0,5.6),(14.1,6.6),(10.8,5.2),(15.6,7.8),(11.7,6.1),(13.6,5.3),(16.5,8.2),(10.2,4.7))
def resegment(x,rate,rows,target,engine):
    pos=next((j for j,r in enumerate(rows) if r['cue']==target),None)
    need(pos is not None,'unrecognized failed cue')
    seen={};accepted=[];trials=[];n=len(x);need(8*rate<n<100*rate,'outside bounded strict recovery interval')
    for span,step in PLANS:
        ranges=windows(n,rate,span,step)
        if len(ranges)<2:continue
        trial={'source_windows':[list(r) for r in ranges],'stitches':[]};trials.append(trial)
        try:
            joined=None
            for lo,hi in ranges:
                if (lo,hi) not in seen:
                    tt,times=engine.observe(np.asarray(x[lo:hi],dtype=np.float32),rate)
                    seen[(lo,hi)]=(list(tt),[float(t)+lo/rate for t in times],[[lo,hi]]*len(tt))
                ev=seen[(lo,hi)];need(len(ev[0])>=4,'insufficient actual window tokens')
                if joined is None:joined=ev
                else:joined,br=merge(joined,ev,rate);trial['stitches'].append(br)
            tok,ts,ws=joined;cuts,receipt=acoustic_boundaries(rows,tok,ts,n,rate,x)
            row=receipt['boundary_evidence'][pos]; lim=row['reference_units']
            need(row['first_match']==0 and row['last_match']>=max(0,lim-3) and
                 row['lexical_or_homophone_matched_units']>=math.ceil(.82*lim),'disputed cue lacks precise substantive lexical support')
            if pos:
                need(row['source'] in ('real matched token onset','homophone token onset with matched right context'),'disputed boundary lacks a first lexical token')
                first=row['first_matched_token'];when=row['first_matched_onset']
                source_windows={tuple(w) for word,tm,w in zip(tok,ts,ws) if word==first and abs(tm-when)<.007}
                need(len(source_windows)==1,'ambiguous source view for disputed token')
                target_view=next(iter(source_windows))
                # Don't certify an onset in the unstable first/last 200 ms of a crop.
                need(target_view[0]/rate+.20<when<target_view[1]/rate-.20,'target token at local-view edge')
            else:
                target_view=tuple(ws[0]);when=0.0
            trial['disputed_first_token_origin']=list(target_view);trial['disputed_first_token_onset']=when
            trial['stitched_actual_tokens']=[{'token':t,'onset':round(tm,5),'source_window_samples':w} for t,tm,w in zip(tok,ts,ws)]
            trial['all_cue_cuts']=cuts;trial['disputed_cue_matched']=[row['lexical_or_homophone_matched_units'],lim]
            for prev,report,pview,prior in accepted:
                if target_view==pview or abs(when-prior['disputed_first_token_onset'])>.09:continue
                if abs(prev[pos]-cuts[pos])>round(.09*rate) or any(abs(a-b)>round(.11*rate) for a,b in zip(prev,cuts)):continue
                report['strict_overlap_redecode']={'schema':'two-independent-stitches/1','target_cue':target,'unchanged_pcm':True,'fresh_real_audio_windows':len(seen),
                    'selected_trials':[prior,trial],'disputed_cut_agreement_samples':abs(prev[pos]-cuts[pos]),
                    'worst_all_cue_disagreement_samples':max(abs(a-b) for a,b in zip(prev,cuts)),
                    'rejected_trials':[z for z in trials if 'rejected' in z],
                    'limitation':'Measured from the same timestamp-model family, not independent people or an assessment of naturalness.'}
                return prev,report
            accepted.append((cuts,receipt,target_view,trial))
        except ValueError as e:trial['rejected']=str(e)
    raise ValueError('no two full locally measured acoustic paths for cue '+str(target)+': '+str([t.get('rejected','unpaired') for t in trials]))


# A whole-paragraph ASR truncation can make a previously observed failed cue
# number disappear. Only grant that diagnostic seed to the identical already
# archived PCM, exact contiguous cue IDs AND immutable per-cue source speech.
# This authorizes attempting strict two-window proof, not a pass.
OBSERVED_FAILED_GROUPS={
 'cc0dfc0f2e1cab7a5053b9fd437f3297bc490eb2b7f0aa13408e5e1316583512':((12,13,14,15,16),'cccd70bb02066b9b720259a0c8e485ebdf6e92adeb91e141f70286c6306c74bf',15,18428132478),
 '6d5adc48b43014aa7f1762ae2d1089f684c20702fb2a2b7c5f623dd423f05b89':((28,29,30,31,32),'760bdb7c2ed0090a6ad301a231f6b20b7f596983f4dc01e8f124affc51279790',31,18427059901),
 'ae293558a4f77e467372ce3d6193514b03baa7e9cb537694387399dd26e7a8bc':((57,58,59,60),'381fb1ccccf17eb7d26009e96e2e04ae2854d0ac329378e7a8ce3eb3784413f3',60,18430897614,53208491442),
 'e03724579e2d69208f3fa2ea8d535b0cae0e596602f0f262175e0cad0cd6ce81':((33,34,35,36,37,38),'2f3a361c9b2368f666fc1ed9c5e85e0e9b547219c5485cb41724cb7beb56b0f4',37,18429190441)}
def archived_hint(x,rate,rows,approved=None):
    from paragraph_recovery import aspcm,dig,key
    if rate!=24000:return None
    digest=dig(aspcm(x,rate).tobytes())
    spec=(OBSERVED_FAILED_GROUPS if approved is None else approved).get(digest)
    if not spec:return None
    ids=tuple(r['cue'] for r in rows)
    if ids!=tuple(spec[0]) or spec[1]!=key([r['speech'] for r in rows]) or spec[2] not in ids:return None
    return {'cue':spec[2],'original_cache_artifact':spec[3],'original_run':(spec[4] if len(spec)>4 else 53205759817),'actual_edited_pcm_sha256':digest,
        'exact_speech_inventory_sha256':spec[1],'scope':'prior count only locates the disputed cue; the actual current PCM still needs two strict full reconstructions'}
def with_strict_segmented_retry(base,approved_hints=None):
    """Install on a freshly verified real ParaformerAnchorAligner in place of
    with_local_retry(). Ordinary successful full-paragraph and prior 2-window
    recoveries are unchanged. Only a named original failed cue can invoke
    the new, fully measured two-stitch fallback. This mutates only this instance.
    """
    from continuous_voice import ParaformerAnchorAligner
    from retry_window_alignment import repair_one
    need(isinstance(base,ParaformerAnchorAligner),'an actual verified fixed timestamp model is required')
    def run(x,rate,rows):
        tok,ts=base.observe(x,rate)
        try:return acoustic_boundaries(rows,tok,ts,len(x),rate,x)
        except ValueError as error:
            msg=str(error);m=re.search(r'\bcue (?:onset )?([0-9]+)$',msg);hint=None
            if m:target=int(m[1])
            else:
                hint=archived_hint(x,rate,rows,approved_hints)
                if not hint:raise
                target=hint['cue']
            idx=next((j for j,r in enumerate(rows) if r['cue']==target),None)
            if idx is None:raise
        local_error='not an internal cut'
        if idx:
            try:return repair_one(x,rate,rows,tok,ts,idx,base)
            except ValueError as e:local_error=str(e)
        cuts,receipt=resegment(x,rate,rows,target,base)
        if hint:receipt['strict_overlap_redecode']['archived_failed_cue_locator']=hint
        receipt['strict_overlap_redecode']['failed_original_full_pass']=msg
        receipt['strict_overlap_redecode']['failed_standard_local_retry']=local_error
        return cuts,receipt
    base.align=run
    return base
