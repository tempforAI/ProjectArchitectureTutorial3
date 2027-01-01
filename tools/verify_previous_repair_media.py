"""Exercise actual GitHub scoped zip and metadata; no TTS, no renderer and no new recognition."""
from pathlib import Path
import copy,json,tempfile
from restore_voice_partial_media import restore,previous_media_proof
B=Path('/tmp/v3-full-recovery-53205759817');lid='ch05-03-idempotency';dst='ch05-04-distributed-transactions'
def go():
 req=json.load(open(B/'b16-r2-ready-request.json'));meta=json.load(open(B/'artifacts16r1.json'))['artifacts'];prev=(B/'previous-scope-16r1.json').read_bytes();debug=B/'16r1-natural-voice-v3-repair-debug.zip';root=B/'media-fixture'
 with tempfile.TemporaryDirectory() as d:
  p=Path(d);r=restore(root,debug,meta,'16',p,req,prev);assert set(r['accepted'])=={lid} and dst in r['skipped'] and r['artifact_source']=='484025839a9cb11f6676f47a46b2e9d8fe6dc569'
  proof=previous_media_proof(p,lid,req);assert proof['from_artifact']==18429294781 and proof['materialized_variants'][0]['seed']==20270102 and proof['materialized_variants'][0]['actual_selected_raw_sha256']=='a9c43927e235d912cebabe44f091b17b224a891afee7fd02c459c9c38a0d643f'
  files=r['accepted'][lid]['files'];assert len(files)==8 and files[lid+'.mp4']['sha256']=='fb289482ff62f3feb046bd0d1cbef3067f9c84a8369a7fe1c4cc255ae13a3456'
  neg=0
  def reject(fn):
    nonlocal neg
    try:fn()
    except (KeyError,ValueError):neg+=1;return
    raise AssertionError('unexpected pass of changed source, content or file')
  req2=copy.deepcopy(req);req2['variants'][0]['settings_sha256']='a'*64;reject(lambda:previous_media_proof(p,lid,req2))
  req3=copy.deepcopy(req);req3['resume_from']['source_sha']='a'*40;reject(lambda:previous_media_proof(p,lid,req3))
  reject(lambda:previous_media_proof(p,dst,req));f=p/'prior-dist'/lid/(lid+'.srt');b=f.read_bytes();f.write_bytes(b[:-1]+b'!');reject(lambda:previous_media_proof(p,lid,req))
  print(json.dumps({'actual_run':r['artifact_run'],'actual_source':r['artifact_source'],'actual_debug':r['artifact_id'],'lesson':lid,'byte_identical_files':len(files),'total_bytes':sum(v['bytes'] for v in files.values()),'mp4_sha256':files[lid+'.mp4']['sha256'],'cues':r['accepted'][lid]['source_cues_verified'],'negative_mismatches_refused':neg,'new_render':False}))
if __name__=='__main__':go()
