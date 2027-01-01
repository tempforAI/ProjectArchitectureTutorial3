"""Three actual same-context A/Bs. Deliberately not a public course publisher.
A is original PCM, B differs only in the spoken spelling PostgreSQL -> Postgres.
No term alias or expected transcript is supplied to either recognizer.
"""
import argparse,hashlib,io,json,re,stat,wave,zipfile
from pathlib import Path,PurePosixPath
import numpy as np
from natural_voice_provider import create,reduce_excess_quiet,EXPECTED,PAUSE_POLICY
from continuous_voice import cue_rows,group_plan,ParaformerAnchorAligner
from resegment_alignment import with_strict_segmented_retry
from paragraph_recovery import key,aspcm
from adaptive_cadence import units,POLICY
from restore_repair_cache import VOICE,gitblob,exactpairs,join
from restore_production_cache import h,need,REPO_ID,digest
from strict_group_recovery import ProvisionalRecognizer
from download_locked_voice_artifacts import api,fetch_one
L='ch04-04-mysql-postgresql'; RUN=53208624582; SHA='acb8ebc7c2a280b166eb9c1cd5c49c002c71a582'
ART={'id':18428859584,'name':'natural-voice-v3-repair-cache','bytes':23743445,'digest':'sha256:553221a3f8fd6091e8130992e1ed3ca139804f4ef1343b4bad41c05cf299e590'}
GROUPS={14:([13,14,15,16,17],'59f166b1fe66b00ec65b48c3efc0b26d86a0231965292c0ccb983ae213139671'),24:([23,24,25,26],'fe983684cc37712fd16f5eae48dbc8f1803fbb639c7d1b5819285efbbdaefdf0'),44:([44,45,46],'9cd281887c1c5b76745adce86b676b233c73211292433dbaa467f813b259dbd8')}
def writej(f,v):f.parent.mkdir(parents=True,exist_ok=True);f.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
def dumpwav(f,y):
 x=aspcm(y,24000)
 with wave.open(str(f),'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(24000);w.writeframes(x.tobytes())
def verified_meta(m):
 a=[v for v in m if v['id']==ART['id']];need(len(a)==1,'missing actual prior official cache');v=a[0];g=v['workflow_run']
 need(g['id']==RUN and g['head_sha']==SHA and g['repository_id']==g['head_repository_id']==REPO_ID and v['name']==ART['name'] and v['size_in_bytes']==ART['bytes'] and v['digest']==ART['digest'] and not v['expired'],'different source or official archive');return v
def dl(out):
 out.mkdir(parents=True,exist_ok=False);q=api('runs/'+str(RUN)+'/artifacts?per_page=100');v=verified_meta(q['artifacts']);writej(out/'metadata.json',q);fetch_one(v,ART,out/'cache.zip')
def materials(root,cache,metadata):
 verified_meta(metadata);need(not cache.is_symlink() and cache.stat().st_size==ART['bytes'] and 'sha256:'+digest(cache)==ART['digest'],'source bytes differ')
 f=root/'course/lessons.json';need(gitblob(f.read_bytes())=='eacdab96ae2583a4872f309f9b49fe6729fe13d7','frozen original transcript changed')
 les=next(l for l in json.loads(f.read_bytes()) if l['id']==L);rows=cue_rows(les,exactpairs);plan=group_plan(rows);res=[]
 with zipfile.ZipFile(cache) as z:
  for cue,(ids,pin) in GROUPS.items():
   gi,g=next((i,gr) for i,gr in enumerate(plan) if [r['cue'] for r in gr]==ids)
   old=join(g);newg=[dict(x) for x in g];target=next(x for x in newg if x['cue']==cue)
   need(target['speech'].count('PostgreSQL')==1 and old.count('PostgreSQL')==1,'wrong narrow source or target cue')
   target['speech']=target['speech'].replace('PostgreSQL','Postgres');new=join(newg)
   need(new==old.replace('PostgreSQL','Postgres') and [x['caption'] for x in g]==[x['caption'] for x in newg],'not an exact source-to-one-spoken-name-only edit')
   rid={'schema':'raw-paragraph-pcm/1','lesson':L,'cues':ids,'scene':g[0]['scene'],'voice_lock':VOICE,'text_sha256':h(old.encode()),'generation_controls':{'seed':20270101},'variant':None}
   ent=z.getinfo(L+'/'+key(rid)+'.raw.npz');need(stat.S_IFMT(ent.external_attr>>16) in (0,stat.S_IFREG) and 0<ent.file_size<12_000_000,'bad raw member')
   with np.load(io.BytesIO(z.read(ent)),allow_pickle=False) as bank:
    info=json.loads(str(bank['meta']));pcm=bank['pcm'].copy()
    need(info['key']==key(rid) and info['identity']==rid and info['rate']==24000 and info['samples']==len(pcm) and pcm.dtype==np.dtype('<i2') and pcm.ndim==1 and h(pcm.tobytes())==pin==info['pcm_sha256'],'wrong true first-take PCM')
   res.append((cue,gi,g,newg,old,new,pcm))
 return res
def compare(root,locked,model,out):
 ms=materials(root,locked/'cache.zip',json.loads((locked/'metadata.json').read_bytes())['artifacts'])
 cfg=json.loads((root/'course/natural-voice-request.json').read_text());voice,mid,speaker,mdir,_=create(root,cfg,model)
 actual=with_strict_segmented_retry(ParaformerAnchorAligner(mdir,threads=2));sm=ProvisionalRecognizer(model/'sherpa-onnx-paraformer-zh-small-2024-03-09');out.mkdir(parents=True,exist_ok=False)
 manifest={'schema':'actual-db-name-comparison/1','model':EXPECTED,'pause':PAUSE_POLICY,'archive':ART,'run':RUN,'source_sha':SHA,'published_media_changed':False,'does_not_prove_human_listening':True,'items':[]}
 try:
  for cue,gi,g,ng,old,new,base in ms:
   pair=[]
   for label,rows,text in [('A-full-spoken-name',g,old),('B-spoken-short-name',ng,new)]:
    path=out/str(cue)/label;path.mkdir(parents=True);context={'id':L,'group':gi,'scene':rows[0]['scene'],'cues':[r['cue'] for r in rows],'capture_text_sha256':h(text.encode()),'seed':20270101}
    x,fs=(base.astype(np.float32)/32768,24000) if label.startswith('A') else voice(text,context);need(fs==24000,'wrong sample rate');y,pa=reduce_excess_quiet(x,fs)
    dumpwav(path/'raw.wav',x);dumpwav(path/'entire-context.wav',y);q={'label':label,'target_cue':cue,'original_group':gi,'cues':context['cues'],'actual_inputs':rows,'text':text,'text_sha256':context['capture_text_sha256'],'raw_pcm16_sha256':h(aspcm(x,fs).tobytes()),'edited_pcm16_sha256':h(aspcm(y,fs).tobytes()),'seconds':len(y)/fs,'units_per_second':units(text)/(len(y)/fs),'pause':pa,'human_listened':False,'no_tts_change_to_A':label.startswith('A')}
    whole=actual.observe(y,fs);q['unprompted_complete_paraformer']=''.join(whole[0]);q['unprompted_complete_small']=sm.observe(y,fs)
    try:
     cuts,ev=actual.align(y,fs,rows);need(len(cuts)==len(rows),'not all real cuts');nth=next(i for i,r in enumerate(rows) if r['cue']==cue);lo=cuts[nth];hi=cuts[nth+1] if nth+1<len(cuts) else len(y)
     dumpwav(path/'target-cue.wav',y[lo:hi]);q.update(alignment_passed=True,actual_cuts=cuts,word_clock=ev,provisional_full_content_screen=sm.screen(y,fs,rows,cuts,ev),
       target_cue_big=''.join(e['token'].replace('@@','') for e in ev['token_timestamps'] if max(0,lo/fs-.065)<=e['onset']<hi/fs-.027),target_cue_small=sm.observe(y[lo:hi],fs))
    except ValueError as err:q.update(alignment_passed=False,alignment_error=str(err))
    q['within_current_pace_gate']=units(text)<POLICY['minimum_units_for_retry'] or POLICY['review_min_units_per_second']<=q['units_per_second']<=POLICY['review_max_units_per_second']
    writej(path/'evidence.json',q);pair.append({k:q.get(k) for k in ['label','raw_pcm16_sha256','edited_pcm16_sha256','seconds','units_per_second','within_current_pace_gate','alignment_passed','alignment_error','target_cue_big','target_cue_small']})
   manifest['items'].append({'source_cue':cue,'actual_sides':pair});writej(out/'summary.json',manifest)
 finally:voice.close()
 need(len(manifest['items'])==3,'no complete actual comparison')
def main():
 p=argparse.ArgumentParser();p.add_argument('--download',type=Path);p.add_argument('--source-dir',type=Path);p.add_argument('--model',type=Path);p.add_argument('--out',type=Path);a=p.parse_args()
 if a.download:dl(a.download)
 else:compare(Path.cwd(),a.source_dir,a.model,a.out)
if __name__=='__main__':main()
