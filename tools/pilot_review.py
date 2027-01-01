#!/usr/bin/env python3
"""Verify exactly two immutable V3 pilot artifacts; optionally stage objects, never refs."""
import argparse,base64,hashlib,json,os,re,shutil,subprocess,time,urllib.error,urllib.request
from pathlib import Path
REPO="tempforAI/ProjectArchitectureTutorial3"
BRANCH="preview/v3-pilot-review-241cd97"
SOURCE="241cd9729f730a51985969eaa419ca4f50a847b0"
TREE="cf9823e784f363617df8248894582432ceb9fcfd"
RUN=53132433068
ARTIFACTS={
 "ch01-methodology":{"id":18398398247,"name":"no-code-pilot-ch01-methodology","bytes":11147168,
  "digest":"sha256:8eec7e7120c2334bcfbfd2d02a9668c239c9abb99c67826f3183f0ce0f7bcde4","cues":105,"high":1},
 "ch04-01-redis":{"id":18398827676,"name":"no-code-pilot-ch04-01-redis","bytes":10533802,
  "digest":"sha256:7a929f79f69df522e0009a0590b33d24e21cc8725f8aea65d39e02b0bf0c6ab3","cues":112,"high":14},
}
SUFFIX=(".mp4",".srt",".qa.json",".asr.json",".contact.png","-poster.png",".timing.json")
API="https://api.github.com/repos/"+REPO
def req(ok,why):
 if not ok:raise ValueError(why)
def read(p):
 req(p.is_file() and not p.is_symlink(),"not regular JSON")
 return json.loads(p.read_text(encoding="utf-8"))
def digest(p):
 h=hashlib.sha256()
 with p.open("rb") as f:
  for b in iter(lambda:f.read(1048576),b""):h.update(b)
 return h.hexdigest()
def oid(b):return hashlib.sha1(f"blob {len(b)}\x00".encode()+b).hexdigest()
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):return None
def api(token,method,path,payload=None):
 rx=r"/(?:actions/runs/"+str(RUN)+r"(?:/artifacts\?per_page=100)?|git/commits/[0-9a-f]{40}|git/trees/[0-9a-f]{40}(?:\?recursive=1)?)"
 req((method=="GET" and re.fullmatch(rx,path)) or (method=="POST" and path in ("/git/blobs","/git/trees","/git/commits")),"disallowed endpoint")
 data=json.dumps(payload,ensure_ascii=False,separators=(",",":")).encode() if payload is not None else None
 r=urllib.request.Request(API+path,data=data,method=method,headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json",
  "Content-Type":"application/json","X-GitHub-Api-Version":"2022-11-28","User-Agent":"v3-pilot-review"})
 try:
  with urllib.request.build_opener(NoRedirect).open(r,timeout=120) as f:return json.load(f)
 except urllib.error.HTTPError as e:raise RuntimeError(f"GitHub operation failed ({e.code}); no refs written") from None
def context():
 req(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("GITHUB_REPOSITORY")==REPO and os.environ.get("GITHUB_REF")=="refs/heads/"+BRANCH,"wrong context")
 req(subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()==os.environ["GITHUB_SHA"],"checkout differs")
 req(subprocess.check_output(["git","rev-parse","HEAD^"],text=True).strip()==SOURCE,"not exact pilot child")
 req(subprocess.check_output(["git","rev-parse",SOURCE+"^{tree}"],text=True).strip()==TREE,"pilot tree differs")
 req(not subprocess.check_output(["git","diff","--name-only","HEAD"]).strip(),"tracked source changed")
def command(args,timeout=300):
 p=subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,check=False)
 req(p.returncode==0,"media tool failed: "+args[0])
 return p.stdout
def stamp(s):
 m=re.fullmatch(r"(\d{2,}):(\d\d):(\d\d),(\d{3})",s);req(m is not None,"bad subtitle stamp")
 h,n,s,ms=map(int,m.groups());req(n<60 and s<60,"bad subtitle time")
 return h*3600+n*60+s+ms/1000
def verify(root,bundle):
 context();req(not bundle.exists(),"bundle already exists")
 token=os.environ["READ_TOKEN"];r=api(token,"GET",f"/actions/runs/{RUN}")
 req(r["head_sha"]==SOURCE and r["head_branch"]=="edition/no-code-decisions" and r["run_attempt"]==1 and
  r["status"]=="completed" and r["conclusion"]=="success" and r["repository"]["id"]==1519813437,"wrong original run")
 aa=api(token,"GET",f"/actions/runs/{RUN}/artifacts?per_page=100")["artifacts"];byid={a["id"]:a for a in aa}
 bundle.mkdir(mode=0o700);(bundle/"pilot").mkdir();summary=[]
 for lid,k in ARTIFACTS.items():
  art=byid[k["id"]]
  req(not art["expired"] and art["name"]==k["name"] and art["size_in_bytes"]==k["bytes"] and art["digest"]==k["digest"] and art["workflow_run"]["head_sha"]==SOURCE,"artifact metadata differs")
  f=root/lid;names={lid+s for s in SUFFIX if s!=".timing.json"}|{"timing.json"}
  req(f.is_dir() and not f.is_symlink() and {p.name for p in f.iterdir()}==names and all(p.is_file() and not p.is_symlink() for p in f.iterdir()),"pilot set differs")
  qa=read(f/(lid+".qa.json"));asr=read(f/(lid+".asr.json"));tm=read(f/"timing.json")
  req(qa["id"]==asr["id"]==tm["id"]==lid and qa["passed"] is True and len(qa["checks"])>=36 and all(v is True for v in qa["checks"].values()),"QA differs")
  req(asr["screening_only"] is True and asr["human_listened"] is False and qa.get("unverified"),"unsupported human claim")
  for name,key in [(lid+".mp4","video"),(lid+".srt","srt"),("timing.json","timing")]:
   req(digest(f/name)==qa["inputs"][key]["sha256"] and (f/name).stat().st_size==qa["inputs"][key]["bytes"],"checked bytes mismatch")
  req(digest(f/(lid+".contact.png"))==qa["contact_sheet"]["sha256"],"contact hash differs")
  rate,total,lines=tm["sample_rate"],tm["total_samples"],tm["lines"]
  req(rate==24000 and type(total) is int and total>0 and len(lines)==k["cues"],"clock differs")
  cues=(f/(lid+".srt")).read_text().replace("\r\n","\n").strip().split("\n\n")
  req(len(cues)==len(lines)==len(asr["cues"]),"cue count differs");prev=0
  for n,(cue,line,transcript) in enumerate(zip(cues,lines,asr["cues"]),1):
   ls=cue.splitlines();req(len(ls)>=3 and ls[0]==str(n),"cue sequence differs")
   a,b=ls[1].split(" --> ")
   req(abs(stamp(a)-line["start_sample"]/rate)<=.0011 and abs(stamp(b)-line["end_sample"]/rate)<=.0011,"SRT clock differs")
   req("\n".join(ls[2:])==line["caption"]==transcript["caption"] and transcript["cue"]==n,"cue text differs")
   req(prev<=line["start_sample"]<line["end_sample"]<=line["next_sample"]<=total,"clock not monotonic");prev=line["next_sample"]
  req(prev==total,"incomplete clock")
  probe=json.loads(command(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(f/(lid+".mp4"))]))
  v=[s for s in probe["streams"] if s["codec_type"]=="video"];a=[s for s in probe["streams"] if s["codec_type"]=="audio"]
  req(len(v)==len(a)==1 and (v[0]["codec_name"],v[0]["width"],v[0]["height"],v[0]["r_frame_rate"],a[0]["codec_name"])==("h264",1280,720,"24/1","aac"),"media codecs differ")
  seconds=float(probe["format"]["duration"]);req(abs(seconds-total/rate)<.12,"actual media length differs")
  command(["ffmpeg","-v","error","-nostdin","-xerror","-threads","1","-i",str(f/(lid+".mp4")),"-map","0:v:0","-map","0:a:0","-f","null","-"])
  high=[{key:x[key] for key in ("cue","caption","recognized","chars","edits")} for x in asr["cues"] if x["review"]]
  req(len(high)==k["high"]==asr["high_review_count"],"high-review count differs")
  dest=bundle/"pilot"/lid;dest.mkdir();files={}
  for suffix in SUFFIX:
   name=lid+suffix;src=f/("timing.json" if suffix==".timing.json" else name);shutil.copyfile(src,dest/name)
   files[name]={"sha256":digest(dest/name),"bytes":(dest/name).stat().st_size}
  row={"id":lid,"seconds":seconds,"sample_clock_seconds":total/rate,"cues":len(lines),"high_review_count":len(high),
   "raw_character_error_rate":asr["raw_character_error_rate"],"full_av_decode":True,"files":files,"high_review_cues":high,"human_listened":False}
  summary.append(row);print("PILOT_REVIEW "+json.dumps({k:v for k,v in row.items() if k!="files"},ensure_ascii=False,separators=(",",":")),flush=True)
 report={"schema":1,"pilot_source":SOURCE,"source_run":RUN,"review_workflow_source":os.environ["GITHUB_SHA"],"pilot_only":True,"not_final_course":True,
  "archive_hash_basis":"Official artifact metadata; actual extracted media independently match original QA hashes","full_av_decodes":2,"human_listened":False,"items":summary}
 (bundle/"pilot"/"review.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
 md=["# 第三版全内容试片（非最终课程）","","两集来自固定试片源，内容、声音与图示仍在复核；不是整套已交付。","4.1旧试片的 Memcached 发生模型漏读，正式版需修复。","自动检查不是人耳逐句试听，也不证明所有声调与自然度。",f"源提交：{SOURCE}；原制作运行：{RUN}。",""]
 for r in summary:
  lid=r["id"];md += [f"## {lid}","",f"[试片]({lid}/{lid}.mp4) · [字幕]({lid}/{lid}.srt) · [抽帧]({lid}/{lid}.contact.png) · [原QA]({lid}/{lid}.qa.json)","",f"真实长度 {r['seconds']:.3f} 秒，{r['cues']} 条字幕，{r['high_review_count']} 条机器差异待复核。",""]
 (bundle/"pilot"/"README.md").write_text("\n".join(md),encoding="utf-8")
 print("PILOT_REVIEW_SUMMARY "+json.dumps({"pilot_only":True,"full_decodes":2,"media_files":14,"high_review_cues":sum(x["high_review_count"] for x in summary),"human_listened":False}),flush=True)
def tree_map(o):
 req(not o.get("truncated"),"truncated tree")
 return {x["path"]:(x["mode"],x["sha"]) for x in o["tree"] if x["type"]=="blob"}
def stage(bundle,out):
 context();req(not out.exists(),"receipt exists");r=read(bundle/"pilot"/"review.json")
 req(r["pilot_source"]==SOURCE and r["source_run"]==RUN and r["full_av_decodes"]==2 and r["pilot_only"] is True,"wrong verified bundle")
 allowed={"pilot/README.md","pilot/review.json"}|{f"pilot/{i}/{i}{s}" for i in ARTIFACTS for s in SUFFIX}
 req({str(p.relative_to(bundle)) for p in bundle.rglob("*") if p.is_file() or p.is_symlink()}==allowed and all(not p.is_symlink() for p in bundle.rglob("*")),"wrong public paths")
 token=os.environ["OBJECT_TOKEN"];parent=api(token,"GET","/git/commits/"+SOURCE)
 req(parent["sha"]==SOURCE and parent["tree"]["sha"]==TREE,"wrong original pilot parent")
 old=tree_map(api(token,"GET","/git/trees/"+TREE+"?recursive=1"));expected=old.copy();entries=[]
 req(not any(x.startswith("pilot/") for x in old),"source already has pilot files")
 for rel in sorted(allowed):
  p=bundle/rel;req(0<p.stat().st_size<16000000,"object size unsafe")
  if rel not in ("pilot/README.md","pilot/review.json"):
   _,lid,name=rel.split("/");entry=next(x for x in r["items"] if x["id"]==lid)["files"][name]
   req(p.stat().st_size==entry["bytes"] and digest(p)==entry["sha256"],"staged media changed")
  data=p.read_bytes();want=oid(data);start=time.monotonic()
  actual=api(token,"POST","/git/blobs",{"encoding":"base64","content":base64.b64encode(data).decode()})
  req(actual["sha"]==want,"Git blob hash differs");time.sleep(max(0,1.4-(time.monotonic()-start)))
  entries.append({"path":rel,"mode":"100644","type":"blob","sha":want});expected[rel]=("100644",want)
 new=api(token,"POST","/git/trees",{"base_tree":TREE,"tree":entries})["sha"]
 req(tree_map(api(token,"GET","/git/trees/"+new+"?recursive=1"))==expected,"created tree differs")
 c=api(token,"POST","/git/commits",{"message":"Retain independently decoded V3 pilot review copies (not final)","tree":new,"parents":[SOURCE]})["sha"]
 actual=api(token,"GET","/git/commits/"+c)
 req(actual["sha"]==c and actual["tree"]["sha"]==new and [x["sha"] for x in actual["parents"]]==[SOURCE],"created commit differs")
 receipt={"commit_sha":c,"tree_sha":new,"parent_sha":SOURCE,"base_tree_sha":TREE,"publication_paths":len(allowed),"paths_total":len(expected),
  "media_files":14,"full_av_decodes":2,"pilot_only":True,"not_final_course":True,"refs_written":False,"source_run":RUN,"review_workflow_run":int(os.environ["GITHUB_RUN_ID"])}
 out.mkdir();(out/"object-receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
 print("PILOT_OBJECT_RECEIPT "+json.dumps(receipt,separators=(",",":")),flush=True)
def main():
 p=argparse.ArgumentParser();s=p.add_subparsers(dest="action",required=True)
 v=s.add_parser("verify");v.add_argument("--inputs",type=Path,required=True);v.add_argument("--bundle",type=Path,required=True)
 v=s.add_parser("stage");v.add_argument("--bundle",type=Path,required=True);v.add_argument("--out",type=Path,required=True)
 a=p.parse_args()
 if a.action=="verify":verify(a.inputs,a.bundle)
 else:stage(a.bundle,a.out)
if __name__=="__main__":main()
