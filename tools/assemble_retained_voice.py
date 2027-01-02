"""Assemble exact checked media from accepted original and scoped recovery runs."""
from pathlib import Path
import argparse,json,shutil
from natural_voice_batch import (IDS,BASELINE,SOURCE_COMMIT,N_BATCHES,BATCH_SIZE,source_identity,load_course,voice_lock,require,read_json,write_json,checked_qa,validate_speech,public_names,digest,lesson_notes,minutes)

def assemble(root,artifacts,bundle,request):
    source=source_identity();lessons,seconds=load_course(root);cfg,locksha=voice_lock(root)
    review=read_json(request);require(review["schema"]==1 and review["voice_lock_sha256"]==locksha and [r["batch"] for r in review["batches"]]==[f"{i:02}" for i in range(N_BATCHES)],"reviewed assembly lock differs")
    require(not bundle.exists(),"publication bundle must be fresh")
    require(artifacts.is_dir() and set(x.name for x in artifacts.iterdir())==set(IDS)|{f"batch-{i:02}.json" for i in range(N_BATCHES)},"need exactly 42 folders and 21 batch manifests")
    from direct_adjacent_repeat import anchored_repeat
    records={}
    for i in range(N_BATCHES):
        proof=review["batches"][i];expected_source=proof["source"]
        obj=read_json(artifacts/f"batch-{i:02}.json");group=IDS[i*BATCH_SIZE:(i+1)*BATCH_SIZE]
        require(obj.get("schema")==1 and obj.get("batch")==f"{i:02}" and obj.get("source")==expected_source and obj.get("ids")==group and obj.get("voice_lock_sha256")==locksha,"batch identity mismatch")
        require([x.get("id") for x in obj.get("records",[])]==group,"batch record ids differ")
        for record in obj["records"]:
            require(record["id"] not in records and record.get("source")==expected_source and record.get("measured_qa_passed") is True,"duplicate or invalid batch record")
            actual_media_source=record.get("media_source",expected_source)
            prior=record.get("previous_media_provenance")
            if actual_media_source!=expected_source:
                if record.get("reused_exact_original_course") is True and actual_media_source==review["original_production_source"]:
                    if prior:require(prior.get("source_of_accepted_artifact")==actual_media_source,"original media proof source mismatch")
                else:
                    expected=proof.get("prior_media",{}).get(record["id"])
                    require(record.get("reused_exact_verified_media") is True and isinstance(prior,dict) and isinstance(expected,dict),"unreviewed prior accepted media source")
                    require(prior.get("source_of_accepted_artifact")==actual_media_source==expected["source"] and prior.get("from_run")==expected["run"] and prior.get("from_artifact")==expected["artifact_id"] and prior.get("original_or_repair")=="previous-scoped-repair" and prior.get("fresh_render") is False,"prior verified media lineage differs")
                    require(record["files"]==expected["files"],"previously verified individual lesson bytes changed")
            records[record["id"]]={**record,"provenance":{"media_source":actual_media_source,"artifact_production_source":expected_source,"run":proof["run"],"artifact_id":proof["artifact_id"],"artifact_digest":proof["artifact_digest"],"exact_prior_complete_course_reused":actual_media_source!=expected_source,"previous_accepted_media":prior}}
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
        if lid=="ch02-01-monolith":
            sp=speech.get("scoped_semantic_split",[])
            require(len(sp)==1 and sp[0].get("original_cues")==[8,9,10] and sp[0].get("original_text_sha256")=="e68e408e8d0a2d5bf0dfbb8db913eb5fef6c636abdfe6eeb99112ff718fe02fb" and sp[0].get("combined_source_units")==71 and sp[0].get("no_source_word_or_caption_changed") is True and sp[0].get("no_global_pause_or_speed_change") is True and sp[0].get("unchanged_original_bounds")==[2.65,6.5] and 2.65<=sp[0].get("combined_units_per_second",0)<=6.5 and [q.get("cues") for q in sp[0].get("actual_parts",[])]==[[8],[9,10]] and all(2.65<=q.get("units_per_second",0)<=6.5 and q.get("actual_time_token_count",0)>0 for q in sp[0]["actual_parts"]),"scoped actual three-take split or unchanged pace evidence missing")
        if lid=="ch02-05-soa-esb":
            p=speech.get("approved_erp_excerpt",{});q=qa.get("approved_erp_excerpt_aac",{})
            require(p.get("approved_excerpt_wav_sha256")=="4adb084d02f0e317984048ad7620104fb215ae3bf91323a32de8f732e39530da" and p.get("approved_excerpt_pcm16_sha256")=="afaa93bab01a50b31c37da710b975f0b6fc1f35e487667ba2ea97285ad522aba" and p.get("native_samples_bit_identical")==1082664 and p.get("remapped_subtitle_times_identical") is True and q.get("actual_source_clock_covered") is True and q.get("decoded_correlation",0)>=.95,"user-approved original ERP excerpt not physically verified in final video")
        require(rec["duration_seconds"]>=seconds[lid],lid+" shorter than original")
        for suffix,qkey in [(".mp4","video"),(".srt","srt"),(".timing.json","timing")]:
            require(rec["files"][lid+suffix]["sha256"]==qa["inputs"][qkey]["sha256"],lid+" checked input does not match delivered output")
        require(rec["files"][lid+".contact.png"]["sha256"]==qa["contact_sheet"]["sha256"],lid+" contact sheet differs")
        destination=bundle/"videos"/lid;destination.mkdir()
        for name in names:shutil.copyfile(folder/name,destination/name)
        (bundle/"chapters"/(lid+".md")).write_text(lesson_notes(lesson),encoding="utf-8")
        asr=read_json(folder/(lid+".asr.json"));require(asr.get("id")==lid and len(asr.get("cues",[]))==qa["subtitles"]["cues"] and asr.get("screening_only") is True and asr.get("dual_content_screen",{}).get("high_priority_flags")==0,lid+" invalid ASR or unresolved content review")
        timing=read_json(folder/(lid+".timing.json"));rows=timing["lines"];freq=timing["sample_rate"];rep=[]
        for group in speech["groups"]:
            tokens=group["token_timestamps"]
            for cue in group["cues"]:
                row=rows[cue-1];obs=asr["cues"][cue-1];lo=(row["start_sample"]-group["start_sample"])/freq;hi=(row["end_sample"]-group["start_sample"])/freq
                big="".join(t["token"].replace("@@","") for t in tokens if max(0.,lo-.065)<=t["onset"]<hi-.027)
                flags=anchored_repeat(row["caption"],row["speech"],big,obs["recognized"])
                if flags:rep.append({"cue":cue,"actual_paragraph_asr":big,"actual_aac_asr":obs["recognized"],"flags":flags})
        require(not rep,lid+" new narrow identical adjacent repetition candidates require actual independent review: "+json.dumps(rep,ensure_ascii=False))
        index.append({"same_exact_adjacent_repetitions":0,"asr_review_count":asr["high_review_count"],"continuous_paragraphs":speech["continuous_paragraphs"],"cues":speech["all_cues"],"extreme_pace_review_groups":speech["extreme_pace_review_groups"],"id":lid,"title":lesson["title"],"question":lesson["question"],"seconds":rec["duration_seconds"],"original_seconds":seconds[lid],
                      "video":f"videos/{lid}/{lid}.mp4","subtitles":f"videos/{lid}/{lid}.srt","notes":f"chapters/{lid}.md","media_provenance":rec["provenance"],"files":rec["files"]})
    total=sum(x["seconds"] for x in index);original=sum(seconds.values());require(total>=original,"course overall runtime overcompressed")
    overview={"schema":1,"duration_seconds_total":total,"original_seconds_total":original,"edition":"no-code-v3-natural-voice","lessons":42,"render_source":source,"original_repository":"tempforAI/ProjectArchitectureTutorial","original_commit":SOURCE_COMMIT,
              "all_measured_checks_passed":True,"human_listening_verified":False,
              "review_limits":["Automatic sample-clock, audio and frame checks are not human listening.","Pronunciation, naturalness, aesthetic and pedagogical quality need separate review.","This production pipeline synthesizes only speech and introduces no music."],
              "model":cfg["provider"],"voice_lock_sha256":locksha,"prior_release":BASELINE,"assembly_sources":review["batches"],"items":index}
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
            "见 tools/natural_voice_batch.py --help 和 .github/workflows/render-natural-voice-v3.yml。发生局部识别时间戳或发音故障时，按真实原生PCM与官方工作流工件恢复，只有必要的语义段复合成，成功成片按原字节带入。本版逐课实际源提交/运行/工件摘要见 videos/index.json。源稿在 course/lessons.json，原片时长在 course/source-seconds.json。",
            f"本次完整汇编源提交：{source}。首轮全量制作及每批定点恢复来源见成片清单。声线与生产参数以实际[ERP连贯试音](https://github.com/tempforAI/ProjectArchitectureTutorial3/actions/runs/53203091941)为基准；实际[Redis专名短段测试](https://github.com/tempforAI/ProjectArchitectureTutorial3/actions/runs/53204353981)验证明确口播词名。ERP试音中用户亲耳选择的两段成句在完整对应课程保留真实原样声音，见该课语音与编码检查报告；其余课程按同一声线及实际测量复核，并非整集真人试听证明。实际全部成片验收后才公开。",""]
    (bundle/"README.md").write_text("\n".join(lines),encoding="utf-8")
    print(json.dumps({"source":source,"lessons":42,"verified_files":336,"bundle":str(bundle),"human_listening_verified":False},separators=(",",":")))


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--artifacts",type=Path,required=True);p.add_argument("--bundle",type=Path,required=True);p.add_argument("--request",type=Path,required=True);a=p.parse_args()
    assemble(Path.cwd(),a.artifacts,a.bundle,a.request)
