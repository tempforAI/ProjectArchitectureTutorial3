#!/usr/bin/env python3
"""Batch-render the complete spoken edition; publish no partial or unverified set."""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request

BATCH_SIZE=2
N_BATCHES=21
BASELINE="4d6997d9b8914699026dc7ece1696d1923ba6acc"
LOCK="course/natural-voice-request.json"
REQUEST={"schema":1,"edition":"no-code-v3","total":42,"speaker":14,"fps":24,"batch_size":6}
SOURCE_COMMIT="1f9e492ddf603499b701d7b5c8834b1b366a485a"
IDS=[
"ch01-methodology",
"ch02-01-monolith","ch02-02-layered","ch02-03-modular-monolith",
"ch02-04-hexagonal-clean","ch02-05-soa-esb","ch02-06-microservices",
"ch02-07-event-driven","ch02-08-cqrs-event-sourcing","ch02-09-serverless",
"ch02-10-evolution","ch02-11-decision-tree",
"ch03-01-cohesion-coupling","ch03-02-solid","ch03-03-design-patterns",
"ch03-04-when-to-use-patterns","ch03-05-ddd-tactical","ch03-06-module-layers","ch03-07-decision-tree",
"ch04-01-redis","ch04-02-kafka","ch04-03-rabbitmq-rocketmq","ch04-04-mysql-postgresql",
"ch04-05-elasticsearch","ch04-06-mongodb","ch04-07-nginx-gateway","ch04-08-nacos-consul",
"ch04-09-docker-kubernetes","ch04-10-observability","ch04-11-tool-selection",
"ch05-01-cap-base","ch05-02-cache-consistency","ch05-03-idempotency",
"ch05-04-distributed-transactions","ch05-05-rate-limit-circuit-breaker","ch05-06-distributed-id-lock",
"ch06-01-day-one-monolith","ch06-02-add-redis","ch06-03-add-kafka",
"ch06-04-microservices","ch06-05-big-sale","ch06-06-retrospective"]
KINDS={"flow","compare","boundary","queue","timeline","decision","ledger"}

def require(ok,why):
    if not ok: raise ValueError(why)
def read_json(path):
    require(path.is_file() and not path.is_symlink(),"not a regular JSON file: "+str(path))
    return json.loads(path.read_text(encoding="utf-8"))
def write_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda:stream.read(1048576),b""): h.update(block)
    return h.hexdigest()
def source_identity():
    value=os.environ.get("GITHUB_SHA","")
    require(re.fullmatch("[0-9a-f]{40}",value),"missing exact source GITHUB_SHA")
    require(subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()==value,"checkout is not exact source")
    return value
def load_course(root):
    require(read_json(root/"course/render-request.json")==REQUEST,"review unexpected render-request parameters")
    lessons=read_json(root/"course/lessons.json");seconds=read_json(root/"course/source-seconds.json"); counts=read_json(root/"course/source-counts.json")
    require(isinstance(lessons,list) and [x.get("id") for x in lessons]==IDS,"need all 42 original ids in order")
    require(set(seconds)==set(IDS)==set(counts),"original duration/count list differs")
    integer=lambda x:isinstance(x,int) and not isinstance(x,bool)
    for lesson in lessons:
        lid=lesson["id"]
        require(all(isinstance(lesson.get(k),str) and lesson[k].strip() for k in ("title","question","answer")),lid+" missing text")
        require(isinstance(seconds[lid],(int,float)) and not isinstance(seconds[lid],bool) and math.isfinite(seconds[lid]) and seconds[lid]>0,lid+" invalid original duration")
        require(isinstance(lesson.get("exercise"),dict) and all(isinstance(lesson["exercise"].get(k),str) and lesson["exercise"][k] for k in ("prompt","answer")),lid+" missing applied exercise")
        require(isinstance(lesson.get("sources"),dict) and all(lesson["sources"].get(k) for k in ("chapter","srt","code")),lid+" missing original links")
        require(isinstance(lesson.get("coverage"),list) and len(lesson["coverage"])>=4 and all(isinstance(x,str) and x for x in lesson["coverage"]),lid+" missing explicit coverage references")
        scenes=lesson.get("scenes")
        require(isinstance(scenes,list) and 4<=len(scenes)<=18,lid+" incomplete scenes")
        for scene in scenes:
            require(scene.get("kind") in KINDS and isinstance(scene.get("title"),str),lid+" invalid scene")
            items=scene.get("items");beats=scene.get("beats")
            require(isinstance(items,list) and 2<=len(items)<=4,lid+" invalid diagram items")
            require(all(isinstance(i,dict) and all(isinstance(i.get(k),str) and i[k].strip() for k in ("label","detail")) for i in items),lid+" incomplete item labels")
            require(isinstance(beats,list) and 1<=len(beats)<=18,lid+" invalid beats")
            for beat in beats:
                require(isinstance(beat.get("say"),str) and beat["say"].strip(),lid+" empty narration")
                require(integer(beat.get("focus")) and 0<=beat["focus"]<len(items),lid+" invalid focus")
                require(("from" in beat)==("to" in beat),lid+" incomplete transfer")
                if "from" in beat:
                    require(all(integer(beat[k]) and 0<=beat[k]<len(items) for k in ("from","to")),lid+" transfer out of range")
                if "speech" in beat:
                    require(isinstance(beat["speech"],str) and beat["speech"].strip(),lid+" empty speech override")
        original=counts[lid]["han"];actual=len(re.findall(r"[\u3400-\u9fff]","".join(b["say"] for scene in scenes for b in scene["beats"])))
        require(actual>=original,lid+f" narrated content compressed: {actual} < {original}")
        require(any(s.get("evidence") for s in scenes),lid+" no concrete business visualization")
    return lessons,seconds

def voice_lock(root):
    cfg=read_json(root/LOCK)
    frozen={"course/lessons.json":"eacdab96ae2583a4872f309f9b49fe6729fe13d7",
            "course/source-counts.json":"4423aef6f58c1546839de5a00f4313cb5bc7be10",
            "course/source-seconds.json":"c28ba2dbd20a93a94567526f714e308a839af7da",
            "tools/draw.py":"9533f3e2d8a2f0cec1d6ff7fb3f5fa685682aa5a"}
    for rel,want in frozen.items():
        actual=subprocess.check_output(["git","hash-object",str(root/rel)],text=True).strip()
        require(actual==want,"published knowledge/animation source altered: "+rel)
    require(cfg["schema"]==1 and cfg["edition"]=="no-code-v3-natural-voice" and cfg["baseline"]==BASELINE
            and cfg["total"]==42 and cfg["batch_size"]==BATCH_SIZE and cfg["fps"]==24
            and cfg["continuous_narration"] is True,"unexpected natural voice request")
    require(isinstance(cfg.get("provider"),dict) and bool(cfg["provider"].get("id")) and bool(cfg["provider"].get("speaker")),"unlocked provider")
    return cfg,digest(root/LOCK)

def validate_speech(value,lid,timing,guard_required=False):
    guard=value.get("terminal_guard")
    gap_ok=(value.get("inserted_silence_samples")==0 and guard is None and not guard_required)
    if guard is not None:
        gap_ok=(value.get("inserted_silence_samples")==4800 and value.get("between_cue_inserted_silence_samples")==0
                and guard.get("added_zero_samples")==4800 and guard.get("application_count")==1
                and guard.get("native_prefix_preserved_sample_exact") is True
                and guard.get("all_original_cue_ends_preserved") is True
                and guard.get("source_caption_bytes_preserved") is True
                and guard.get("native_generated_samples")+4800==timing["total_samples"]
                and timing.get("terminal_guard")==guard)
    require(gap_ok,lid+" invalid continuous narration or terminal-only export guard")
    require(value.get("schema")=="v3-continuous-narration-evidence/1" and value.get("id")==lid and timing.get("id")==lid
            and value.get("all_cues")==len(timing["lines"])
            and value.get("all_cues_aligned") is True and value.get("all_spoken_text_retained") is True
            and value.get("human_listened") is False
            and value.get("per_cue_audio_trimming") is False
            and 0<value.get("continuous_paragraphs",0)==value.get("synthesis_calls")<value["all_cues"]
            and value.get("groups_with_multiple_cues",0)>0
            and value.get("alignment_basis")==timing.get("alignment_basis")
            and value.get("model")==timing.get("model") and value.get("speaker")==timing.get("speaker")
            and isinstance(value.get("groups"),list) and len(value["groups"])==value["continuous_paragraphs"]
            and (value.get("pause_processing") is None or len(value["pause_processing"])==value["continuous_paragraphs"]),
            lid+" incomplete actual continuous speech and alignment evidence")
    return value

def plan(root,output):
    source=source_identity();lessons,_=load_course(root);cfg,locksha=voice_lock(root)
    if os.environ.get("GITHUB_REF")=="refs/heads/edition/natural-voice-v3":
        prod=read_json(root/"course/production-voice-request.json")
        require(prod.get("baseline")==BASELINE and prod.get("voice_lock_sha256")==locksha
                and prod.get("approved_for_full_production") is True and len(prod.get("verified_pilots",[]))>=2,
                "no locked actual pilot production authorization")
    matrix={"include":[{"batch":f"{i//BATCH_SIZE:02}","ids":[x["id"] for x in lessons[i:i+BATCH_SIZE]]} for i in range(0,42,BATCH_SIZE)]}
    if output:
        with output.open("a",encoding="utf-8") as stream:
            stream.write("matrix="+json.dumps(matrix,separators=(",",":"))+"\nsource="+source+"\n")
    print(json.dumps({"source":source,"lessons":42,"batches":N_BATCHES,"voice_lock_sha256":locksha,"matrix":matrix},separators=(",",":")))

def model(root,destination):
    from natural_voice_provider import prepare
    cfg,_=voice_lock(root);prepare(root,cfg,destination)

def public_names(lid):
    return [lid+s for s in (".mp4",".srt",".timing.json",".qa.json",".contact.png","-poster.png",".asr.json",".speech.json")]
def checked_qa(path,lid,seconds):
    qa=read_json(path);checks=qa.get("checks",{})
    require(qa.get("schema")==1 and qa.get("id")==lid and qa.get("passed") is True,lid+" failed measured QA")
    require(bool(checks) and all(x is True for x in checks.values()) and checks.get("completed_all_measurements") is True,lid+" incomplete QA")
    require(math.isclose(float(qa["media"]["original_seconds"]),seconds,abs_tol=1e-6),lid+" changed original duration")
    require(bool(qa.get("unverified")),lid+" missing review limitations")
    return qa
def render_batch(root,batch,model_dir,asr_model,work,dist,resume=None,repair_request=None,locked=None,approved_dir=None):
    source=source_identity();lessons,seconds=load_course(root);cfg,locksha=voice_lock(root)
    require(re.fullmatch("[0-9]{2}",batch) and 0<=int(batch)<N_BATCHES,"batch must be 00 through 20")
    selected=lessons[int(batch)*BATCH_SIZE:(int(batch)+1)*BATCH_SIZE]
    require(len(selected)==BATCH_SIZE and not work.exists() and not dist.exists(),"render directories must be fresh")
    work.mkdir(parents=True);dist.mkdir(parents=True)
    repair=None
    if resume is not None:
        repair=read_json(repair_request);rr=read_json(resume/"cache-restore.json")
        require(repair["batch"]==batch==rr["batch"] and repair["original_source"]==rr["source_sha"] and repair["original_run"]==rr["source_run"],"invalid restored source/batch identity")
        for name in ("paragraph-cache","candidate-take-cache"):
            if (resume/name).is_dir():shutil.copytree(resume/name,work/name)
    else:require(repair_request is None,"repair requires verified raw-cache restore")
    sys.path.insert(0,str(root/"tools"))
    from continuous_voice import narrate,ParaformerAnchorAligner,cue_rows,group_plan,cached_synthesizer
    from natural_voice_provider import create,reduce_excess_quiet
    from dual_speech_screen import screen
    from paragraph_recovery import ParagraphBank,key
    from resegment_alignment import with_strict_segmented_retry as with_local_retry
    from adaptive_cadence import choose,pcmsha,profile,violation,POLICY as CADENCE_POLICY
    from strict_group_recovery import PreflightAligner,ProvisionalRecognizer,select_verified,GroupRecoveryFailed
    from strict_archive_variants import effective_variants
    from scoped_group_split import apply_splits,verify_split_pace
    from official_acoustic_replay import OfficialAcousticIndex
    from approved_erp_excerpt import ApprovedERP
    from terminal_guard import apply_terminal_guard
    from verify_terminal_guard import verify_encoded_terminal_guard
    from draw import render,make_plate
    synth,model_info,speaker,aligner_dir,pair_fn=create(root,cfg,model_dir)
    aligner=with_local_retry(ParaformerAnchorAligner(aligner_dir,threads=2));records=[]
    preflight=PreflightAligner(aligner);aligner.align=preflight.align
    small=ProvisionalRecognizer(asr_model)
    ix=OfficialAcousticIndex.from_zip(locked/"cache.zip",read_json(locked/"artifacts.json")["artifacts"],repair,root/"course/lessons.json",(locked/"previous-request.json").read_bytes() if (locked/"previous-request.json").is_file() else None,verified_restore=resume) if locked is not None else None
    approved=ApprovedERP(approved_dir/"approved-erp.zip",read_json(approved_dir/"artifacts.json")["artifacts"],root/"course/lessons.json") if approved_dir is not None else None
    voice_files=["tools/natural_worker.cpp","tools/natural_voice_provider.py","tools/adaptive_cadence.py","course/natural-voice-request.json"]
    voice_identity=key({p:digest(root/p) for p in voice_files})
    alignment_identity=key({p:digest(root/p) for p in ["tools/continuous_voice.py","tools/retry_window_alignment.py","tools/resegment_alignment.py","course/natural-voice-request.json"]})
    actual_calls=[]
    def measured_generate(text,ctx):
        x,rate=synth(text,ctx)
        actual_calls.append({"lesson":ctx["id"],"group":ctx["group"],"seed":ctx.get("seed",20270101),"raw_samples":int(len(x))})
        return x,rate
    take_cache=cached_synthesizer(approved.wrap_raw(measured_generate) if approved else measured_generate,work/"candidate-take-cache",voice_identity)
    require(cfg["cadence_policy"]==CADENCE_POLICY,"unapproved cadence selection parameters")
    failed=[]
    for lesson in selected:
        try:
            lid=lesson["id"];folder=work/lid
            prior=resume/"prior-dist"/lid if resume is not None else None
            if prior is not None and prior.is_dir():
                from restore_voice_partial_media import previous_media_proof
                proof=previous_media_proof(resume,lid,repair)
                names=public_names(lid);require(set(x.name for x in prior.iterdir())==set(names),"missing previous accepted media")
                q=checked_qa(prior/(lid+".qa.json"),lid,seconds[lid])
                validate_speech(read_json(prior/(lid+".speech.json")),lid,read_json(prior/(lid+".timing.json")),guard_required=True)
                a=read_json(prior/(lid+".asr.json"));require(a["dual_content_screen"]["high_priority_flags"]==0 and q["terminal_guard_check"]["original_native_clock_covered"] is True,"prior media not accepted")
                destination=dist/lid;shutil.copytree(prior,destination)
                records.append({"id":lid,"source":source,"media_source":proof["source_of_accepted_artifact"],"previous_media_provenance":proof,"measured_qa_passed":True,"duration_seconds":q["media"]["durations_seconds"]["format"],"reused_exact_verified_media":True,"reused_exact_original_course":proof["original_or_repair"]=="original-production","files":{n:{"sha256":digest(destination/n),"bytes":(destination/n).stat().st_size} for n in names}})
                print(json.dumps({"id":lid,"phase":"reuse exact previously accepted media","media_source":proof["source_of_accepted_artifact"]}),flush=True)
                continue
            print(json.dumps({"id":lid,"phase":"continuous-paragraph-synthesis","source":source}),flush=True)
            pause_receipts=[];cadence_receipts=[];strict_receipts=[];calls_before=len(actual_calls)
            variants={}
            if repair:
                variants=effective_variants(repair,rr,lid)
                require(all(tuple(z["cues"])==ids and z["seed"] in (20270101,20270102,20270103) for ids,z in variants.items()),"bad scoped redo")
            active_pairs=pair_fn
            overrides=[x for x in (repair or {}).get("speech_overrides",[]) if x["lesson"]==lid]
            if overrides:
                initial=cue_rows(lesson,pair_fn)
                for z in overrides:
                    rr=initial[z["cue"]-1]
                    require(rr["caption"]==z["caption"] and rr["speech"]==z["old_speech"],"narrow spoken override differs")
                def active_pairs(beat):
                    return [(c,next((z["new_speech"] for z in overrides if c==z["caption"] and t==z["old_speech"]),t)) for c,t in pair_fn(beat)]
            rows=cue_rows(lesson,active_pairs);planned=group_plan(rows)
            planned,strict_split_ids,split_notices=apply_splits(lid,rows,planned,repair or {},locked)
            if approved and lid=="ch02-05-soa-esb":
                require([[r["cue"] for r in g] for g in planned[:2]]==[list(range(1,6)),list(range(6,11))],"approved ERP scene plan differs")
                planned=[rows[:1],rows[1:5],rows[5:9],rows[9:10]]+planned[2:]
                require(not any(ids in variants for ids in ((2,3,4,5),(6,7,8,9))),"approved user-heard groups must not be regenerated")
            bank=ParagraphBank(work/"paragraph-cache",lid,voice_identity,alignment_identity,variants={ids:{"settings_sha256":z["settings_sha256"],"prior_pcm_sha256":z["prior_pcm_sha256"]} for ids,z in variants.items()})
            bank.check_plan(planned)
            held={}
            def restored_or_take(text,ctrl):
                # Group ordinals may shift, but exact prior cue/text/seed PCM is reusable.
                import numpy as np,hashlib
                ids=tuple(ctrl["cues"]);controls={k:z for k,z in ctrl.items() if k not in {"id","group","cues","scene","capture_text_sha256","recovery_variant"}}
                ident={"schema":"raw-paragraph-pcm/1","lesson":lid,"cues":list(ids),"scene":ctrl["scene"],"voice_lock":voice_identity,"text_sha256":ctrl["capture_text_sha256"],"generation_controls":controls,"variant":bank.variants.get(ids)}
                sig=key(ident);q=bank.root/(sig+".raw.npz")
                if q.is_file():
                    with np.load(q,allow_pickle=False) as zz:
                        meta=json.loads(str(zz["meta"]));pcm=zz["pcm"]
                    require(meta["identity"]==ident and meta["key"]==sig and pcm.dtype==np.int16 and pcm.ndim==1 and len(pcm)==meta["samples"] and meta["rate"]==24000 and hashlib.sha256(pcm.tobytes()).hexdigest()==meta["pcm_sha256"],"restored candidate identity mismatch")
                    return pcm.astype(np.float32)/32768,24000
                return take_cache(text,ctrl)
            def banked_generate(text,ctx):
                chosen=held.get(tuple(ctx["cues"]))
                if chosen is not None:
                    raw,rate,chosen_seed,chosen_text=chosen
                    require(chosen_seed==ctx["seed"] and chosen_text==ctx["capture_text_sha256"],"preflight selected take identity differs")
                    return raw,rate
                return take_cache(text,ctx)
            raw_synth=bank.synthesizer(banked_generate)
            checked_aligner=ix.for_bank(bank,aligner) if ix else bank.aligner(aligner)
            if approved:checked_aligner=approved.wrap_alignment(bank,checked_aligner)
            def exact_candidate(variant,text,ctx):
                import numpy as np,hashlib
                controls={**ctx,"seed":variant["seed"]}
                tag=key([voice_identity,text,controls])
                require(tag==variant["candidate_take_key"],"approved archived candidate context differs")
                path=work/"candidate-take-cache"/(tag+".npz")
                require(path.is_file(),"archived candidate missing: no substitution")
                with np.load(path,allow_pickle=False) as z:
                    take=z["samples"];rate=int(z["rate"])
                    require(str(z["key"])==tag and str(z["sha256"])==hashlib.sha256(take.tobytes()).hexdigest() and rate==24000 and take.ndim==1,"corrupt archived candidate")
                require(pcmsha(take)==variant["target_raw_pcm_sha256"],"approved archived PCM differs")
                return take,rate
            def final_synth(text,ctx):
                ids=tuple(ctx["cues"]);variant=variants.get(ids);group=[rows[i-1] for i in ids]
                immutable_approved=bool(approved and lid=="ch02-05-soa-esb" and ids in ((2,3,4,5),(6,7,8,9)))
                identity={"voice_identity":voice_identity,"text_sha256":ctx["capture_text_sha256"],"cues":ctx["cues"],"policy":CADENCE_POLICY}
                if variant:identity["repair_variant"]=variant["settings_sha256"]
                choice_path=bank.root/("choice-"+key(identity)+".json")
                if not choice_path.exists():
                    if variant or immutable_approved:
                        if variant:require(variant["text_sha256"]==ctx["capture_text_sha256"],"targeted spoken text differs")
                        seed=variant["seed"] if variant else 20270101
                        attempted={**ctx,"seed":seed}
                        if variant:attempted["recovery_variant"]=variant["settings_sha256"]
                        take,rate=exact_candidate(variant,text,ctx) if variant and variant.get("reuse_existing_candidate") else take_cache(text,attempted);prof=profile(take,rate,text,aligner,not immutable_approved)
                        if variant:require(prof["raw_pcm16_sha256"]!=variant["prior_pcm_sha256"],"alternate produced the same rejected audio")
                        choice={"schema":"actual-cadence-selection/1","group":ctx["group"],"cue_ids":ctx["cues"],"text_sha256":ctx["capture_text_sha256"],"policy":CADENCE_POLICY,
                                "selected_seed":seed,"selected_raw_pcm16_sha256":prof["raw_pcm16_sha256"],"candidates":[{"seed":seed,**prof}],
                                "outside_preferred_pace":violation(prof["units_per_second"])>0,"extreme_pace_review":prof["source_units"]>=CADENCE_POLICY["minimum_units_for_retry"] and not CADENCE_POLICY["review_min_units_per_second"]<=prof["units_per_second"]<=CADENCE_POLICY["review_max_units_per_second"],"human_listened":False}
                        if variant:choice.update(repair_reason=variant["reason"],repair_variant=variant["settings_sha256"])
                        if immutable_approved:choice["approved_erp_exact_origin"]=True
                        write_json(choice_path,choice)
                    else:choose(take_cache,aligner,text,ctx,choice_path)
                choice=read_json(choice_path)
                if immutable_approved:
                    require(choice["selected_seed"]==20270101,"approved ERP seed changed")
                    raw,rate=take_cache(text,{**ctx,"seed":20270101})
                    strict_receipts.append({"group":ctx["group"],"cue_ids":ctx["cues"],"approved_erp_exact":True})
                    selected_seed=20270101
                else:
                    controls=dict(ctx)
                    if variant:controls["recovery_variant"]=variant["settings_sha256"]
                    try:
                        raw_provider=(lambda t,c:exact_candidate(variant,t,ctx)) if variant and variant.get("reuse_existing_candidate") else restored_or_take
                        raw,rate,selected_seed,strict=select_verified(raw_provider,aligner,preflight,small,bank.root,text,controls,group,choice["selected_seed"],locked_variant=bool(variant and variant.get("reuse_existing_candidate")),prior_rejected=[variant["prior_pcm_sha256"]] if variant else [],force_pace=ids in strict_split_ids)
                    except GroupRecoveryFailed as e:
                        write_json(folder/("strict-failure-"+str(ctx["group"])+".json"),{"cue_ids":ctx["cues"],"trials":e.trials});raise
                    strict_receipts.append(strict)
                    if selected_seed!=choice["selected_seed"]:
                        prior=variant["prior_pcm_sha256"] if variant else choice["selected_raw_pcm16_sha256"]
                        settings=key({"scope":"strict actual same-voice recovery","lesson":lid,"cues":list(ids),"prior":prior,"seed":selected_seed,"text":ctx["capture_text_sha256"]})
                        bank.variants[ids]={"settings_sha256":settings,"prior_pcm_sha256":prior}
                        prof=profile(raw,rate,text,aligner,True)
                        choice={"schema":"actual-cadence-selection/1","group":ctx["group"],"cue_ids":ctx["cues"],"text_sha256":ctx["capture_text_sha256"],"policy":CADENCE_POLICY,"selected_seed":selected_seed,"selected_raw_pcm16_sha256":prof["raw_pcm16_sha256"],"candidates":[{"seed":selected_seed,**prof}],"outside_preferred_pace":violation(prof["units_per_second"])>0,"extreme_pace_review":False,"human_listened":False,"repair_variant":settings,"reason":"strict real alignment/provisional content/pace selection"}
                        newid=key({"voice_identity":voice_identity,"text_sha256":ctx["capture_text_sha256"],"cues":ctx["cues"],"policy":CADENCE_POLICY,"repair_variant":settings})
                        newpath=bank.root/("choice-"+newid+".json")
                        if not newpath.exists():write_json(newpath,choice)
                held[ids]=(raw,rate,selected_seed,ctx["capture_text_sha256"])
                raw,rate=raw_synth(text,{**ctx,"seed":selected_seed})
                require(choice["policy"]==CADENCE_POLICY and choice["selected_raw_pcm16_sha256"]==pcmsha(raw) and choice["text_sha256"]==ctx["capture_text_sha256"],lid+" selected take receipt mismatch")
                cadence_receipts.append({**choice,"group":ctx["group"],"prior_group_ordinal":choice["group"]} if choice["group"]!=ctx["group"] else choice)
                final,pause=reduce_excess_quiet(raw,rate)
                pause_receipts.append({"group":ctx["group"],"cues":ctx["cues"],**pause})
                return final,rate
            narrate(lesson,final_synth,checked_aligner,folder,model=model_info,speaker=speaker,pair_fn=active_pairs,planned_groups=planned)
            bank.attach_receipt(folder,checked_aligner)
            speech_value=read_json(folder/(lid+".speech.json"))
            speech_value["pause_processing"]=pause_receipts
            speech_value["cadence_selection"]=cadence_receipts
            speech_value["strict_group_recovery"]=strict_receipts
            if split_notices:speech_value["scoped_semantic_split"]=verify_split_pace(speech_value,split_notices)
            speech_value["synthesis_calls_scope"]="Accepted continuous speech paragraphs; actual model calls, selected alternative takes and cache reuse are reported separately."
            speech_value["historical_candidate_takes"]=sum(len(r["candidates"]) for r in cadence_receipts)
            speech_value["actual_fresh_provider_calls"]=actual_calls[calls_before:]
            speech_value["recovery"]["new_provider_calls_scope"]="New selected raw checkpoints, not necessarily fresh model calls; see actual_fresh_provider_calls."
            speech_value["extreme_pace_review_groups"]=[r["group"] for r in cadence_receipts if r["extreme_pace_review"]]
            write_json(folder/(lid+".speech.json"),speech_value)
            apply_terminal_guard(folder,lid)
            speech_value=read_json(folder/(lid+".speech.json"))
            timing=read_json(folder/"timing.json")
            if approved and lid=="ch02-05-soa-esb":
                speech_value["approved_erp_excerpt"]=approved.verify_native(folder/"speech.wav",timing)
                write_json(folder/(lid+".speech.json"),speech_value)
            validate_speech(speech_value,lid,timing,guard_required=True)
            require(not speech_value["extreme_pace_review_groups"],lid+" unresolved extreme contextual-pacing candidates; raw audio retained for scoped repair")
            for line in timing["lines"]:make_plate(lesson,line["scene"],line["beat"],line["caption"])
            print(json.dumps({"id":lid,"phase":"render"}),flush=True)
            render(lesson,folder,24,poster=False);render(lesson,folder,24,poster=True)
            subprocess.run([sys.executable,str(root/"tools/check_render_natural.py"),"--out",str(folder),"--id",lid,"--source-seconds",str(seconds[lid])],cwd=root,check=True)
            qa=checked_qa(folder/(lid+".qa.json"),lid,seconds[lid])
            qa["terminal_guard_check"]=verify_encoded_terminal_guard(folder,lid)
            qa["checks"]["actual_encoded_audio_covers_complete_native_tail"]=True
            if approved and lid=="ch02-05-soa-esb":
                import wave,numpy as np
                pr=speech_value["approved_erp_excerpt"];start=pr["start_sample_in_course"];end=pr["end_sample_in_course"]
                actual=np.frombuffer(subprocess.check_output(["ffmpeg","-v","error","-nostdin","-xerror","-i",str(folder/(lid+".mp4")),"-map","0:a:0","-ac","1","-ar","24000","-f","f32le","-"]),dtype="<f4")
                with wave.open(str(folder/"speech.wav"),"rb") as w:
                    w.setpos(start);native=np.frombuffer(w.readframes(end-start),dtype="<i2").astype(np.float64)/32768
                require(len(actual)>=end and len(native)==1082664,"approved excerpt does not fit actual AAC")
                corr=float(np.corrcoef(native,actual[start:end])[0,1])
                require(math.isfinite(corr) and corr>=.95,"actual AAC approved excerpt differs in timing or voiced content")
                qa["approved_erp_excerpt_aac"]={"native_approved_pcm16_sha256":pr["approved_excerpt_pcm16_sha256"],"native_samples":len(native),"decoded_correlation":corr,"actual_source_clock_covered":True,"no_claim_lossy_aac_bit_identity":True}
                qa["checks"]["encoded_approved_erp_excerpt_preserves_source_clock"]=True
            write_json(folder/(lid+".qa.json"),qa)
            subprocess.run([sys.executable,str(root/"tools/asr.py"),"--out",str(folder),"--id",lid,"--model",str(asr_model)],cwd=root,check=True)
            asr=read_json(folder/(lid+".asr.json"));require(asr.get("id")==lid and asr.get("screening_only") is True and asr.get("human_listened") is False and len(asr.get("cues",[]))==qa["subtitles"]["cues"],lid+" incomplete independent ASR")
            dual=screen(timing,speech_value,asr);asr["dual_content_screen"]=dual
            write_json(folder/(lid+".asr.json"),asr)
            print(json.dumps({"id":lid,"dual_high_priority_flags":dual["high_priority_flags"],"other_review_flags":dual["other_review_flags"]},ensure_ascii=False),flush=True)
            require(dual["high_priority_flags"]==0,lid+" high-confidence dual-ASR candidate, retained for diagnosis; no automatic approval")
            for fname,qkey in [(lid+".mp4","video"),(lid+".srt","srt"),("timing.json","timing")]:
                require(digest(folder/fname)==qa["inputs"][qkey]["sha256"],lid+" changed after QA")
            destination=dist/lid;destination.mkdir()
            shutil.copyfile(folder/"timing.json",destination/(lid+".timing.json"))
            for name in public_names(lid):
                if name!=lid+".timing.json": shutil.copyfile(folder/name,destination/name)
            validate_speech(read_json(folder/(lid+".speech.json")),lid,read_json(folder/"timing.json"),guard_required=True)
            records.append({"id":lid,"source":source,"original_production_source":repair["original_source"] if repair else source,"measured_qa_passed":True,"duration_seconds":qa["media"]["durations_seconds"]["format"],
                            "files":{n:{"sha256":digest(destination/n),"bytes":(destination/n).stat().st_size} for n in public_names(lid)}})
            print(json.dumps({"id":lid,"phase":"verified","outputs":8}),flush=True)
        except Exception as e:
            problem={"id":lesson["id"],"error_type":type(e).__name__,"error":str(e)}
            failed.append(problem);print(json.dumps(problem,ensure_ascii=False),flush=True)
            # One failed paragraph does not consume the other lesson's opportunity to run.
            continue
    synth.close()
    if failed:
        write_json(work/"batch-failure.json",{"batch":batch,"failed":failed,"accepted_lessons":[r["id"] for r in records]})
        raise ValueError("scoped batch still has failed lesson(s): "+json.dumps(failed,ensure_ascii=False))
    require(len(records)==BATCH_SIZE,"scoped batch incomplete")
    write_json(dist/("batch-"+batch+".json"),{"schema":1,"batch":batch,"source":source,"ids":[x["id"] for x in selected],"voice_lock_sha256":locksha,"records":records})

def minutes(value):
    n=round(value);return f"{n//60}:{n%60:02}"
def source_link(value):
    if value.startswith("https://github.com/tempforAI/ProjectArchitectureTutorial/"):return value
    p=value.rstrip("/")
    require(p.startswith(("chapters/","videos/","code/")) and ".." not in p.split("/"),"invalid source path")
    kind="tree" if p.startswith("code/") else "blob"
    return f"https://github.com/tempforAI/ProjectArchitectureTutorial/{kind}/{SOURCE_COMMIT}/{p}"
def lesson_notes(lesson):
    lines=["# "+lesson["title"],"","## 先问这个问题","",lesson["question"],""]
    for scene in lesson["scenes"]:
        lines+=["## "+scene["title"],""]
        lines+=[" ".join(beat["say"] for beat in scene["beats"]),""] 
    lines+=["## 现在做一个选择","",lesson["exercise"]["prompt"],"","**参考判断：** "+lesson["exercise"]["answer"],"",
           "## 带走这条判断","",lesson["answer"],"","## 原版内容与代码",""]
    for k,v in lesson["sources"].items():lines.append(f"- [{k}]({source_link(v)})")
    lines+=["","覆盖核对：",*["- "+term for term in lesson["coverage"]],""]
    return "\n".join(lines)
def assemble(root,artifacts,bundle):
    source=source_identity();lessons,seconds=load_course(root);cfg,locksha=voice_lock(root)
    require(not bundle.exists(),"publication bundle must be fresh")
    require(artifacts.is_dir() and set(x.name for x in artifacts.iterdir())==set(IDS)|{f"batch-{i:02}.json" for i in range(N_BATCHES)},"need exactly 42 folders and 21 batch manifests")
    records={}
    for i in range(N_BATCHES):
        obj=read_json(artifacts/f"batch-{i:02}.json");group=IDS[i*BATCH_SIZE:(i+1)*BATCH_SIZE]
        require(obj.get("schema")==1 and obj.get("batch")==f"{i:02}" and obj.get("source")==source and obj.get("ids")==group and obj.get("voice_lock_sha256")==locksha,"batch identity mismatch")
        require([x.get("id") for x in obj.get("records",[])]==group,"batch record ids differ")
        for record in obj["records"]:
            require(record["id"] not in records and record.get("source")==source and record.get("measured_qa_passed") is True,"duplicate or invalid batch record")
            records[record["id"]]=record
    require(set(records)==set(IDS),"incomplete course")
    bundle.mkdir(parents=True);(bundle/"videos").mkdir();(bundle/"chapters").mkdir();index=[]
    for lesson in lessons:
        lid=lesson["id"];folder=artifacts/lid;rec=records[lid];names=public_names(lid)
        require(folder.is_dir() and not folder.is_symlink() and set(x.name for x in folder.iterdir())==set(names),lid+" missing or extra public outputs")
        require(set(rec["files"])==set(names),lid+" manifest file list differs")
        for name in names:
            p=folder/name;entry=rec["files"][name]
            require(p.is_file() and not p.is_symlink() and 0<p.stat().st_size<95000000 and p.stat().st_size==entry["bytes"] and digest(p)==entry["sha256"],lid+" file size/hash mismatch")
        qa=checked_qa(folder/(lid+".qa.json"),lid,seconds[lid])
        speech=validate_speech(read_json(folder/(lid+".speech.json")),lid,read_json(folder/(lid+".timing.json")),guard_required=True)
        require(qa.get("terminal_guard_check",{}).get("original_native_clock_covered") is True,lid+" incomplete actual AAC tail proof")
        require(rec["duration_seconds"]>=seconds[lid],lid+" shorter than original")
        for suffix,qkey in [(".mp4","video"),(".srt","srt"),(".timing.json","timing")]:
            require(rec["files"][lid+suffix]["sha256"]==qa["inputs"][qkey]["sha256"],lid+" checked input does not match delivered output")
        require(rec["files"][lid+".contact.png"]["sha256"]==qa["contact_sheet"]["sha256"],lid+" contact sheet differs")
        destination=bundle/"videos"/lid;destination.mkdir()
        for name in names:shutil.copyfile(folder/name,destination/name)
        (bundle/"chapters"/(lid+".md")).write_text(lesson_notes(lesson),encoding="utf-8")
        asr=read_json(folder/(lid+".asr.json"));require(asr.get("id")==lid and len(asr.get("cues",[]))==qa["subtitles"]["cues"] and asr.get("screening_only") is True and asr.get("dual_content_screen",{}).get("high_priority_flags")==0,lid+" invalid ASR or unresolved content review")
        index.append({"asr_review_count":asr["high_review_count"],"continuous_paragraphs":speech["continuous_paragraphs"],"cues":speech["all_cues"],"extreme_pace_review_groups":speech["extreme_pace_review_groups"],"id":lid,"title":lesson["title"],"question":lesson["question"],"seconds":rec["duration_seconds"],"original_seconds":seconds[lid],
                      "video":f"videos/{lid}/{lid}.mp4","subtitles":f"videos/{lid}/{lid}.srt","notes":f"chapters/{lid}.md","files":rec["files"]})
    total=sum(x["seconds"] for x in index);original=sum(seconds.values());require(total>=original,"course overall runtime overcompressed")
    overview={"schema":1,"duration_seconds_total":total,"original_seconds_total":original,"edition":"no-code-v3-natural-voice","lessons":42,"render_source":source,"original_repository":"tempforAI/ProjectArchitectureTutorial","original_commit":SOURCE_COMMIT,
              "all_measured_checks_passed":True,"human_listening_verified":False,
              "review_limits":["Automatic sample-clock, audio and frame checks are not human listening.","Pronunciation, naturalness, aesthetic and pedagogical quality need separate review.","This production pipeline synthesizes only speech and introduces no music."],
              "model":cfg["provider"],"voice_lock_sha256":locksha,"prior_release":BASELINE,"items":index}
    write_json(bundle/"videos/index.json",overview)
    lines=["# 一笔订单，学会做架构决定（第三版）","","给产品经理、数据分析师、初入门和用 AI 写应用的人：不用先学代码。",
           "四十二课保留原版知识量和前置背景，再加上可跟着走的业务故障、系统机制、选择代价与纸笔练习。","",f"实际成片总长 {round(total)//3600} 小时 {round(total)%3600//60} 分 {round(total)%60} 秒，原版 {round(original)//3600} 小时 {round(original)%3600//60} 分 {round(original)%60} 秒。","","## 从哪里开始","",
           "- 第一次看：按目录走；只想解决眼前的问题：直接点课名。",
           "- 视频不能在 GitHub 页面内播放时，点原文件或下载后播放。",
           "- 每课都有字幕、对应图文和实际解码检查记录。","- [先从一张订单开始：零代码学习方法与AI需求单](START-HERE.md)","","## 目录","",
           "| 课号 | 这一课问什么 | 成片 | 图文 / 字幕 |","| --- | --- | --- | --- |"]
    for item in index:
        p=item["id"].split("-",2);no=p[0][2:]+("."+p[1] if p[1].isdigit() else "")
        lines.append(f'| {no} | [{item["title"]}]({item["video"]}) | {minutes(item["seconds"])} | [图文]({item["notes"]}) / [字幕]({item["subtitles"]}) |')
    lines+=["","## 原课程和代码","",f"[原版图文与 Java / Python 例子](https://github.com/tempforAI/ProjectArchitectureTutorial/tree/{SOURCE_COMMIT})按固定版本保留；本仓库没有改动原仓。",
            "本版是零代码学习者的独立重构，不以压缩为目标。每课的来源及知识覆盖核对见图文结尾；课程的程序只是示范，不是生产架构保证。","","## 声音与检查","",
            "本轮针对原来的逐句机械停顿和韵律重置，改用连贯语义段合成，不再逐字幕裁剪或插固定空白；字幕及动画按实际音轨声学时间标记重新对齐。只在整集末尾加一次200毫秒编码保护，不在每句间插固定静音。旁白是合成语音，不是真人录音。制作中未加入音乐。",
            f"本次声音来源：{cfg['provider']['id']} / {cfg['provider']['speaker']}。公开模型来源、固定版本与摘要见 course/natural-voice-request.json。",
            "全部四十二集通过本次源版本的完整解码、音画时长、静音与削波、字幕时序和画面抽样检查。",
            "**这些自动检查不等于真人逐句试听，不保证多音字和自然度全对。** 每课 QA 文件保留实际测量和限制；contact 检查图从成片本身解码，ASR 逐条从最终音轨独立机器转写；另附真实语义段与声学时间对齐报告，未用字数猜字幕时刻。",
            "[完整成片清单和文件摘要](videos/index.json)可用于复核，不把未做的检查写成通过。","","## 复现","",
            "见 tools/natural_voice_batch.py --help 和 .github/workflows/render-natural-voice-v3.yml。源稿在 course/lessons.json，原片时长在 course/source-seconds.json。",
            f"本次实际渲染的源提交：{source}。声线与生产参数以实际[ERP连贯试音](https://github.com/tempforAI/ProjectArchitectureTutorial3/actions/runs/53203091941)为基准；实际[Redis专名短段测试](https://github.com/tempforAI/ProjectArchitectureTutorial3/actions/runs/53204353981)验证明确口播词名。它们不是整集真人试听证明。实际全部成片验收后才公开。",""]
    (bundle/"README.md").write_text("\n".join(lines),encoding="utf-8")
    print(json.dumps({"source":source,"lessons":42,"verified_files":336,"bundle":str(bundle),"human_listening_verified":False},separators=(",",":")))

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--root",type=Path,default=Path("."))
    sub=parser.add_subparsers(dest="action",required=True)
    p=sub.add_parser("plan");p.add_argument("--github-output",type=Path)
    p=sub.add_parser("model");p.add_argument("--destination",type=Path,required=True)
    p=sub.add_parser("render");p.add_argument("--batch",required=True);p.add_argument("--model",type=Path,required=True);p.add_argument("--asr-model",type=Path,required=True);p.add_argument("--work",type=Path,required=True);p.add_argument("--dist",type=Path,required=True);p.add_argument("--resume",type=Path);p.add_argument("--repair",type=Path);p.add_argument("--locked",type=Path);p.add_argument("--approved-dir",type=Path)
    p=sub.add_parser("assemble");p.add_argument("--artifacts",type=Path,required=True);p.add_argument("--bundle",type=Path,required=True)
    args=parser.parse_args();root=args.root.resolve(strict=True)
    if args.action=="plan":plan(root,args.github_output)
    elif args.action=="model":model(root,args.destination)
    elif args.action=="render":render_batch(root,args.batch,args.model,args.asr_model,args.work,args.dist,args.resume,args.repair,args.locked,args.approved_dir)
    else:assemble(root,args.artifacts,args.bundle)
if __name__=="__main__":main()
