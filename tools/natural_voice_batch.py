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

def validate_speech(value,lid,timing):
    require(value.get("schema")=="v3-continuous-narration-evidence/1" and value.get("id")==lid and timing.get("id")==lid
            and value.get("all_cues")==len(timing["lines"])
            and value.get("all_cues_aligned") is True and value.get("all_spoken_text_retained") is True
            and value.get("human_listened") is False and value.get("inserted_silence_samples")==0
            and value.get("per_cue_audio_trimming") is False
            and 0<value.get("continuous_paragraphs",0)==value.get("synthesis_calls")<value["all_cues"]
            and value.get("groups_with_multiple_cues",0)>0
            and value.get("alignment_basis")==timing.get("alignment_basis")
            and value.get("model")==timing.get("model") and value.get("speaker")==timing.get("speaker")
            and isinstance(value.get("groups"),list) and len(value["groups"])==value["continuous_paragraphs"],
            lid+" incomplete actual continuous speech and alignment evidence")
    return value

def plan(root,output):
    source=source_identity();lessons,_=load_course(root);cfg,locksha=voice_lock(root)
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
def render_batch(root,batch,model_dir,asr_model,work,dist):
    source=source_identity();lessons,seconds=load_course(root);cfg,locksha=voice_lock(root)
    require(re.fullmatch("[0-9]{2}",batch) and 0<=int(batch)<N_BATCHES,"batch must be 00 through 20")
    selected=lessons[int(batch)*BATCH_SIZE:(int(batch)+1)*BATCH_SIZE]
    require(len(selected)==BATCH_SIZE and not work.exists() and not dist.exists(),"render directories must be fresh")
    work.mkdir(parents=True);dist.mkdir(parents=True)
    sys.path.insert(0,str(root/"tools"))
    from continuous_voice import narrate,ParaformerAnchorAligner,raw_pairs
    from natural_voice_provider import create
    from draw import render,make_plate
    synth,model_info,speaker,aligner_dir,pair_fn=create(root,cfg,model_dir)
    aligner=ParaformerAnchorAligner(aligner_dir,threads=2);records=[]
    for lesson in selected:
        lid=lesson["id"];folder=work/lid
        print(json.dumps({"id":lid,"phase":"continuous-paragraph-synthesis","source":source}),flush=True)
        narrate(lesson,synth,aligner,folder,model=model_info,speaker=speaker,pair_fn=pair_fn)
        timing=read_json(folder/"timing.json")
        validate_speech(read_json(folder/(lid+".speech.json")),lid,timing)
        for line in timing["lines"]:make_plate(lesson,line["scene"],line["beat"],line["caption"])
        print(json.dumps({"id":lid,"phase":"render"}),flush=True)
        render(lesson,folder,24,poster=False);render(lesson,folder,24,poster=True)
        subprocess.run([sys.executable,str(root/"tools/check_render_natural.py"),"--out",str(folder),"--id",lid,"--source-seconds",str(seconds[lid])],cwd=root,check=True)
        qa=checked_qa(folder/(lid+".qa.json"),lid,seconds[lid])
        subprocess.run([sys.executable,str(root/"tools/asr.py"),"--out",str(folder),"--id",lid,"--model",str(asr_model)],cwd=root,check=True)
        asr=read_json(folder/(lid+".asr.json"));require(asr.get("id")==lid and asr.get("screening_only") is True and asr.get("human_listened") is False and len(asr.get("cues",[]))==qa["subtitles"]["cues"],lid+" incomplete independent ASR")
        for fname,qkey in [(lid+".mp4","video"),(lid+".srt","srt"),("timing.json","timing")]:
            require(digest(folder/fname)==qa["inputs"][qkey]["sha256"],lid+" changed after QA")
        destination=dist/lid;destination.mkdir()
        shutil.copyfile(folder/"timing.json",destination/(lid+".timing.json"))
        for name in public_names(lid):
            if name!=lid+".timing.json": shutil.copyfile(folder/name,destination/name)
        validate_speech(read_json(folder/(lid+".speech.json")),lid,read_json(folder/"timing.json"))
        records.append({"id":lid,"source":source,"measured_qa_passed":True,"duration_seconds":qa["media"]["durations_seconds"]["format"],
                        "files":{n:{"sha256":digest(destination/n),"bytes":(destination/n).stat().st_size} for n in public_names(lid)}})
        print(json.dumps({"id":lid,"phase":"verified","outputs":8}),flush=True)
    synth.close()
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
        speech=validate_speech(read_json(folder/(lid+".speech.json")),lid,read_json(folder/(lid+".timing.json")))
        require(rec["duration_seconds"]>=seconds[lid],lid+" shorter than original")
        for suffix,qkey in [(".mp4","video"),(".srt","srt"),(".timing.json","timing")]:
            require(rec["files"][lid+suffix]["sha256"]==qa["inputs"][qkey]["sha256"],lid+" checked input does not match delivered output")
        require(rec["files"][lid+".contact.png"]["sha256"]==qa["contact_sheet"]["sha256"],lid+" contact sheet differs")
        destination=bundle/"videos"/lid;destination.mkdir()
        for name in names:shutil.copyfile(folder/name,destination/name)
        (bundle/"chapters"/(lid+".md")).write_text(lesson_notes(lesson),encoding="utf-8")
        asr=read_json(folder/(lid+".asr.json"));require(asr.get("id")==lid and len(asr.get("cues",[]))==qa["subtitles"]["cues"] and asr.get("screening_only") is True,lid+" invalid ASR report")
        index.append({"asr_review_count":asr["high_review_count"],"continuous_paragraphs":speech["continuous_paragraphs"],"cues":speech["all_cues"],"id":lid,"title":lesson["title"],"question":lesson["question"],"seconds":rec["duration_seconds"],"original_seconds":seconds[lid],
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
            "本轮针对原来的逐句机械停顿和韵律重置，改用连贯语义段合成，不再逐字幕裁剪或插固定空白；字幕及动画按实际音轨声学时间标记重新对齐。旁白是合成语音，不是真人录音。制作中未加入音乐。",
            f"本次声音来源：{cfg['provider']['id']} / {cfg['provider']['speaker']}。公开模型来源、固定版本与摘要见 course/natural-voice-request.json。",
            "全部四十二集通过本次源版本的完整解码、音画时长、静音与削波、字幕时序和画面抽样检查。",
            "**这些自动检查不等于真人逐句试听，不保证多音字和自然度全对。** 每课 QA 文件保留实际测量和限制；contact 检查图从成片本身解码，ASR 逐条从最终音轨独立机器转写；另附真实语义段与声学时间对齐报告，未用字数猜字幕时刻。",
            "[完整成片清单和文件摘要](videos/index.json)可用于复核，不把未做的检查写成通过。","","## 复现","",
            "见 tools/natural_voice_batch.py --help 和 .github/workflows/render-natural-voice-v3.yml。源稿在 course/lessons.json，原片时长在 course/source-seconds.json。",
            f"本次实际渲染的源提交：{source}。实际全部成片验收后才公开。",""]
    (bundle/"README.md").write_text("\n".join(lines),encoding="utf-8")
    print(json.dumps({"source":source,"lessons":42,"verified_files":336,"bundle":str(bundle),"human_listening_verified":False},separators=(",",":")))

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--root",type=Path,default=Path("."))
    sub=parser.add_subparsers(dest="action",required=True)
    p=sub.add_parser("plan");p.add_argument("--github-output",type=Path)
    p=sub.add_parser("model");p.add_argument("--destination",type=Path,required=True)
    p=sub.add_parser("render");p.add_argument("--batch",required=True);p.add_argument("--model",type=Path,required=True);p.add_argument("--asr-model",type=Path,required=True);p.add_argument("--work",type=Path,required=True);p.add_argument("--dist",type=Path,required=True)
    p=sub.add_parser("assemble");p.add_argument("--artifacts",type=Path,required=True);p.add_argument("--bundle",type=Path,required=True)
    args=parser.parse_args();root=args.root.resolve(strict=True)
    if args.action=="plan":plan(root,args.github_output)
    elif args.action=="model":model(root,args.destination)
    elif args.action=="render":render_batch(root,args.batch,args.model,args.asr_model,args.work,args.dist)
    else:assemble(root,args.artifacts,args.bundle)
if __name__=="__main__":main()
