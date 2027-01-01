"""Materialize only the exact user-approved, immutable ERP pilot artifact."""
from pathlib import Path
import argparse,json
from download_locked_voice_artifacts import api,fetch_one,req
RUN=53203091941
SRC="3cf5a1666b69183b34a09468f85d904d706213ad"
LOCK={"id":18427716021,"name":"v3-voice-cadence-comparison","bytes":28840899,"digest":"sha256:82b3e3113f81d0fd3310380f6172b2034ef406c7a1d587cd150d674c52f24b90"}
def main():
 p=argparse.ArgumentParser();p.add_argument("--out",type=Path,required=True);a=p.parse_args()
 v=api("runs/"+str(RUN));req(v["status"]=="completed" and v["conclusion"]=="success" and v["head_sha"]==SRC,"approved ERP official run changed")
 m=api("runs/"+str(RUN)+"/artifacts?per_page=100");records=[x for x in m["artifacts"] if x["id"]==LOCK["id"]]
 req(len(records)==1 and records[0]["workflow_run"]["head_sha"]==SRC,"approved ERP artifact source changed")
 a.out.mkdir(exist_ok=False,parents=True);fetch_one(records[0],LOCK,a.out/"approved-erp.zip")
 (a.out/"artifacts.json").write_text(json.dumps(m,ensure_ascii=False)+"\n",encoding="utf8")
 print("Verified immutable approved ERP sample",LOCK["id"],LOCK["digest"],flush=True)
if __name__=="__main__":main()
