"""Conservative fallback for a failed acoustic cue, never an estimated subtitle boundary.
On failure only: obtain two fresh overlapping local ASR views. Splice observations
between corroborated left/right lexical-time anchors. Require both views to give an
independently valid strict alignment and the same target time within 90 ms. Otherwise
leave the paragraph failed. Never removes, splits or regenerates audio.
"""
import re,numpy as np
from continuous_voice import acoustic_boundaries,text_alignment,norm,need
def seed_time(rows,idx,tok,times):
    ref=''.join(norm(r['speech']) for r in rows);target=sum(len(norm(r['speech'])) for r in rows[:idx]);end=target+len(norm(rows[idx]['speech']))
    obs=''.join(norm(x) for x in tok);mapped=[t for t,x in zip(times,tok) for _ in norm(x)]
    matches,_,_=text_alignment(ref,obs);near=[(k,mapped[matches[k]]) for k in range(target,min(end,target+4)) if k in matches]
    need(near,'no original observed token near failed cue');return near[0][1]
def anchor4(tok,ts,lt,ls,t,leftside):
    out=[]
    for i in range(0,len(tok)-3):
        a=[norm(v) for v in tok[i:i+4]]
        if not all(a) or len(set(''.join(a)))<3:continue
        if leftside and not t-3.6<=ts[i]<=ts[i+3]<=t-.22:continue
        if not leftside and not t+.28<=ts[i]<=ts[i+3]<=t+3.6:continue
        for j in range(0,len(lt)-3):
            if [norm(v) for v in lt[j:j+4]]!=a:continue
            error=max(abs(ts[i+k]-ls[j+k]) for k in range(4))
            if error>.23:continue
            # Nearest exact words keep the locally replaced transcript minimal.
            out.append((abs(t-(ts[i+3] if leftside else ts[i])),error,i,j))
    return sorted(out)
def repair_one(x,rate,rows,original_tokens,original_times,idx,engine):
    tm=seed_time(rows,idx,original_tokens,original_times);good=[];logs=[]
    for before,after in [(4.4,4.6),(5.5,5.6),(6.5,4.5),(3.9,6.2)]:
        lo=max(0,round((tm-before)*rate));hi=min(len(x),round((tm+after)*rate))
        if hi-lo<2*rate or [lo,hi] in [z['window_samples'] for z in logs]:continue
        lt,ls=engine.observe(np.asarray(x[lo:hi],dtype=np.float32),rate);ls=[t+lo/rate for t in ls]
        entry={'window_samples':[lo,hi],'observed_times_source':'actual local recognition on this PCM excerpt, offset by exact excerpt start','local_tokens':lt,'absolute_token_onsets':ls}
        logs.append(entry)
        left=anchor4(original_tokens,original_times,lt,ls,tm,True);right=anchor4(original_tokens,original_times,lt,ls,tm,False)
        if not left or not right:entry['rejected']='four-token lexical and temporal bracket absent';continue
        _,_,l1,l2=left[0];_,_,r1,r2=right[0];l1+=4;l2+=4
        if not (l1<=r1 and l2<r2):entry['rejected']='empty or conflicting ASR splice';continue
        tok=list(original_tokens[:l1])+lt[l2:r2]+list(original_tokens[r1:]);ts=list(original_times[:l1])+ls[l2:r2]+list(original_times[r1:])
        if any(a>b for a,b in zip(ts,ts[1:])):entry['rejected']='nonmonotone measured onsets';continue
        try:cuts,ev=acoustic_boundaries(rows,tok,ts,len(x),rate,x)
        except ValueError as e:entry['rejected']=str(e);continue
        # Require the repaired cue to begin on its first lexical unit, not another rescue.
        br=ev['boundary_evidence'][idx]
        if br.get('first_match')!=0 or br.get('source') not in ('real matched token onset','homophone token onset with matched right context'):
            entry['rejected']='the new view still lacks the first lexical unit';continue
        entry['splice']={'original_token_range':[l1,r1],'local_token_range':[l2,r2],'left_four':lt[l2-4:l2],'right_four':lt[r2:r2+4]};entry['target_boundary_sample']=cuts[idx]
        for pc,pe,old in good:
            if abs(pc[idx]-cuts[idx])<=round(.09*rate) and all(abs(a-b)<=round(.11*rate) for a,b in zip(pc,cuts)):
                pe['local_redecode']={'target_cue':rows[idx]['cue'],'unchanged_pcm':True,'screening_only':True,'same_model_two_views':True,'window_evidence':logs,
                    'agreement_samples':abs(pc[idx]-cuts[idx]),'max_all_cues_disagreement_samples':max(abs(a-b) for a,b in zip(pc,cuts)),'selected_prior_window':old['window_samples'],'exact_anchor_tokens_required_each_side':4}
                return pc,pe
        good.append((cuts,ev,entry))
    raise ValueError(f'no two independently aligned local windows for cue {rows[idx]["cue"]}')
class LocalRetryAligner:
    def __init__(self,base):self.base=base;self.basis=base.basis;self.original_aligner=base
    def align(self,x,rate,rows):
        tok,ts=self.base.observe(x,rate)
        try:return acoustic_boundaries(rows,tok,ts,len(x),rate,x)
        except ValueError as e:
            m=re.search(r'(?:cue )([0-9]+)$',str(e))
            if not m:raise
            idx=next((j for j,r in enumerate(rows) if r['cue']==int(m[1])),None)
            if idx is None or idx==0:raise
            return repair_one(x,rate,rows,tok,ts,idx,self.base)

def with_local_retry(checked_aligner):
    """Opt in on a freshly initialized, hash-verifying real aligner (before bank.aligner).
    Preserve its existing model identity and source hashes in the rendered speech receipt.
    """
    from continuous_voice import ParaformerAnchorAligner
    need(isinstance(checked_aligner,ParaformerAnchorAligner),'real pinned Paraformer aligner required')
    checked_aligner.align=LocalRetryAligner(checked_aligner).align
    return checked_aligner
