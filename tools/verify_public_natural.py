"""Verify an explicitly identified public release at immutable URLs.
Only reads the public tutorial repository. Writes into a new audit directory.
Usage: python verify_public.py RELEASE_COMMIT RENDER_SOURCE NEW_DIR SOURCE_IDS_JSON
Needs only the Python standard library, ffprobe and ffmpeg.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
from urllib import request
import hashlib,json,math,os,re,subprocess,sys,tempfile,time
REPO="tempforAI/ProjectArchitectureTutorial3"

def check(v,why):
    if not v: raise ValueError(why)
def get(url,cap,output):
    for attempt in range(3):
        try:
            h=hashlib.sha256();count=0
            with request.urlopen(request.Request(url,headers={"User-Agent":"architecture-tutorial-public-acceptance/3"}),timeout=75) as r, output.open("wb") as f:
                check(r.status==200,"not a public 200")
                check(r.geturl().split("/")[:3] in (["https:","","raw.githubusercontent.com"],["https:","","media.githubusercontent.com"]),"unexpected publication CDN")
                while buf:=r.read(524288):
                    count+=len(buf);check(count<=cap,"public file exceeds declared budget");h.update(buf);f.write(buf)
            return count,h.hexdigest()
        except Exception:
            if attempt==2: raise
            time.sleep(2**attempt)
def main():
    sha,SOURCE,folder,ids_path=sys.argv[1:]
    check(re.fullmatch('[a-f0-9]{40}',SOURCE),'require exact render source')
    check(re.fullmatch("[a-f0-9]{40}",sha),"require immutable release SHA")
    root=Path(folder);root.mkdir(mode=0o700,parents=False,exist_ok=False)
    ids0=json.loads(Path(ids_path).read_text());ids=[x["id"] if isinstance(x,dict) else x for x in ids0]
    check(len(ids)==len(set(ids))==42 and all(re.fullmatch(r"ch[0-9]{2}(?:-[a-z0-9]+)+",i) for i in ids),"not 42 reviewed safe ids")
    base=f"https://raw.githubusercontent.com/{REPO}/{sha}/"
    ib,ih=get(base+"videos/index.json",2000000,root/"index.json");idx=json.loads((root/"index.json").read_text());items=idx["items"]
    check(idx["edition"]=="no-code-v3-natural-voice" and idx["render_source"]==SOURCE and idx["original_commit"]=="1f9e492ddf603499b701d7b5c8834b1b366a485a" and idx["all_measured_checks_passed"] is True and idx["human_listening_verified"] is False,"wrong source or unsupported acceptance claim")
    check(idx["lessons"]==42 and ids==[r["id"] for r in items],"release identities differ")
    def one(r):
        i=r["id"];path=root/i;path.mkdir();suffixes=(".mp4",".srt",".timing.json",".qa.json",".contact.png","-poster.png",".asr.json",".speech.json")
        names={i+s for s in suffixes};check(set(r["files"])==names,i+" file set")
        check(r["video"]=="videos/"+i+"/"+i+".mp4" and r["subtitles"]=="videos/"+i+"/"+i+".srt",i+" routes")
        total=0
        for name in sorted(names):
            expected=r["files"][name];size=expected["bytes"];sh=expected["sha256"]
            check(type(size)==int and 0<size<95000000 and re.fullmatch("[a-f0-9]{64}",sh),i+" incorrect declared size/hash")
            n,h=get(base+"videos/"+i+"/"+name,size,path/name);check((n,h)==(size,sh),i+"/"+name+" content mismatch");total+=n
        meta=json.loads((path/(i+".qa.json")).read_text());tm=json.loads((path/(i+".timing.json")).read_text());srt=(path/(i+".srt")).read_text()
        check(meta["id"]==tm["id"]==i and meta["passed"] and len(meta["checks"])>=36 and all(x is True for x in meta["checks"].values()),i+" failed objective checks")
        check(meta["inputs"]["video"]["sha256"]==r["files"][i+".mp4"]["sha256"] and meta["inputs"]["srt"]["sha256"]==r["files"][i+".srt"]["sha256"],i+" inconsistent checked media")
        asr=json.loads((path/(i+".asr.json")).read_text());check(asr["id"]==i and asr["screening_only"] is True and asr["human_listened"] is False and len(asr["cues"])==len(tm["lines"]) and asr["dual_content_screen"]["high_priority_flags"]==0,i+" independent ASR missing")
        speech=json.loads((path/(i+".speech.json")).read_text());check(speech["id"]==i and speech["all_cues_aligned"] is True and speech["all_spoken_text_retained"] is True and speech["human_listened"] is False and speech["all_cues"]==len(tm["lines"]) and speech["schema"]=="v3-continuous-narration-evidence/1" and speech["inserted_silence_samples"]==4800 and speech["between_cue_inserted_silence_samples"]==0 and speech["terminal_guard"]==tm["terminal_guard"] and speech["terminal_guard"]["application_count"]==1 and speech["terminal_guard"]["native_generated_samples"]+4800==tm["total_samples"] and speech["per_cue_audio_trimming"] is False and 0<speech["continuous_paragraphs"]==speech["synthesis_calls"]<speech["all_cues"] and speech["groups_with_multiple_cues"]>0 and len(speech["pause_processing"])==speech["continuous_paragraphs"] and len(speech["cadence_selection"])==speech["continuous_paragraphs"] and speech["extreme_pace_review_groups"]==[] and tm["alignment_basis"]==speech["alignment_basis"],i+" actual continuous speech alignment proof missing")
        cues=len(tm["lines"]);check(cues==len(srt.strip().split("\n\n")),i+" public caption count")
        vv=str(path/(i+".mp4"));probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate","-of","json",vv]))
        v=[s for s in probe["streams"] if s["codec_type"]=="video"];a=[s for s in probe["streams"] if s["codec_type"]=="audio"]
        check(len(v)==len(a)==1 and (v[0]["width"],v[0]["height"],v[0]["r_frame_rate"],v[0]["codec_name"],a[0]["codec_name"])==(1280,720,"24/1","h264","aac"),i+" codec")
        duration=float(probe["format"]["duration"]);check(abs(duration-r["seconds"])<.02 and duration>=r["original_seconds"],i+" duration or compression")
        subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-threads","1","-i",vv,"-map","0:v:0","-map","0:a:0","-f","null","-"],stdin=subprocess.DEVNULL,check=True)
        decoded=subprocess.check_output(["ffmpeg","-v","error","-nostdin","-xerror","-i",vv,"-map","0:a:0","-ac","1","-ar","24000","-f","s16le","-"])
        check(len(decoded)%2==0 and len(decoded)//2>=speech["terminal_guard"]["native_generated_samples"] and meta["terminal_guard_check"]["original_native_clock_covered"] is True and meta["terminal_guard_check"]["active_tail_pcm_aac_correlation"]>=.95,i+" actual encoded speech tail clipped")
        check(r.get("same_exact_adjacent_repetitions")==0,i+" independent exact adjacent repetition screen missing")
        if i=="ch02-01-monolith":
            sp=speech.get("scoped_semantic_split",[])
            check(len(sp)==1 and sp[0].get("original_cues")==[8,9,10] and sp[0].get("combined_source_units")==71 and sp[0].get("no_source_word_or_caption_changed") is True and sp[0].get("unchanged_original_bounds")==[2.65,6.5] and 2.65<=sp[0].get("combined_units_per_second",0)<=6.5 and [q.get("cues") for q in sp[0].get("actual_parts",[])]==[[8],[9,10]] and all(2.65<=q.get("units_per_second",0)<=6.5 for q in sp[0]["actual_parts"]),i+" scoped original words and pace proof missing")
        if i=="ch02-05-soa-esb":
            pr=speech.get("approved_erp_excerpt",{});qr=meta.get("approved_erp_excerpt_aac",{})
            check(pr.get("approved_excerpt_wav_sha256")=="4adb084d02f0e317984048ad7620104fb215ae3bf91323a32de8f732e39530da" and pr.get("approved_excerpt_pcm16_sha256")=="afaa93bab01a50b31c37da710b975f0b6fc1f35e487667ba2ea97285ad522aba" and pr.get("native_samples_bit_identical")==1082664 and pr.get("remapped_subtitle_times_identical") is True and qr.get("actual_source_clock_covered") is True and qr.get("decoded_correlation",0)>=.95 and len(decoded)//2>=pr["end_sample_in_course"],i+" user-approved sample exact native clock and decoded coverage proof missing")
        rec={"id":i,"title":r["title"],"files_downloaded_and_sha256_verified":len(names),"downloaded_bytes":total,"seconds":duration,"original_seconds":r["original_seconds"],"subtitle_cues":cues,"measured_checks_passed":len(meta["checks"]),"full_av_decode":True,"sha256":r["files"][i+".mp4"]["sha256"]}
        print(i,duration,cues,flush=True);return rec
    with ThreadPoolExecutor(max_workers=4) as ex: rows=list(ex.map(one,items))
    check(len({r["sha256"] for r in rows})==42,"release repeats an encoded file")
    check(sum(x["seconds"] for x in rows)>=sum(x["original_seconds"] for x in rows),"overall duration overcompressed")
    rep={"verified_utc":datetime.now(timezone.utc).isoformat(),"repository":REPO,"release_commit":sha,"render_source":SOURCE,"index_sha256":ih,"downloaded_media_files":sum(x["files_downloaded_and_sha256_verified"] for x in rows),"downloaded_media_bytes":sum(x["downloaded_bytes"] for x in rows),"full_av_decodes":len(rows),"subtitle_cues":sum(x["subtitle_cues"] for x in rows),"duration_seconds":round(sum(x["seconds"] for x in rows),3),"original_duration_seconds":round(sum(x["original_seconds"] for x in rows),3),"human_listening_verified":False,"limitations":["Decoded footage, aligned subtitle timings and SHA-256 are tested. Continuous synthesis and actual acoustic alignment are separately evidenced. These measurements do not prove human naturalness or perfect word pronunciation."],"items":rows}
    (root/"public-acceptance.json").write_text(json.dumps(rep,ensure_ascii=False,indent=2)+"\n");print(json.dumps({k:v for k,v in rep.items() if k not in ("items","limitations")},ensure_ascii=False),flush=True)
if __name__=="__main__":main()
