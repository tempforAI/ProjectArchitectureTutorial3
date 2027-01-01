"""Retry only a real failed contextual paragraph, on the same stock voice.
A candidate must pass actual acoustic alignment and a provisional independent
cue recognizer screen. No speech reconstruction, no timing interpolation,
no global speed changes or subjective listening claims.
"""
from __future__ import annotations
from pathlib import Path
import json,hashlib
import numpy as np
from paragraph_recovery import key
from adaptive_cadence import profile,pcmsha,POLICY,violation
from natural_voice_provider import reduce_excess_quiet
from dual_speech_screen import review
from direct_adjacent_repeat import anchored_repeat
def need(ok,why):
    if not ok:raise ValueError(why)
def pcmhash(x):
    return pcmsha(x)
def cue_sha(rows):
    return key([{"cue":r["cue"],"text":r["speech"],"caption":r["caption"]} for r in rows])
def historical_alignment(bank_root,y,rate,rows,basis):
    """Only use actual prior observed-token evidence restored from locked cache."""
    digest=pcmhash(y);cs=cue_sha(rows);ids=[r["cue"] for r in rows]
    found=[]
    for path in Path(bank_root).glob("*.alignment.json"):
        if not path.is_file() or path.is_symlink():continue
        r=json.loads(path.read_text());i=r.get("identity",{});e=r.get("evidence")
        if i.get("actual_edited_pcm_sha256")!=digest or i.get("cue_source_sha256")!=cs or i.get("cues")!=ids or i.get("rate")!=rate or i.get("basis")!=basis:continue
        need(r.get("key")==path.name.split(".")[0]==key(i) and key(e)==r.get("evidence_sha256"),"historical acoustic receipt digest differs")
        cuts,ev=e["cuts"],e["receipt"]
        need(len(cuts)==len(ids) and cuts[0]==0 and all(type(c) is int and 0<=c<len(y) for c in cuts) and all(a<b for a,b in zip(cuts,cuts[1:])) and [x["cue"] for x in ev["boundary_evidence"]]==ids and ev.get("token_timestamps"),"historical acoustic receipt bounds differ")
        found.append((cuts,ev,i["alignment_lock"],r["evidence_sha256"]))
    if not found:return None
    # Each actual receipt must refer to the identical PCM and words. Pick a
    # deterministic prior accepted record; do not manufacture new tokens.
    cuts,ev,lock,evid=sorted(found,key=lambda x:x[3])[0]
    ev=dict(ev);ev["historical_verified_alignment"]={"alignment_lock":lock,"actual_edited_pcm_sha256":digest,"prior_evidence_sha256":evid,"new_recognition":False}
    return cuts,ev
class PreflightAligner:
    def __init__(self,actual):
        self.actual=actual;self.compute=actual.align;self.basis=actual.basis;self.original_aligner=actual;self._ready={}
    def identity(self,y,rate,rows):return (pcmhash(y),rate,cue_sha(rows))
    def ready(self,y,rate,rows,cuts,evidence):
        self._ready[self.identity(y,rate,rows)]=(cuts,evidence)
    def align(self,y,rate,rows):
        sig=self.identity(y,rate,rows)
        if sig in self._ready:return self._ready.pop(sig)
        return self.compute(y,rate,rows)
class ProvisionalRecognizer:
    def __init__(self,model_dir):
        import sherpa_onnx as so
        path=Path(model_dir)
        self.rec=so.OfflineRecognizer.from_paraformer(tokens=str(path/"tokens.txt"),paraformer=str(path/"model.int8.onnx"),num_threads=2)
    def observe(self,y,rate):
        stream=self.rec.create_stream();stream.accept_waveform(rate,np.asarray(y,np.float32));self.rec.decode_stream(stream);return stream.result.text
    def screen(self,y,rate,rows,cuts,ev):
        hits=[];tokens=ev["token_timestamps"]
        for i,r in enumerate(rows):
            a=cuts[i];b=(cuts[i+1] if i+1<len(cuts) else len(y))
            raw="".join(t["token"].replace("@@","") for t in tokens if max(0.,a/rate-.065)<=t["onset"]<b/rate-.027)
            small=self.observe(y[a:min(len(y),b+round(.035*rate))],rate)
            flags=review(r["caption"],r["speech"],raw,small)
            flags.extend(anchored_repeat(r["caption"],r["speech"],raw,small))
            if flags:hits.append({"cue":r["cue"],"caption":r["caption"],"paragraph_asr":raw,"independent_pcm_asr":small,"flags":flags})
        return {"screening_only":True,"human_listened":False,"high_priority_flags":sum(f["priority"]=="high" for h in hits for f in h["flags"]),"items":hits,"method":"Independent provisional PCM screen; final encoded AAC still requires the mandatory full dual-family check."}
def select_verified(raw_provider,actual_aligner,preflight,small,bank_root,text,ctx,rows,selected_seed,locked_variant=False,prior_rejected=None,force_pace=False):
    """Try at most the fixed three same-voice seeds; never change the words.
    Existing explicitly targeted variant may be locked so its settings SHA is honored.
    """
    order=[selected_seed]+[s for s in (20270101,20270102,20270103) if s!=selected_seed and not locked_variant]
    rejected=set(prior_rejected or []);trials=[]
    for seed in order:
        controls=dict(ctx);controls["seed"]=seed
        x,rate=raw_provider(text,controls);rawsha=pcmhash(x)
        if rawsha in rejected:
            trials.append({"seed":seed,"raw_pcm16_sha256":rawsha,"rejected":"known failed original PCM"});continue
        y,pause=reduce_excess_quiet(x,rate);p=profile(x,rate,text,actual_aligner)
        pace=p["units_per_second"];pid={"seed":seed,"raw_pcm16_sha256":rawsha,"edited_pcm16_sha256":pcmhash(y),"units_per_second":pace}
        try:
            previous=historical_alignment(bank_root,y,rate,rows,actual_aligner.basis)
            cuts,ev=previous if previous is not None else preflight.compute(y,rate,rows)
            dual=small.screen(y,rate,rows,cuts,ev)
        except ValueError as err:
            trials.append({**pid,"rejected":"strict real acoustic alignment","detail":str(err)});continue
        if dual["high_priority_flags"]>0:
            trials.append({**pid,"rejected":"provisional dual recognition flags","screen":dual});continue
        if (force_pace or p["source_units"]>=POLICY["minimum_units_for_retry"]) and not POLICY["review_min_units_per_second"]<=pace<=POLICY["review_max_units_per_second"]:
            trials.append({**pid,"rejected":"extreme contextual pace","screen":dual});continue
        trials.append({**pid,"accepted":True,"source":"verified historical measurement" if previous is not None else "fresh actual acoustic measurement","screen":dual})
        preflight.ready(y,rate,rows,cuts,ev)
        return x,rate,seed,{"group":ctx["group"],"cue_ids":ctx["cues"],"selected_seed":seed,"selected_raw_pcm16_sha256":rawsha,"trials":trials,"human_listened":False}
    raise GroupRecoveryFailed(trials)
class GroupRecoveryFailed(ValueError):
    def __init__(self,trials):
        self.trials=trials
        super().__init__("all locked same-voice takes failed real timing/content/pace gates: "+json.dumps(trials,ensure_ascii=False))
