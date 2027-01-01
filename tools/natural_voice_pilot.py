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

CASES=(("ch01-methodology",1,8),("ch04-01-redis",13,20),("ch02-05-soa-esb",2,9))
def wav(path,x,rate):
    p=np.rint(np.clip(x,-1,32767/32768)*32768).astype("<i2")
    with wave.open(str(path),"wb") as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(rate);f.writeframes(p.tobytes())
def sample(root,destination,model_dir):
    cfg,_=voice_lock(root);lessons,_=load_course(root);ls={x["id"]:x for x in lessons}
    require(not destination.exists(),"fresh pilot output path");destination.mkdir(parents=True)
    synth,model,speaker,align_dir,pair_fn=create(root,cfg,model_dir)
    aligner=ParaformerAnchorAligner(align_dir,threads=2);results=[];failed=[]
    try:
        for lid,start,end in CASES:
            p=destination/lid;p.mkdir();item=ls[lid];old=root/"videos"/lid
            old_timing=read_json(old/(lid+".timing.json"));rows=cue_rows(item,pair_fn)
            r=rows[start-1:end]; prior=old_timing["lines"][start-1:end]
            require([x["caption"] for x in r]==[x["caption"] for x in prior],"published sample cues changed")
            scene=r[0]["scene"];require(all(x["scene"]==scene for x in r),"passage crosses a scene")
            demo=copy.deepcopy(item);sc=copy.deepcopy(item["scenes"][scene]);sc["beats"]=sc["beats"][r[0]["beat"]:r[-1]["beat"]+1];demo["scenes"]=[sc]
            now=cue_rows(demo,pair_fn);require([x["caption"] for x in now]==[x["caption"] for x in r],"sample omitted a partial beat")
            seconds0=prior[0]["start_sample"]/old_timing["sample_rate"];seconds1=prior[-1]["end_sample"]/old_timing["sample_rate"]
            old_wav=p/"old.wav"
            subprocess.run(["ffmpeg","-v","error","-nostdin","-ss",str(seconds0),"-i",str(old/(lid+".mp4")),"-t",str(seconds1-seconds0),"-vn","-ac","1","-ar","24000","-c:a","pcm_s16le",str(old_wav)],check=True)
            _meta=[]
            def sample_synth(text,ctx):
                require(not _meta,"pilot passage must be generated in one contextual call")
                audio,rate=synth(text,ctx)
                (p/"input.txt").write_text(text,encoding="utf8");wav(p/"new-raw.wav",audio,rate)
                final,report=reduce_excess_quiet(audio,rate)
                wav(p/"new-edited.wav",final,rate)
                _meta.append({"input_text":text,"provider":cfg["provider"],"cue_context":ctx,"pause_reduction":report,"raw_wav_sha256":digest(p/"new-raw.wav"),"candidate_wav_sha256":digest(p/"new-edited.wav"),"synthesis_calls":1,"human_listened":False})
                write_json(p/"provider.json",_meta[0]);return final,rate
            try:
                evidence=narrate(demo,sample_synth,aligner,p,model=model,speaker=speaker,pair_fn=pair_fn,target=250,cap=300,max_cues=8)
                timing=read_json(p/"timing.json");validate_speech(evidence,lid,timing)
                require(evidence["continuous_paragraphs"]==1 and evidence["all_cues"]==8,"not one complete long context")
                render(demo,p,24,poster=False)
                subprocess.run(["ffmpeg","-v","error","-nostdin","-xerror","-i",str(p/(lid+".mp4")),"-map","0:v:0","-map","0:a:0","-f","null","-"],check=True)
                subprocess.run([sys.executable,str(root/"tools/asr.py"),"--out",str(p),"--id",lid,"--model",str(model_dir/ASR_NAME)],check=True)
                alignment=[{"cue":i,"caption":c["caption"],"start":c["start_sample"]/24000,"end":c["end_sample"]/24000} for i,c in enumerate(timing["lines"],1)]
                write_json(p/"cue-times.json",{"cues":alignment,"method":evidence["alignment_basis"],"provenance":evidence["aligner_hashes"]});write_json(p/"source-cues.json",[{"cue":i,"caption":x["caption"]} for i,x in enumerate(r,1)])
                for name in ("new-raw","new-edited"):
                    cmd=[sys.executable,str(root/"tools/prosody_compare.py"),"--old",str(old_wav),"--new",str(p/(name+".wav")),"--text",str(p/"input.txt"),"--out",str(p/(name+"-prosody.json")),"--source-sha",cfg["baseline"],"--id",lid,"--receipt",str(p/"provider.json")]
                    if name=="new-edited":cmd+=["--alignment",str(p/"cue-times.json"),"--expected-cues",str(p/"source-cues.json")]
                    subprocess.run(cmd,check=True)
                results.append({"id":lid,"old_seconds":seconds1-seconds0,"cues":len(timing["lines"]),"duration_seconds":timing["total_samples"]/24000,"raw_pause_reduction":_meta[0]["pause_reduction"],"complete_av_decode":True,"asr_screening":read_json(p/(lid+".asr.json"))["high_review_count"],"human_listened":False})
            except Exception as e:
                failed.append({"id":lid,"error":type(e).__name__,"message":str(e)})
                write_json(p/"failure.json",failed[-1])
                print(json.dumps(failed[-1],ensure_ascii=False),flush=True)
    finally:
        try:synth.close()
        except Exception as e:failed.append({"id":"worker","error":type(e).__name__,"message":str(e)})
    write_json(destination/"pilot-summary.json",{"source":cfg["baseline"],"three_passages":results,"failures":failed,"human_listened":False})
    print(json.dumps({"three_passages":results,"failures":failed},ensure_ascii=False),flush=True)
    require(len(results)==3 and not failed,"pilot did not pass all three real passages")
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--out",type=Path,required=True);ap.add_argument("--model",type=Path,required=True);a=ap.parse_args()
    sample(Path.cwd().resolve(),a.out,a.model)
