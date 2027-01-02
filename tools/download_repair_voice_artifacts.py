"""Download the immutable artifacts of one previously failed repair and its
exact public request. No refs are changed. Original production fetch remains
in download_locked_voice_artifacts.py. No credentials are sent to raw media
storage, raw.githubusercontent.com or redirected elsewhere.
"""
import argparse,hashlib,json,re
from pathlib import Path
from urllib import request
from download_locked_voice_artifacts import REPO,NoRedirect,req,api,fetch_one
def validate(cfg):
 p=cfg['resume_from'];b=cfg['batch'];run=p['run_id'];src=p['source_sha']
 req(cfg['original_run']==53205759817 and cfg['original_source']=='3fef252ce4fb7691ea9c7cbb3424dadac1562ad0' and p['batch']==b and re.fullmatch(r'\d\d',b) and 0<=int(b)<=20,'wrong course origin/batch')
 req(type(run)is int and run>0 and run!=cfg['original_run'] and re.fullmatch('[0-9a-f]{40}',src) and re.fullmatch('[0-9a-f]{40}',p['previous_request_git_blob']) and re.fullmatch('[0-9a-f]{64}',p['previous_request_sha256']),'not a fixed prior GitHub run, commit and exact scope')
 return p
def download(cfg,out):
 p=validate(cfg);b=cfg['batch'];run=p['run_id'];src=p['source_sha'];v=api('runs/'+str(run))
 req(v['id']==run and v['head_sha']==src and v['head_repository']['full_name']==REPO and v['repository']['full_name']==REPO and not v['repository']['private'] and
     re.fullmatch('repair/natural-voice-v3-b'+b+r'-r[0-9]+',v['head_branch']) and v['path']=='.github/workflows/repair-natural-voice-v3.yml' and v['status']=='completed' and v['conclusion']=='failure',
     'only an actual failed source-matched public scoped-repair run may be imported')
 # Fixed immutable public repo endpoint and filenames; never send Actions token here.
 u='https://raw.githubusercontent.com/'+REPO+'/'+src+'/course/scoped-voice-repair.json'
 with request.build_opener(NoRedirect).open(request.Request(u,headers={'User-Agent':'v3-immutable-previous-request'}),timeout=45) as f:raw=f.read(262145)
 req(len(raw)<=262144 and hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()==p['previous_request_git_blob'] and hashlib.sha256(raw).hexdigest()==p['previous_request_sha256'],'the actual previous Git commit request does not match both pinned digests')
 before=json.loads(raw);req(before['original_run']==cfg['original_run'] and before['original_source']==cfg['original_source'] and before['batch']==b,'preceding actual request is not this branch/batch')
 m=api('runs/'+str(run)+'/artifacts?per_page=100');req(len(m['artifacts'])==m['total_count'],'partial official list')
 locks=p['artifacts'];req(set(locks)=={'cache','debug'},'both exact preimages are required')
 out.mkdir(parents=True,exist_ok=False);(out/'previous-request.json').write_bytes(raw)
 extra=p.get('strict_source_files',{})
 if extra:
  req(set(extra)=={'tools/natural_voice_batch.py','tools/strict_group_recovery.py'},'this is not the fixed public strict selector source set')
  for rel,vh in extra.items():
   u='https://raw.githubusercontent.com/'+REPO+'/'+src+'/'+rel
   with request.build_opener(NoRedirect).open(request.Request(u,headers={'User-Agent':'v3-actual-prior-selector-source'}),timeout=45) as f:source_bytes=f.read(220001)
   req(len(source_bytes)<=220000 and hashlib.sha1(b'blob '+str(len(source_bytes)).encode()+b'\0'+source_bytes).hexdigest()==vh['git_blob'] and hashlib.sha256(source_bytes).hexdigest()==vh['sha256'],'fixed prior selector source differs')
   op=out/rel;op.parent.mkdir(exist_ok=True);op.write_bytes(source_bytes)
 for kind,lock in locks.items():
  req(lock['name']=='natural-voice-v3-repair-'+kind,'different scoped artifact class')
  chosen=[a for a in m['artifacts'] if a['id']==lock['id']];req(len(chosen)==1,'missing exact official artifact id')
  row=chosen[0];wr=row.get('workflow_run',{})
  req(wr.get('id')==run and wr.get('head_sha')==src and wr.get('repository_id')==wr.get('head_repository_id')==1519813437,'artifact belongs to another source')
  fetch_one(row,lock,out/(kind+'.zip'))
 (out/'artifacts.json').write_text(json.dumps(m,ensure_ascii=False)+'\n',encoding='utf8')
 print(json.dumps({'batch':b,'preimage_run':run,'preimage_sha':src,'downloaded':{k:i['id'] for k,i in locks.items()},'previous_request_git_blob':p['previous_request_git_blob']}))
def main():
 a=argparse.ArgumentParser();a.add_argument('--request',type=Path,required=True);a.add_argument('--out',type=Path,required=True);p=a.parse_args();download(json.loads(p.request.read_text()),p.out)
if __name__=='__main__':main()
