#!/usr/bin/env python3
"""Re-synthesize six affected films and retain the other 36 from an attested complete V3 run."""
from __future__ import annotations
import argparse, hashlib, json, math, os, re, shutil, stat, subprocess, sys, tempfile, zipfile
from pathlib import Path
from urllib import error, parse, request
from batch_render import (IDS, MODEL, MODEL_SHA256, SOURCE_COMMIT, checked_qa, digest,
    lesson_notes, load_course, minutes, public_names, read_json, require, source_identity, write_json)

REPO="tempforAI/ProjectArchitectureTutorial3"
BRANCH="edition/no-code-decisions"
BASE="0b696ce1bb0e42f0cd68f3f1de380527db82bea1"
TREE="6e1eb041f1f68d89062b379ab69afef51985d620"
RUN=53135056607
ART="no-code-v3-complete"
WORKFLOW=".github/workflows/render-no-code-v3.yml"
SCRIPT="tools/repair_dechu.py"
FLOW=".github/workflows/repair-dechu-v3.yml"
REQ="course/repair-request.json"
PROOF="course/dechu-pronunciation-proof.json"
PROOF_OID="30fa34112f400c06f06d40efd30c5daaec650a14"
VOICE="tools/voice.py"
BEFORE="29b6f6e09c7d516436f0f88973194e79ede29452"
AFTER="61d056cc3ad5c6b9e0e481da59d98f0094215d75"
DROP='  "得出": "ㄉ ㄜ 2 ㄔ ㄨ 1"\n'.encode()
CUES={"ch02-04-hexagonal-clean":58,"ch02-10-evolution":16,"ch03-05-ddd-tactical":60,
      "ch04-07-nginx-gateway":68,"ch04-09-docker-kubernetes":18,"ch04-10-observability":47}
FIX=list(CUES)
GROUP=[FIX[:3],FIX[3:]]
def git(*args):return subprocess.check_output(["git",*args])
def tree(rev):
    out={}
    for row in git("ls-tree","-rz",rev).split(b"\0"):
        if not row:continue
        info,raw=row.split(b"\t",1);mode,typ,oid=info.decode().split()
        require(typ=="blob" and mode=="100644","unexpected source entry")
        out[raw.decode()]=oid
    return out
def git_blob(b):return hashlib.sha1(f"blob {len(b)}\0".encode()+b).hexdigest()
def source_gate():
    src=source_identity()
    require(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("GITHUB_REPOSITORY")==REPO
          and os.environ.get("GITHUB_REF")=="refs/heads/"+BRANCH,"wrong repository or branch")
    require(git("show","-s","--pretty=%P",src).decode().strip()==BASE,"repair must have exactly the baseline source as parent")
    require(git("rev-parse",BASE+"^{tree}").decode().strip()==TREE,"incorrect baseline source tree")
    old,new=tree(BASE),tree(src)
    added=set(new)-set(old)
    require(added in ({SCRIPT,FLOW,REQ},{SCRIPT,FLOW,REQ,PROOF}) and set(old)-set(new)==set()
            and [p for p in old if old[p]!=new[p]]==[VOICE],"must freeze every baseline tree entry other than voice.py")
    if PROOF in added:
        require(new[PROOF]==PROOF_OID and hashlib.sha256(Path(PROOF).read_bytes()).hexdigest()=="026e0d9ea58c346bd69b70b63219ebc0b6c95e135acd40282bf5449952322aeb",
            "independent before/after trace summary differs from its verified original")
    b=git("show",BASE+":"+VOICE);n=Path(VOICE).read_bytes()
    require(len(old)==23 and old[VOICE]==BEFORE and new[VOICE]==AFTER
            and b.count(DROP)==1 and b.replace(DROP,b"")==n and git_blob(n)==AFTER
            and hashlib.sha256(n).hexdigest()=="b9d6aa1d7993b6833239b9b8307ad9b19d67c4e957343ea9dab527bc1e469509",
            "voice change differs from the adjudicated single line")
    require(not git("diff","--name-only","HEAD"),"checkout modified")
    return src
def request_file():
    r=read_json(Path(REQ));fixed={"schema":1,"edition":"no-code-v3-dechu-repair","baseline_run":RUN,"baseline_source":BASE,
        "baseline_attempt":1,"artifact_name":ART,"affected_ids":FIX}
    require(type(r)==dict and set(r)==set(fixed)|{"artifact_id","artifact_bytes","artifact_digest"}
            and all(r[k]==v for k,v in fixed.items()),"unexpected repair request schema/identity")
    require(type(r["artifact_id"]) is int and r["artifact_id"]>0 and type(r["artifact_bytes"]) is int
            and 0<r["artifact_bytes"]<2_500_000_000 and re.fullmatch(r"sha256:[0-9a-f]{64}",r["artifact_digest"]),"actual baseline artifact metadata required")
    return r
class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def rest(path):
    token=os.environ["READ_ACTIONS_TOKEN"];require(token,"missing read-only Actions API token")
    req=request.Request("https://api.github.com/repos/"+REPO+"/actions/"+path,
        headers={"User-Agent":"tutorial3-targeted-repair","Authorization":"Bearer "+token,
                 "Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"})
    return request.build_opener(NoRedirect).open(req,timeout=120)
def api(path):
    with rest(path) as out:
        require(out.status==200,"GitHub API not 200");return json.load(out)
def attest(r):
    base=f"runs/{RUN}";v=api(base)
    require(v["id"]==RUN and v["repository"]["full_name"]==REPO and v["repository"]["private"] is False
        and v["head_repository"]["full_name"]==REPO and v["head_sha"]==BASE and v["head_branch"]==BRANCH
        and v["status"]=="completed" and v["conclusion"]=="success" and v["event"]=="push" and v["run_attempt"]==1
        and v["path"]==WORKFLOW,"full specified V3 baseline is not completed successfully")
    job=api(base+"/attempts/1/jobs?per_page=100");jobs=job["jobs"];names=[j["name"] for j in jobs]
    require(job["total_count"]==len(jobs)==9 and names.count("plan")==names.count("assemble")==1
        and sorted(int(m[1]) for n in names if (m:=re.match(r"^render \((0[0-6])(?:,|\))",n)))==list(range(7))
        and all(j["status"]=="completed" and j["conclusion"]=="success" and j["head_sha"]==BASE for j in jobs),"baseline jobs absent, skipped or failed")
    checked_steps={"Verify all 42 videos and their complete media and content inventory","Retain the exact fully checked publication bundle",
        "Stage Git objects only and confirm complete tree, no public ref"}
    stage=next(j for j in jobs if j["name"]=="assemble")
    require(checked_steps<={x["name"] for x in stage["steps"] if x.get("conclusion")=="success"},"baseline assembly or object staging not accepted")
    av=api(base+"/artifacts?per_page=100");objects=av["artifacts"]
    require(len(objects)==av["total_count"] and len(objects)<100,"incomplete Actions artifact page")
    matches=[x for x in objects if x["name"]==ART];require(len(matches)==1,"no unique complete baseline artifact")
    a=matches[0]
    require(a["id"]==r["artifact_id"] and a.get("expired") is False and a["size_in_bytes"]==r["artifact_bytes"]
       and a.get("digest")==r["artifact_digest"],"official artifact differs from locked request")
    return a
def expected_paths():
    return {"README.md","videos/index.json"}|{f"chapters/{i}.md" for i in IDS}|{f"videos/{i}/{n}" for i in IDS for n in public_names(i)}
def download(r,dest):
    require(not dest.exists(),"baseline extraction needs fresh path");a=attest(r)
    try:
        with rest("artifacts/"+str(a["id"])+"/zip") as resp:raise ValueError("expected official signed 302")
    except error.HTTPError as e:
        require(e.code==302,"artifact zip endpoint did not redirect");url=e.headers["Location"]
    parsed=parse.urlparse(url);host=parsed.hostname or ""
    require(parsed.scheme=="https" and not parsed.username and not parsed.password and not parsed.fragment and
        (host.endswith(".blob.core.windows.net") or host.endswith(".actions.githubusercontent.com") or host.endswith(".githubusercontent.com")),
        "unrecognized signed GitHub artifact host")
    with tempfile.TemporaryDirectory(prefix="v3-archive-") as tmp:
        z=Path(tmp)/"complete.zip"
        try:
            with request.build_opener(NoRedirect).open(url,timeout=180) as response,z.open("xb") as to:
                require(response.status==200,"baseline artifact not 200");total=0
                while chunk:=response.read(1048576):
                    total+=len(chunk);require(total<=r["artifact_bytes"],"artifact size exceeds lock");to.write(chunk)
        except error.URLError:raise RuntimeError("official signed download failed; no release") from None
        require(total==r["artifact_bytes"] and "sha256:"+digest(z)==r["artifact_digest"],"actual archive bytes differ from official digest")
        allow=expected_paths();parents={str(d) for n in allow for d in Path(n).parents if str(d)!="."}
        with zipfile.ZipFile(z) as archive:
            seen=set();seen_files=set();dest.mkdir()
            for f in archive.infolist():
                n=f.filename;require(n not in seen,"duplicate zip entry");seen.add(n)
                if f.is_dir():
                    require(n[:-1] in parents and stat.S_IFMT(f.external_attr>>16) in (0,stat.S_IFDIR),"unexpected archive directory");continue
                require(n in allow and stat.S_IFMT(f.external_attr>>16) in (0,stat.S_IFREG)
                        and 0<f.file_size<95_000_000,"unexpected archive member")
                p=dest/n;p.parent.mkdir(exist_ok=True,parents=True)
                with archive.open(f) as fr,p.open("xb") as to:shutil.copyfileobj(fr,to)
                require(p.stat().st_size==f.file_size,"short archive entry");seen_files.add(n)
            require(seen_files==allow,"complete baseline files missing")
def validate_files(folder,lid,files,original):
    names=set(public_names(lid));require(set(files)==names=={p.name for p in folder.iterdir()},"wrong file set "+lid)
    for name in names:
        p=folder/name;q=files[name]
        require(p.is_file() and not p.is_symlink() and type(q["bytes"]) is int and
                0<q["bytes"]<95_000_000 and p.stat().st_size==q["bytes"] and digest(p)==q["sha256"],"file digest mismatch "+str(p))
    qa=checked_qa(folder/(lid+".qa.json"),lid,original)
    for suffix,key in ((".mp4","video"),(".srt","srt"),(".timing.json","timing")):
        require(files[lid+suffix]["sha256"]==qa["inputs"][key]["sha256"],"QA checked different files: "+lid)
    require(files[lid+".contact.png"]["sha256"]==qa["contact_sheet"]["sha256"],"contact differs: "+lid)
    asr=read_json(folder/(lid+".asr.json"));p=read_json(folder/(lid+".phones.json"));tm=read_json(folder/(lid+".timing.json"))
    k=qa["subtitles"]["cues"]
    require(asr["id"]==p["id"]==tm["id"]==lid and len(asr["cues"])==p["all_cues"]==len(p["cues"])==len(tm["lines"])==k
        and asr["screening_only"] is True and asr["human_listened"] is False and p["human_listened"] is False
        and p["actual_oov_words_or_characters"]==0 and p["all_expected_han_covered"] is True and p["model_sha256"]==MODEL_SHA256
        and all(x["all_han_covered"] is True for x in p["cues"]),"incomplete measured ASR, timing, or phoneme evidence: "+lid)
    return qa,asr,p

def render_three(root,batch,model_dir,asr_model,work,dist):
    source=source_gate();lessons,seconds=load_course(root)
    require(batch in ("00","01"),"only two disjoint repair shards")
    selected=[x for x in lessons if x["id"] in GROUP[int(batch)]]
    require([x["id"] for x in selected]==GROUP[int(batch)] and not work.exists() and not dist.exists(),"wrong three lessons or workdirs")
    from phone_audit import cases
    actual={i:[] for i in FIX}
    for c in cases(root/"course/lessons.json",IDS):
        if "得出" in c["speech"]:
            require(c["id"] in CUES and c["speech"].count("得出")==1,"new occurrence in course")
            actual[c["id"]].append(c["cue"])
    require(actual=={i:[n] for i,n in CUES.items()},"actual fixed Sherpa input no longer has six specified target cues")
    work.mkdir(parents=True);dist.mkdir(parents=True)
    sys.path.insert(0,str(root/"tools"))
    from voice import make_tts,narrate,paired
    from draw import render,make_plate
    subprocess.run([sys.executable,str(root/"tools/phone_audit.py"),"--lessons",str(root/"course/lessons.json"),"--model",str(model_dir),"--ids",*[x["id"] for x in selected],"--out",str(work),"--strict"],cwd=root,check=True)
    tts=make_tts(str(model_dir),2);records=[]
    for lesson in selected:
        lid=lesson["id"];folder=work/lid
        for si,s in enumerate(lesson["scenes"]):
            for bi,beat in enumerate(s["beats"]):
                for caption,_ in paired(beat):make_plate(lesson,si,bi,caption)
        print(json.dumps({"id":lid,"phase":"synthesis","source":source}),flush=True)
        narrate(lesson,tts,folder,14,work/"voice-cache")
        print(json.dumps({"id":lid,"phase":"render"}),flush=True)
        render(lesson,folder,24,poster=False);render(lesson,folder,24,poster=True)
        subprocess.run([sys.executable,str(root/"tools/check_render.py"),"--out",str(folder),"--id",lid,"--source-seconds",str(seconds[lid])],cwd=root,check=True)
        qa=checked_qa(folder/(lid+".qa.json"),lid,seconds[lid])
        subprocess.run([sys.executable,str(root/"tools/asr.py"),"--out",str(folder),"--id",lid,"--model",str(asr_model)],cwd=root,check=True)
        asr=read_json(folder/(lid+".asr.json"));require(asr.get("id")==lid and asr.get("screening_only") is True and asr.get("human_listened") is False and len(asr.get("cues",[]))==qa["subtitles"]["cues"],lid+" incomplete independent ASR")
        for fname,qkey in [(lid+".mp4","video"),(lid+".srt","srt"),("timing.json","timing")]:
            require(digest(folder/fname)==qa["inputs"][qkey]["sha256"],lid+" changed after QA")
        destination=dist/lid;destination.mkdir()
        shutil.copyfile(folder/"timing.json",destination/(lid+".timing.json"))
        for name in public_names(lid):
            if name!=lid+".timing.json": shutil.copyfile(folder/name,destination/name)
        phones=read_json(folder/(lid+".phones.json"));require(phones.get("id")==lid and phones.get("actual_oov_words_or_characters")==0 and phones.get("all_expected_han_covered") is True and phones.get("all_cues")==qa["subtitles"]["cues"],lid+" actual frontend evidence is incomplete")
        records.append({"id":lid,"source":source,"measured_qa_passed":True,"duration_seconds":qa["media"]["durations_seconds"]["format"],
                        "files":{n:{"sha256":digest(destination/n),"bytes":(destination/n).stat().st_size} for n in public_names(lid)}})
        print(json.dumps({"id":lid,"phase":"verified","outputs":8}),flush=True)
    write_json(dist/("batch-"+batch+".json"),{"schema":1,"batch":batch,"source":source,"ids":[x["id"] for x in selected],"model_sha256":MODEL_SHA256,"records":records})


def cmp_phones(old,new,lid):
    cue=CUES[lid];bad={"word":"得出","phones":"ㄉ ㄜ 2 ㄔ ㄨ 1"};good={"word":"得","phones":"ㄉ ㄜ 5"}
    require(len(old["cues"])==len(new["cues"]),"changed cue count "+lid)
    for n,(a,b) in enumerate(zip(old["cues"],new["cues"]),1):
        require(a["cue"]==b["cue"]==n,"cue order changed")
        if n!=cue:
            require("得出" not in a["speech"] and a==b,"unrelated cue differs: "+lid+":"+str(n));continue
        require(a["speech"].count("得出")==1 and a["polyphone_tokens"].count(bad)==1 and a["contextual_tokens"].count(bad)==1,
                "baseline did not observe the expected incorrect lexeme: "+lid)
        want=dict(a);want["polyphone_tokens"]=[good if t==bad else t for t in a["polyphone_tokens"]]
        want["contextual_tokens"]=[t for t in a["contextual_tokens"] if t!=bad]
        require(want==b,"corrected cue differs outside the observed neutral-tone substitution: "+lid)
def row(item):
    p=item["id"].split("-",2);no=p[0][2:]+("."+p[1] if p[1].isdigit() else "")
    return f'| {no} | [{item["title"]}]({item["video"]}) | {minutes(item["seconds"])} | [图文]({item["notes"]}) / [字幕]({item["subtitles"]}) |'
def duration(n):
    t=round(n);return f"{t//3600} 小时 {t%3600//60} 分 {t%60} 秒"
def once(s,a,b):
    require(s.count(a)==1,"baseline README no longer has unique expected text: "+a)
    return s.replace(a,b,1)
def assemble(root,base,art,bundle):
    source=source_gate();r=request_file();lessons,seconds=load_course(root);run=int(os.environ["GITHUB_RUN_ID"])
    require(run!=RUN and run>0 and not bundle.exists(),"wrong fix run or bundle path")
    download(r,base)
    idx=read_json(base/"videos/index.json");original=sum(seconds.values());oldtotal=idx["duration_seconds_total"]
    require(idx["edition"]=="no-code-v3" and idx["schema"]==1 and idx["lessons"]==42 and
        idx["render_source"]==BASE and idx["original_commit"]==SOURCE_COMMIT and idx["original_repository"]=="tempforAI/ProjectArchitectureTutorial"
        and idx["human_listening_verified"] is False and idx["all_measured_checks_passed"] is True
        and idx["model"]=={"id":MODEL,"sha256":MODEL_SHA256,"speaker":14} and [i["id"] for i in idx["items"]]==IDS
        and math.isclose(oldtotal,sum(i["seconds"] for i in idx["items"]),abs_tol=1e-6) and
        math.isclose(idx["original_seconds_total"],original,abs_tol=1e-6),"baseline index differs from the exact full course")
    require({p.name for p in art.iterdir()}==set(FIX)|{"batch-00.json","batch-01.json"},"unexpected six-lesson repair files")
    rec={}
    for k,group in enumerate(GROUP):
        m=read_json(art/f"batch-{k:02}.json");records=m["records"]
        require(m["schema"]==1 and m["batch"]==f"{k:02}" and m["model_sha256"]==MODEL_SHA256 and m["source"]==source
            and [t["id"] for t in records]==m["ids"]==group
            and all(t["source"]==source and t["measured_qa_passed"] is True for t in records),"wrong repair-shard receipt")
        rec.update((t["id"],t) for t in records)
    require(list(rec)==FIX,"overlapping or incomplete repair shards")
    md=(base/"README.md").read_text(encoding="utf-8");bundle.mkdir();(bundle/"videos").mkdir();(bundle/"chapters").mkdir()
    for l,i in zip(lessons,idx["items"]):
        lid=l["id"];was=base/"videos"/lid;names=public_names(lid);target=bundle/"videos"/lid;target.mkdir()
        require(i["title"]==l["title"] and i["question"]==l["question"] and i["original_seconds"]==seconds[lid]
            and i["video"]==f"videos/{lid}/{lid}.mp4" and i["subtitles"]==f"videos/{lid}/{lid}.srt" and i["notes"]==f"chapters/{lid}.md",
            "baseline item routes or source content differ: "+lid)
        qa,asr,phones=validate_files(was,lid,i["files"],seconds[lid])
        require(qa["media"]["durations_seconds"]["format"]==i["seconds"] and asr["high_review_count"]==i["asr_review_count"],
                "baseline timing or screening receipts differ: "+lid)
        notes=base/i["notes"]
        require(notes.read_bytes()==lesson_notes(l).encode(),"chapter differs from frozen lesson source: "+lid)
        shutil.copyfile(notes,bundle/i["notes"])
        oldrow=row(i);require(md.count(oldrow)==1,"baseline README item differs: "+lid)
        if lid in rec:
            reci=rec[lid];orig_mp4=i["files"][lid+".mp4"]["sha256"]
            folder=art/lid;q,a,p=validate_files(folder,lid,reci["files"],seconds[lid])
            require(q["media"]["durations_seconds"]["format"]==reci["duration_seconds"]
                and reci["files"][lid+".mp4"]["sha256"]!=orig_mp4,"repaired media stale or measured duration differs: "+lid)
            cmp_phones(phones,p,lid)
            i.update(files=reci["files"],seconds=reci["duration_seconds"],asr_review_count=a["high_review_count"])
            i["media_provenance"]={"kind":"regenerated","render_source":source,"run_id":run,"affected_cue":CUES[lid],
                "before_polyphone_token":["得出","ㄉ ㄜ 2 ㄔ ㄨ 1"],"after_polyphone_token":["得","ㄉ ㄜ 5"]}
            md=once(md,oldrow,row(i))
        else:
            require(all("得出" not in x["speech"] for x in phones["cues"]),"unexpected baseline occurrence: "+lid)
            i["media_provenance"]={"kind":"reused-byte-identical","render_source":BASE,"run_id":RUN,"artifact_id":r["artifact_id"]}
            folder=was
        for n in names:
            dest=target/n;shutil.copyfile(folder/n,dest)
            require(dest.stat().st_size==i["files"][n]["bytes"] and digest(dest)==i["files"][n]["sha256"],"assembled bytes differ: "+lid+"/"+n)
    total=sum(i["seconds"] for i in idx["items"]);require(total>=.95*original,"overall runtime compressed")
    idx.update(render_source=source,duration_seconds_total=total,media_provenance={
      "description":"The source identifies this assembly. Each item names its actual media-render source and run.",
      "baseline":{"run_id":RUN,"attempt":1,"source":BASE,"artifact_id":r["artifact_id"],"name":ART,"bytes":r["artifact_bytes"],"digest":r["artifact_digest"]},
      "repair":{"run_id":run,"source":source,"affected_cues":CUES,"newly_rendered_lessons":6},
      "reused_lessons":36,"reused_files_verified_byte_identical":288,"human_listened":False})
    write_json(bundle/"videos/index.json",idx)
    md=once(md,"实际成片总长 "+duration(oldtotal)+"，","实际成片总长 "+duration(total)+"，")
    md=once(md,"全部四十二集通过本次源版本的完整解码、音画时长、静音与削波、字幕时序和画面抽样检查。",
            "四十二集都有完整解码、音画时长、静音与削波、字幕时序和画面抽样检查记录。三十六集沿用首轮实测成片，六集修正读音后重新制作、检查。")
    md=once(md,"本次实际渲染的源提交："+BASE+"。实际全部成片验收后才公开。",
            f"首轮制作源：{BASE}（[完整制作记录](https://github.com/{REPO}/actions/runs/{RUN})）。"
            f"修音制作源：{source}（[六集重新制作记录](https://github.com/{REPO}/actions/runs/{run})）。"
            "每课的实际来源及文件摘要见清单。复现修音步骤见 tools/repair_dechu.py 和 .github/workflows/repair-dechu-v3.yml。")
    (bundle/"README.md").write_text(md,encoding="utf-8")
    require({str(p.relative_to(bundle)) for p in bundle.rglob("*") if p.is_file()}==expected_paths(),"final set incomplete")
    print(json.dumps({"source":source,"baseline":BASE,"baseline_run":RUN,"baseline_artifact":r["artifact_id"],"reused_lessons":36,
        "regenerated_lessons":6,"verified_files":336,"chapters":42,"actual_seconds":total,"published_refs":0},ensure_ascii=False),flush=True)
def main():
    pr=argparse.ArgumentParser(description=__doc__);subs=pr.add_subparsers(dest="mode",required=True)
    s=subs.add_parser("plan");s.add_argument("--github-output",type=Path)
    s=subs.add_parser("render");s.add_argument("--batch",choices=["00","01"],required=True)
    for k in ("model","asr-model","work","dist"):s.add_argument("--"+k,type=Path,required=True)
    s=subs.add_parser("assemble")
    for k in ("baseline","artifacts","bundle"):s.add_argument("--"+k,type=Path,required=True)
    a=pr.parse_args();root=Path.cwd().resolve()
    if a.mode=="plan":
        src=source_gate();r=request_file();attest(r);load_course(root)
        if a.github_output:
            with a.github_output.open("a",encoding="utf-8") as f:f.write("source="+src+"\n")
        print(json.dumps({"source":src,"approved_baseline":RUN,"complete_artifact":r["artifact_id"],"two_shards":GROUP}))
    elif a.mode=="render":
        request_file();render_three(root,a.batch,a.model,a.asr_model,a.work,a.dist)
    else:assemble(root,a.baseline,a.artifacts,a.bundle)
if __name__=="__main__":main()
