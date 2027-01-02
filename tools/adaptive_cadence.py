"""Deterministic alternative-take screening of actual complete contextual speech.
Never time-stretch, reconstruct missing speech, or judge subjective naturalness.
Only consider a second real provider take for unusually slow/fast measured pacing.
"""
from __future__ import annotations
import hashlib,json,math,re,os
from pathlib import Path
import numpy as np
from continuous_voice import norm,text_alignment
from natural_voice_provider import reduce_excess_quiet
POLICY={"id":"actual-cadence-select-v1","primary_seed":20270101,"alternate_seed":20270102,
        "redis_primary_seed":20270102,
        "preferred_min_units_per_second":3.1,"preferred_max_units_per_second":5.5,
        "review_min_units_per_second":2.65,"review_max_units_per_second":6.5,
        "minimum_units_for_retry":35,"lexical_coverage_floor":.78,"max_coverage_loss":.035,
        "retry_min_units_per_second":2.8,"retry_max_units_per_second":6.1}
def units(text):
    han=len(re.findall(r"[\u3400-\u9fff]",text))
    latin=sum(max(1,math.ceil(len(x)/3)) for x in re.findall(r"[A-Za-z]+",text))
    digits=len(re.findall(r"[0-9]",text))
    return han+latin+digits
def pcmsha(x):
    p=np.rint(np.clip(x,-1,32767/32768)*32768).astype("<i2")
    return hashlib.sha256(p.tobytes()).hexdigest()
def profile(x,rate,text,aligner,lexical=False):
    y,pause=reduce_excess_quiet(x,rate);dur=len(y)/rate;u=units(text)
    value={"source_units":u,"edited_seconds":dur,"units_per_second":u/dur,"raw_pcm16_sha256":pcmsha(x),"candidate_pcm16_sha256":pcmsha(y),"pause_samples_removed":pause["removed_samples"]}
    if lexical:
        tokens,_=aligner.observe(y,rate);ref=norm(text);observed="".join(norm(t) for t in tokens)
        matches,_,edits=text_alignment(ref,observed)
        value.update({"recognizer_coverage":len(matches)/max(1,len(ref)),"recognizer_edit_rate":edits/max(1,len(ref),len(observed)),"recognized_units":observed})
    return value
def violation(r):
    return max(0,POLICY["preferred_min_units_per_second"]-r,r-POLICY["preferred_max_units_per_second"])
def choose(raw,aligner,text,ctx,receipt_path):
    primary=POLICY["redis_primary_seed"] if "R E D I S" in text else POLICY["primary_seed"]
    alternative=POLICY["primary_seed"] if primary==POLICY["alternate_seed"] else POLICY["alternate_seed"]
    x,rate=raw(text,{**ctx,"seed":primary});p=profile(x,rate,text,aligner)
    candidates=[{"seed":primary,**p}];choice=x;selected=primary
    if p["source_units"]>=POLICY["minimum_units_for_retry"] and not POLICY["retry_min_units_per_second"]<=p["units_per_second"]<=POLICY["retry_max_units_per_second"]:
        p=profile(x,rate,text,aligner,True);candidates[0]={"seed":primary,**p}
        retry=dict(ctx);retry["seed"]=alternative
        x2,r2=raw(text,retry)
        if rate!=r2:raise ValueError("alternate generated different sample rate")
        b=profile(x2,rate,text,aligner,True);candidates.append({"seed":alternative,**b})
        # A quicker, incomplete take is never preferred. The independent cue ASR
        # and strict acoustic alignment after this choice still have to pass.
        if (b["raw_pcm16_sha256"]!=p["raw_pcm16_sha256"] and
            b["recognizer_coverage"]>=max(POLICY["lexical_coverage_floor"],p["recognizer_coverage"]-POLICY["max_coverage_loss"]) and
            b["recognizer_edit_rate"]<=p["recognizer_edit_rate"]+.035 and
            violation(b["units_per_second"])+.12<violation(p["units_per_second"])):
            choice=x2;selected=alternative
    val=next(z for z in candidates if z["seed"]==selected)
    receipt={"schema":"actual-cadence-selection/1","group":ctx["group"],"cue_ids":ctx["cues"],"text_sha256":ctx["capture_text_sha256"],"policy":POLICY,
             "selected_seed":selected,"selected_raw_pcm16_sha256":val["raw_pcm16_sha256"],"candidates":candidates,
             "outside_preferred_pace":violation(val["units_per_second"])>0,
             "extreme_pace_review":val["source_units"]>=POLICY["minimum_units_for_retry"] and not POLICY["review_min_units_per_second"]<=val["units_per_second"]<=POLICY["review_max_units_per_second"],
             "human_listened":False,"limitations":"Approximate content-unit pace, recognition coverage and pause evidence do not prove natural speech."}
    pth=Path(receipt_path);pth.parent.mkdir(parents=True,exist_ok=True)
    if pth.exists():raise ValueError("refusing to overwrite selected-take evidence")
    pth.write_text(json.dumps(receipt,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")
    return choice,rate
