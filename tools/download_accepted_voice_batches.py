"""Assemble only actual accepted batch artifacts, preserving exact media bytes and provenance."""
from pathlib import Path,PurePosixPath
from urllib import request,error,parse
import argparse,json,hashlib,re,os,stat,zipfile,shutil,tempfile
from natural_voice_batch import IDS,public_names,require,digest,source_identity,voice_lock
REPO="tempforAI/ProjectArchitectureTutorial3"
FULL_RUN=53205759817
FULL_SOURCE="3fef252ce4fb7691ea9c7cbb3424dadac1562ad0"
class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def rest(path):
    require(re.fullmatch(r"(runs/[0-9]+(?:/(?:artifacts|jobs)\?per_page=100)?|artifacts/[0-9]+/zip)",path),"unreviewed read endpoint")
    token=os.environ["READ_ACTIONS_TOKEN"]
    q=request.Request("https://api.github.com/repos/"+REPO+"/actions/"+path,headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","User-Agent":"v3-verified-batch-assembly","X-GitHub-Api-Version":"2022-11-28"})
    return request.build_opener(NoRedirect).open(q,timeout=120)
def api(path):
    with rest(path) as a:return json.load(a)
def download(meta,lock,path):
    require(meta["id"]==lock["artifact_id"] and meta["name"]==lock["artifact_name"] and meta["size_in_bytes"]==lock["artifact_bytes"] and meta["digest"]==lock["artifact_digest"] and not meta["expired"],"artifact identity differs from reviewed lock")
    require(meta["workflow_run"]["id"]==lock["run"] and meta["workflow_run"]["head_sha"]==lock["source"],"artifact source run mismatch")
    try:
        with rest("artifacts/"+str(meta["id"])+"/zip"):raise ValueError("expected signed artifact redirect")
    except error.HTTPError as e:
        require(e.code==302,"artifact ZIP endpoint did not redirect");url=e.headers["Location"]
    u=parse.urlparse(url);host=u.hostname or ""
    require(u.scheme=="https" and not u.username and not u.password and not u.fragment and
            (host.endswith(".blob.core.windows.net") or host.endswith(".actions.githubusercontent.com") or host.endswith(".githubusercontent.com")),"unexpected signed artifact host")
    try:
        with request.build_opener(NoRedirect).open(url,timeout=180) as response,path.open("xb") as f:
            n=0
            while b:=response.read(1048576):
                n+=len(b);require(n<=lock["artifact_bytes"],"archive exceeds lock");f.write(b)
    except error.URLError:raise RuntimeError("signed batch download failed; no release") from None
    require(n==lock["artifact_bytes"] and "sha256:"+digest(path)==lock["artifact_digest"],"actual batch archive differs from approved digest")
def extract(z,lock,out):
    b=lock["batch"];group=IDS[2*int(b):2*(int(b)+1)]
    expected={f"batch-{b}.json"}|{f"{lid}/{name}" for lid in group for name in public_names(lid)}
    seen=set()
    with zipfile.ZipFile(z) as f:
        require(len(f.infolist())<=20,"unexpected number of batch files")
        for i in f.infolist():
            p=PurePosixPath(i.filename)
            require(not p.is_absolute() and ".." not in p.parts and "\\" not in i.filename and i.filename not in seen,"unsafe or duplicate artifact path")
            if i.is_dir():
                require(i.filename.rstrip("/") in group,"unexpected batch archive directory");continue
            require(i.filename in expected and stat.S_IFMT(i.external_attr>>16) in (0,stat.S_IFREG) and 0<i.file_size<95_000_000,"unexpected media artifact member")
            seen.add(i.filename);dest=out.joinpath(*p.parts);dest.parent.mkdir(exist_ok=True,parents=True)
            with f.open(i) as a,dest.open("xb") as bfile:shutil.copyfileobj(a,bfile)
            require(dest.stat().st_size==i.file_size,"archive extraction truncated")
    require(seen==expected,"complete batch media missing")
def main():
    p=argparse.ArgumentParser();p.add_argument("--request",type=Path,required=True);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    cfg=json.loads(a.request.read_text());_,locksha=voice_lock(Path.cwd())
    require(cfg["schema"]==1 and cfg["voice_lock_sha256"]==locksha and cfg["original_production_run"]==FULL_RUN and cfg["original_production_source"]==FULL_SOURCE,"invalid reviewed assembly request")
    rows=cfg["batches"];require([x["batch"] for x in rows]==[f"{i:02}" for i in range(21)],"not exact 21 batches")
    a.out.mkdir(parents=True,exist_ok=False);runs={}
    for lock in rows:
        run=lock["run"];bid=lock["batch"]
        if run not in runs:
            status=api("runs/"+str(run));require(status["id"]==run and status["repository"]["full_name"]==REPO and not status["repository"]["private"] and status["head_repository"]["full_name"]==REPO and status["head_sha"]==lock["source"] and status["status"]=="completed","source run not the reviewed complete workflow")
            jobs=api("runs/"+str(run)+"/jobs?per_page=100");arts=api("runs/"+str(run)+"/artifacts?per_page=100")
            require(len(jobs["jobs"])==jobs["total_count"] and len(arts["artifacts"])==arts["total_count"],"incomplete official job/artifact listing")
            runs[run]=(status,jobs["jobs"],arts["artifacts"])
        status,jobs,arts=runs[run];require(status["head_sha"]==lock["source"],"reviewed source differs")
        if run==FULL_RUN:
            require(lock["source"]==FULL_SOURCE and lock["artifact_name"]=="natural-voice-v3-render-"+bid,"bad original batch scope")
            actual=[j for j in jobs if j["name"].startswith("render ("+bid+",")]
        else:
            require(status["conclusion"]=="success" and lock["artifact_name"]=="natural-voice-v3-repaired-batch","repair did not successfully complete")
            actual=[j for j in jobs if j["name"]=="scoped-repair"]
        require(len(actual)==1 and actual[0]["status"]=="completed" and actual[0]["conclusion"]=="success" and actual[0]["head_sha"]==lock["source"],"did not verify accepted render/repaired batch")
        match=[i for i in arts if i["id"]==lock["artifact_id"]];require(len(match)==1,"missing reviewed immutable batch artifact")
        with tempfile.TemporaryDirectory(prefix="v3-media-batch-") as tmp:
            z=Path(tmp)/"batch.zip";download(match[0],lock,z);extract(z,lock,a.out)
        print(json.dumps({"batch":bid,"run":run,"source":lock["source"],"artifact_id":lock["artifact_id"],"exact_sha256":lock["artifact_digest"],"verified_files":17}),flush=True)
if __name__=="__main__":main()
