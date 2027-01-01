"""Recover only already fully accepted per-lesson media from a verified debug artifact.
Never promote incomplete or unchecked output into the new batch.
"""
from pathlib import Path,PurePosixPath
import argparse,json,zipfile,stat,re
from restore_production_cache import arcinfo
from natural_voice_batch import IDS,public_names,load_course,checked_qa,validate_speech,digest,read_json,require
def restore(root,debug,metadata,batch,restored):
    meta=arcinfo(debug,metadata,"natural-voice-v3-debug-"+batch)
    lids=IDS[2*int(batch):2*int(batch)+2];_,seconds=load_course(root)
    target=restored/"prior-dist";target.mkdir(exist_ok=False)
    with zipfile.ZipFile(debug) as z:
        found={lid:{} for lid in lids}
        for info in z.infolist():
            path=PurePosixPath(info.filename);parts=path.parts
            require(not path.is_absolute() and ".." not in parts and "\\" not in info.filename,"unsafe debug archive")
            if info.is_dir() or len(parts)<3 or parts[-3]!="dist" or parts[-2] not in lids:continue
            lid=parts[-2];name=parts[-1]
            require(stat.S_IFMT(info.external_attr>>16) in (0,stat.S_IFREG) and 0<info.file_size<95_000_000 and name in public_names(lid) and name not in found[lid],"unexpected previous media")
            found[lid][name]=info
        kept=[]
        for lid,files in found.items():
            if not files or set(files)!=set(public_names(lid)):continue
            out=target/lid;out.mkdir()
            for name,i in files.items():(out/name).write_bytes(z.read(i))
            q=checked_qa(out/(lid+".qa.json"),lid,seconds[lid])
            tm=read_json(out/(lid+".timing.json"));sp=validate_speech(read_json(out/(lid+".speech.json")),lid,tm,guard_required=True)
            a=read_json(out/(lid+".asr.json"))
            require(a["id"]==lid and a["screening_only"] is True and a["dual_content_screen"]["high_priority_flags"]==0 and not sp["extreme_pace_review_groups"]
                    and q["terminal_guard_check"]["original_native_clock_covered"] is True,"previous media not independently accepted")
            for name,k in [(lid+".mp4","video"),(lid+".srt","srt"),(lid+".timing.json","timing")]:
                require(digest(out/name)==q["inputs"][k]["sha256"],"previous accepted media hash mismatch")
            require(digest(out/(lid+".contact.png"))==q["contact_sheet"]["sha256"],"previous contact hash")
            kept.append(lid)
    print(json.dumps({"batch":batch,"original_debug_artifact":meta["id"],"accepted_prior_lessons":kept,"not_rendered_again":True}))
def main():
    p=argparse.ArgumentParser();p.add_argument("--debug",type=Path,required=True);p.add_argument("--metadata",type=Path,required=True);p.add_argument("--batch",required=True);p.add_argument("--restored",type=Path,required=True);a=p.parse_args()
    restore(Path.cwd(),a.debug,json.loads(a.metadata.read_text())["artifacts"],a.batch,a.restored)
if __name__=="__main__":main()
