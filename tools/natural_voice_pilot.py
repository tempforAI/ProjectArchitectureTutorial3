#!/usr/bin/env python3
"""Generate three real, uncompressed comparison passages with the same words and actual alignment.
No publication refs. A failed passage is retained as evidence, never accepted as a video.
"""
from __future__ import annotations
import argparse,copy,hashlib,json,subprocess,sys,wave
from pathlib import Path
import numpy as np
from natural_voice_batch import voice_lock,load_course,validate_speech,require,read_json,write_json,digest
from continuous_voice import cue_rows,narrate,ParaformerAnchorAligner,raw_pairs
from natural_voice_provider import create,reduce_excess_quiet,ASR_NAME
from draw import render
from dual_speech_screen import screen

CASES=(("redis-lei",13,16,"雷迪斯"),("redis-letters",13,16,"R E D I S"),("redis-tail",17,20,"Redis"))
def spoken_pairs(beat,alias):
    # Keep original caption and meaning. Spell SOAP for Mandarin learners and
    # use the conventional Chinese rendering of Redis only in spoken delivery.
    # Actual cross-family recognition confirmed 不必 is correct; do not change it.
    import re
    def normalize(s):
        s=s.translate(str.maketrans("", "", "“”‘’「」『』"))
        s=re.sub(r"(?<![A-Za-z])SOAP(?![A-Za-z])","S O A P",s)
        return re.sub(r"(?<![A-Za-z])Redis(?![A-Za-z])",alias,s)
    return [(caption,normalize(speech)) for caption,speech in raw_pairs(beat)]

def wav(path,x,rate):
    p=np.rint(np.clip(x,-1,32767/32768)*32768).astype("<i2")
    with wave.open(str(path),"wb") as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(rate);f.writeframes(p.tobytes())
def sample(root,destination,model_dir):
    cfg,_=voice_lock(root);lessons,_=load_course(root);ls={x["id"]:x for x in lessons}
    require(not destination.exists(),"fresh pilot output path");destination.mkdir(parents=True)
    synth,model,speaker,align_dir,pair_fn=create(root,cfg,model_dir)
    aligner=ParaformerAnchorAligner(align_dir,threads=2);results=[];failed=[]
    try:
        for case,start,end,alias in CASES:
            lid="ch04-01-redis";pair_fn=lambda beat:spoken_pairs(beat,alias)
            p=destination/case;p.mkdir();item=ls[lid];old=root/"videos"/lid
            old_timing=read_json(old/(lid+".timing.json"));rows=cue_rows(item,pair_fn)
            r=rows[start-1:end]; prior=old_timing["lines"][start-1:end]
            require([x["caption"] for x in r]==[x["caption"] for x in prior],"published sample cues changed")
            scene=r[0]["scene"];require(all(x["scene"]==scene for x in r),"passage crosses a scene")
            demo=copy.deepcopy(item);sc=copy.deepcopy(item["scenes"][scene]);sc["beats"]=sc["beats"][r[0]["beat"]:r[-1]["beat"]+1];demo["scenes"]=[sc]
            now=cue_rows(demo,pair_fn);require([x["caption"] for x in now]==[x["caption"] for x in r],"sample omitted a partial beat")
            seconds0=prior[0]["start_sample"]/old_timing["sample_rate"];seconds1=prior[-1]["end_sample"]/old_timing["sample_rate"]
            old_wav=p/"old.wav"
            subprocess.run(["ffmpeg","-v","error","-nostdin","-ss",str(seconds0),"-i",str(old/(lid+".mp4")),"-t",str(seconds1-seconds0),"-vn","-ac","1","-ar","24000","-c:a","pcm_s16le",str(old_wav)],check=True)
            _meta=[];raw_parts=[];edited_parts=[]
            def sample_synth(text,ctx):
                context={**ctx,"seed":20270102};audio,rate=synth(text,context);require(rate==24000,"wrong rate")
                final,report=reduce_excess_quiet(audio,rate)
                raw_parts.append(audio);edited_parts.append(final)
                wav(p/("raw-group-"+str(ctx["group"])+".wav"),audio,rate)
                wav(p/("edited-group-"+str(ctx["group"])+".wav"),final,rate)
                _meta.append({"input_text":text,"cue_context":context,"pause_reduction":report})
                return final,rate
            try:
                evidence=narrate(demo,sample_synth,aligner,p,model=model,speaker=speaker,pair_fn=pair_fn,target=95,cap=152,max_cues=7)
                timing=read_json(p/"timing.json");validate_speech(evidence,lid,timing)
                require(evidence["continuous_paragraphs"]==1 and evidence["all_cues"]==4 and evidence["groups_with_multiple_cues"]==1,"not one full four-cue semantic paragraph")
                full_text="".join(m["input_text"] for m in _meta);(p/"input.txt").write_text(full_text,encoding="utf8")
                wav(p/"new-raw.wav",np.concatenate(raw_parts),24000);wav(p/"new-edited.wav",np.concatenate(edited_parts),24000)
                write_json(p/"provider.json",{"input_text":full_text,"provider":cfg["provider"],"groups":_meta,"synthesis_calls":len(_meta),"human_listened":False})
                render(demo,p,24,poster=False)
                subprocess.run(["ffmpeg","-v","error","-nostdin","-xerror","-i",str(p/(lid+".mp4")),"-map","0:v:0","-map","0:a:0","-f","null","-"],check=True)
                subprocess.run([sys.executable,str(root/"tools/asr.py"),"--out",str(p),"--id",lid,"--model",str(model_dir/ASR_NAME)],check=True)
                asr=read_json(p/(lid+".asr.json"));dual=screen(timing,evidence,asr);write_json(p/"dual-content-screen.json",dual)
                alignment=[{"cue":i,"caption":c["caption"],"start":c["start_sample"]/24000,"end":c["end_sample"]/24000} for i,c in enumerate(timing["lines"],1)]
                write_json(p/"cue-times.json",{"cues":alignment,"method":evidence["alignment_basis"],"provenance":evidence["aligner_hashes"]});write_json(p/"source-cues.json",[{"cue":i,"caption":x["caption"]} for i,x in enumerate(r,1)])
                for name in ("new-raw","new-edited"):
                    cmd=[sys.executable,str(root/"tools/prosody_compare.py"),"--old",str(old_wav),"--new",str(p/(name+".wav")),"--text",str(p/"input.txt"),"--out",str(p/(name+"-prosody.json")),"--source-sha",cfg["baseline"],"--id",lid,"--receipt",str(p/"provider.json")]
                    if name=="new-edited":cmd+=["--alignment",str(p/"cue-times.json"),"--expected-cues",str(p/"source-cues.json")]
                    subprocess.run(cmd,check=True)
                results.append({"id":lid,"case":case,"spoken_alias":alias,"seed":20270102,"old_seconds":seconds1-seconds0,"cues":len(timing["lines"]),"duration_seconds":timing["total_samples"]/24000,"continuous_paragraphs":len(_meta),"raw_pause_reduction":[m["pause_reduction"] for m in _meta],"dual_high_priority":dual["high_priority_flags"],"dual_other":dual["other_review_flags"],"complete_av_decode":True,"asr_screening":read_json(p/(lid+".asr.json"))["high_review_count"],"human_listened":False})
            except Exception as e:
                failed.append({"id":lid,"case":case,"error":type(e).__name__,"message":str(e)})
                write_json(p/"failure.json",failed[-1])
                print(json.dumps(failed[-1],ensure_ascii=False),flush=True)
    finally:
        try:synth.close()
        except Exception as e:failed.append({"id":"worker","error":type(e).__name__,"message":str(e)})
    write_json(destination/"pilot-summary.json",{"source":cfg["baseline"],"passages":results,"failures":failed,"human_listened":False})
    print(json.dumps({"passages":results,"failures":failed},ensure_ascii=False),flush=True)
    require(len(results)==3 and not failed,"targeted technical-name and cadence pilot did not pass all actual passages")
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--out",type=Path,required=True);ap.add_argument("--model",type=Path,required=True);a=ap.parse_args()
    sample(Path.cwd().resolve(),a.out,a.model)
