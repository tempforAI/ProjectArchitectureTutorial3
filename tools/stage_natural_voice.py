#!/usr/bin/env python3
"""Stage one fully checked V3 bundle in its own repository. This script never writes refs."""
from __future__ import annotations
import argparse, base64, hashlib, json, os, re, subprocess, time, urllib.error, urllib.request
from pathlib import Path
from batch_render import IDS, digest, require
from natural_voice_batch import public_names, validate_speech
REPO="tempforAI/ProjectArchitectureTutorial3"
API="https://api.github.com/repos/"+REPO
def read(path):
    require(path.is_file() and not path.is_symlink(),"missing regular JSON")
    return json.loads(path.read_text(encoding="utf-8"))
def sha(data):return hashlib.sha1(f"blob {len(data)}\x00".encode("ascii")+data).hexdigest()
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def api(token,method,path,value=None):
    require((method=="GET" and re.fullmatch(r"/git/(commits/[a-f0-9]{40}|trees/[a-f0-9]{40}(?:\?recursive=1)?)",path)) or
            (method=="POST" and path in ("/git/blobs","/git/trees","/git/commits")),"unauthorized object endpoint")
    require(bool(token),"missing scoped token")
    body=json.dumps(value,separators=(",",":"),ensure_ascii=False).encode("utf-8") if value is not None else None
    req=urllib.request.Request(API+path,data=body,method=method,headers={
        "Accept":"application/vnd.github+json","Authorization":"Bearer "+token,
        "X-GitHub-Api-Version":"2022-11-28","Content-Type":"application/json","User-Agent":"no-code-v3-object-publication"})
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=120) as r:return json.load(r)
    except urllib.error.HTTPError as e:raise RuntimeError(f"GitHub object action returned {e.code}; no ref written") from None
def tree_map(value):
    require(not value.get("truncated") and isinstance(value.get("tree"),list),"truncated tree")
    return {x["path"]:(x["mode"],x["sha"]) for x in value["tree"] if x["type"]=="blob"}
def main():
    p=argparse.ArgumentParser();p.add_argument("--bundle",type=Path,required=True);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    root=Path.cwd().resolve();bundle=a.bundle.resolve(strict=True);source=os.environ["GITHUB_SHA"]
    require(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("GITHUB_REPOSITORY")==REPO and
            os.environ.get("GITHUB_REF")=="refs/heads/edition/natural-voice-v3" and re.fullmatch("[a-f0-9]{40}",source),"wrong production source")
    require(subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()==source and
            not subprocess.check_output(["git","diff","--name-only","HEAD"]).strip(),"source changed")
    require(bundle.is_relative_to(root) and not a.out.exists(),"wrong bundle or receipt")
    allowed={"README.md","videos/index.json"}|{f"chapters/{i}.md" for i in IDS}|{f"videos/{i}/{n}" for i in IDS for n in public_names(i)}
    found={str(x.relative_to(bundle)) for x in bundle.rglob("*") if x.is_file() or x.is_symlink()}
    require(found==allowed and all(not x.is_symlink() for x in bundle.rglob("*")),"incomplete or unexpected public bundle")
    overview=read(bundle/"videos/index.json")
    require(overview.get("edition")=="no-code-v3-natural-voice" and overview.get("render_source")==source and overview.get("all_measured_checks_passed") is True
            and overview.get("human_listening_verified") is False and [x["id"] for x in overview["items"]]==IDS,"wrong verified index")
    for i in overview["items"]:
        lid=i["id"];folder=bundle/"videos"/lid
        require(set(i["files"])==set(public_names(lid)),"missing media inventory")
        for n,value in i["files"].items():
            f=folder/n;require(f.stat().st_size==value["bytes"] and digest(f)==value["sha256"],"media inventory mismatch")
        require(read(folder/(lid+".qa.json")).get("passed") is True,"measured QA failed")
        require(read(folder/(lid+".asr.json")).get("screening_only") is True,"no independent ASR")
        p=read(folder/(lid+".speech.json"));validate_speech(p,lid,read(folder/(lid+".timing.json")),guard_required=True)
        require(not p.get("extreme_pace_review_groups") and read(folder/(lid+".asr.json")).get("dual_content_screen",{}).get("high_priority_flags")==0,"unresolved content or pace review")
    token=os.environ["OBJECT_TOKEN"];parent=api(token,"GET","/git/commits/"+source)
    require(parent["sha"]==source,"parent identity mismatch")
    base=parent["tree"]["sha"];original=tree_map(api(token,"GET","/git/trees/"+base+"?recursive=1"))
    staged=[];known={x[1] for x in original.values()};expected=original.copy()
    # All prior published objects remain in history. Remove only superseded Kokoro
    # frontend receipts from the new release tree, so they cannot describe new audio.
    stale={f"videos/{i}/{i}.phones.json" for i in IDS}
    require(stale <= set(original),"published prior frontend receipts missing")
    for rel in sorted(stale):
        del expected[rel]
        staged.append({"path":rel,"mode":"100644","type":"blob","sha":None})
    for i in IDS:
        rel=f"chapters/{i}.md"
        require(rel in original and original[rel]==("100644",sha((bundle/rel).read_bytes())),
                "lesson notes or knowledge content changed: "+i)
    for rel in sorted(allowed):
        f=bundle/rel;require(0<f.stat().st_size<95000000,"publication file size unsafe")
        data=f.read_bytes();want=sha(data)
        if want not in known:
            start=time.monotonic();r=api(token,"POST","/git/blobs",{"encoding":"base64","content":base64.b64encode(data).decode("ascii")})
            require(r.get("sha")==want,"blob identity mismatch")
            time.sleep(max(0,1.4-(time.monotonic()-start)));known.add(want)
        staged.append({"path":rel,"mode":"100644","type":"blob","sha":want});expected[rel]=("100644",want)
        if (len(staged)-len(stale))%30==0: print(json.dumps({"verified_objects":len(staged)-len(stale),"total":len(allowed)}),flush=True)
    new=api(token,"POST","/git/trees",{"base_tree":base,"tree":staged})["sha"]
    require(tree_map(api(token,"GET","/git/trees/"+new+"?recursive=1"))==expected,"exact final tree differs")
    commit=api(token,"POST","/git/commits",{"message":"Deliver 42 full architecture films with continuous narration and measured alignment","tree":new,"parents":[source]})["sha"]
    actual=api(token,"GET","/git/commits/"+commit)
    require(actual["sha"]==commit and actual["tree"]["sha"]==new and [p["sha"] for p in actual["parents"]]==[source],"actual commit identity differs")
    receipt={"commit_sha":commit,"tree_sha":new,"parent_sha":source,"paths":len(expected),"publication_paths":len(allowed),
        "verified_media":42*8,"removed_superseded_kokoro_receipts":len(stale),"refs_written":False,"run_id":int(os.environ["GITHUB_RUN_ID"])}
    a.out.mkdir();(a.out/"object-receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
    print(json.dumps(receipt),flush=True)
if __name__=="__main__":main()
