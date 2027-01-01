"""Get exact authorized public production artifacts from a pinned official run.
Never forward the scoped token to a signed object-store URL. No refs or service writes.
"""
from pathlib import Path
from urllib import request,error,parse
import argparse,hashlib,json,os,re
REPO="tempforAI/ProjectArchitectureTutorial3"
def req(x,why):
    if not x:raise ValueError(why)
class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def rest(path):
    req(re.fullmatch(r"(runs/[0-9]+(?:/artifacts\?per_page=100)?|artifacts/[0-9]+/zip)",path),"unreviewed artifact endpoint")
    token=os.environ["READ_ACTIONS_TOKEN"]
    q=request.Request("https://api.github.com/repos/"+REPO+"/actions/"+path,headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","User-Agent":"v3-continuous-voice-scoped-recovery","X-GitHub-Api-Version":"2022-11-28"})
    return request.build_opener(NoRedirect).open(q,timeout=120)
def api(path):
    with rest(path) as a:return json.load(a)
def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1048576),b""):h.update(b)
    return h.hexdigest()
def fetch_one(meta,lock,out):
    req(meta["id"]==lock["id"] and meta["name"]==lock["name"] and meta["size_in_bytes"]==lock["bytes"] and meta["digest"]==lock["digest"] and not meta["expired"],"artifact metadata differs from exact lock")
    try:
        with rest("artifacts/"+str(meta["id"])+"/zip"):raise ValueError("expected signed artifact redirect")
    except error.HTTPError as e:
        req(e.code==302,"artifact ZIP endpoint did not redirect");url=e.headers["Location"]
    u=parse.urlparse(url);host=u.hostname or ""
    req(u.scheme=="https" and not u.username and not u.password and not u.fragment and
        (host.endswith(".blob.core.windows.net") or host.endswith(".actions.githubusercontent.com") or host.endswith(".githubusercontent.com")),"unexpected signed artifact host")
    try:
        with request.build_opener(NoRedirect).open(url,timeout=180) as response,out.open("xb") as f:
            n=0
            while b:=response.read(1048576):
                n+=len(b);req(n<=lock["bytes"],"signed blob exceeded locked size");f.write(b)
    except error.URLError:raise RuntimeError("locked artifact download failed; no release") from None
    req(n==lock["bytes"] and "sha256:"+sha(out)==lock["digest"],"actual archive differs from locked official digest")
def main():
    p=argparse.ArgumentParser();p.add_argument("--request",type=Path,required=True);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    cfg=json.loads(a.request.read_text());a.out.mkdir(parents=True,exist_ok=False)
    src=cfg["original_source"];run=cfg["original_run"];batch=cfg["batch"]
    req(run==53205759817 and src=="3fef252ce4fb7691ea9c7cbb3424dadac1562ad0" and re.fullmatch("[0-2][0-9]",batch) and 0<=int(batch)<=20,"not original production scope")
    v=api("runs/"+str(run));req(v["id"]==run and v["head_sha"]==src and v["head_repository"]["full_name"]==REPO and not v["repository"]["private"],"wrong original run")
    m=api("runs/"+str(run)+"/artifacts?per_page=100")
    req(len(m["artifacts"])==m["total_count"],"incomplete artifact list")
    locks=cfg["artifacts"];req(set(locks)=={"cache","debug"},"need cache and debug artifact locks")
    for k,item in locks.items():
        req(item["name"]=="natural-voice-v3-"+k+"-"+batch,"wrong batch artifact")
        rows=[x for x in m["artifacts"] if x["id"]==item["id"]];req(len(rows)==1,"missing exact requested artifact")
        fetch_one(rows[0],item,a.out/(k+".zip"))
    (a.out/"artifacts.json").write_text(json.dumps(m,ensure_ascii=False)+"\n",encoding="utf8")
    print(json.dumps({"batch":batch,"downloaded":{k:{x:v for x,v in item.items() if x in ("id","bytes","digest")} for k,item in locks.items()}}))
if __name__=="__main__":main()
