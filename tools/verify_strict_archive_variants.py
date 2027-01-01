"""Explicit metadata fixture from actual b16-r1 positive audio. This is not an
official r2 run. Waveforms, whole-group lexical observations and durations are
unchanged, but we deliberately relabel the original manual seed2 selection as
the deterministic automatic selector to exercise its archive schema in advance.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,io,zipfile,hashlib,copy
import numpy as np
from paragraph_recovery import key
import restore_repair_cache as rr
from strict_archive_variants import WHY,ROBUST,effective_variants
from natural_voice_provider import reduce_excess_quiet
from strict_group_recovery import ProvisionalRecognizer
from continuous_voice import cue_rows,group_plan
B=Path('/tmp/v3-full-recovery-53205759817');lid='ch05-03-idempotency';ids=(53,54,55,56)
def encoded(o):return (json.dumps(o,ensure_ascii=False,sort_keys=True)+'\n').encode()
def npz(**val):
 s=io.BytesIO();np.savez_compressed(s,**val);return s.getvalue()
def run():
 base=B/'restored16r1'/'paragraph-cache'/lid;pr=json.load(open(B/'previous-scope-16r1.json'));v=pr['variants'][0];tsha=v['text_sha256'];prior=v['prior_pcm_sha256'];old=v['settings_sha256'];seed=20270102
 sig=key({'scope':'strict actual same-voice recovery','lesson':lid,'cues':list(ids),'prior':prior,'seed':seed,'text':tsha});src=B/'r2-source'
 c=B/'lessons.json';mp,_=rr.maps(c,[lid]);ctx,text,_=mp.get_version(lid,ids,sha=tsha);oldck=key([rr.VOICE,text,{**ctx,'seed':seed,'recovery_variant':old}]);newck=key([rr.VOICE,text,{**ctx,'seed':seed}])
 source=json.load(open(c));gg=next(q for l in source if l['id']==lid for q in group_plan(cue_rows(l,rr.exactpairs)) if tuple(x['cue'] for x in q)==ids)
 sources={n:{'git_blob':rr.gitblob((src/n).read_bytes()),'sha256':rr.digest(src/n)} for n in ['tools/natural_voice_batch.py','tools/strict_group_recovery.py']}
 with TemporaryDirectory() as td:
  td=Path(td);paths={k:td/(k+'.zip') for k in ('cache','debug')};mraw=None;mt=None;receipt=None;candidate=False
  with zipfile.ZipFile(B/'16r1-natural-voice-v3-repair-cache.zip') as orig,zipfile.ZipFile(paths['cache'],'w',compression=zipfile.ZIP_DEFLATED) as z:
   for mem in orig.infolist():
    if mem.is_dir():continue
    n=mem.filename;b=orig.read(mem)
    if n.startswith(lid+'/') and n.endswith('.raw.npz'):
     with np.load(io.BytesIO(b),allow_pickle=False) as d:
      info=json.loads(str(d['meta']));i=info['identity']
      if tuple(i['cues'])==ids and (i['variant'] or {}).get('settings_sha256')==old:
       mraw=d['pcm'].copy();i['variant']['settings_sha256']=sig;info['key']=key(i);n=lid+'/'+info['key']+'.raw.npz';b=npz(meta=np.array(json.dumps(info)),pcm=mraw)
    if n.startswith(lid+'/choice-'):
     cs=json.loads(b)
     if cs.get('repair_variant')==old:
      cs['repair_variant']=sig;cs.pop('repair_reason');cs['reason']=WHY;mt=cs
      ck=key({'voice_identity':rr.VOICE,'text_sha256':tsha,'cues':list(ids),'policy':cs['policy'],'repair_variant':sig});n=lid+'/choice-'+ck+'.json';b=encoded(cs)
    z.writestr(n,b)
  assert mt and mraw is not None;raw=rr.h(mraw.tobytes());assert raw==mt['selected_raw_pcm16_sha256'];y,_=reduce_excess_quiet(mraw.astype(np.float32)/32768,24000)
  ar=next(q for f in base.glob('*.alignment.json') if (q:=json.load(open(f)))['identity']['actual_edited_pcm_sha256']==rr.h(rr.aspcm(y,24000).tobytes()) and tuple(q['identity']['cues'])==ids)
  ee=ar['evidence'];small=ProvisionalRecognizer('/tmp/speech-prosody-repro/models/sherpa-onnx-paraformer-zh-small-2024-03-09')
  real=small.screen(y,24000,gg,ee['cuts'],ee['receipt']);assert real['high_priority_flags']==0
  trial={'seed':seed,'raw_pcm16_sha256':raw,'edited_pcm16_sha256':ar['identity']['actual_edited_pcm_sha256'],'units_per_second':mt['candidates'][0]['units_per_second'],'accepted':True,'source':'fresh actual proof in schema fixture only','screen':real}
  tr={'group':ctx['group'],'cue_ids':list(ids),'selected_seed':seed,'selected_raw_pcm16_sha256':raw,'trials':[trial],'human_listened':False}
  with zipfile.ZipFile(B/'16r1-natural-voice-v3-repair-debug.zip') as orig,zipfile.ZipFile(paths['debug'],'w',compression=zipfile.ZIP_DEFLATED) as z:
   for ent in orig.infolist():
    n=ent.filename
    if ent.is_dir() or '/candidate-take-cache/' not in n:continue
    b=orig.read(ent)
    if n.endswith(oldck+'.npz'):
     with np.load(io.BytesIO(b),allow_pickle=False) as d: dd={k:d[k] for k in d.files}
     dd['key']=np.array(newck);b=npz(**dd);n=n.replace(oldck,newck);candidate=True
    z.writestr(n,b)
   z.writestr('fixture/'+lid+'.speech.json',encoded({'id':lid,'strict_group_recovery':[tr]}))
  assert candidate
  previous=encoded({**pr,'variants':[]});run=29999999888;sha='b'*40;meta=[];locks={}
  for j,(k,p) in enumerate(paths.items()):
   name='natural-voice-v3-repair-'+k;d='sha256:'+rr.digest(p);ln=p.stat().st_size
   meta.append({'id':810+j,'name':name,'digest':d,'size_in_bytes':ln,'expired':False,'workflow_run':{'id':run,'head_sha':sha,'repository_id':rr.REPO_ID,'head_repository_id':rr.REPO_ID}})
   locks[k]={'id':810+j,'name':name,'digest':d,'bytes':ln}
  request={**pr,'variants':[],'resume_from':{'run_id':run,'source_sha':sha,'batch':'16','voice_identity':rr.VOICE,'artifacts':locks,'previous_request_git_blob':rr.gitblob(previous),'previous_request_sha256':rr.h(previous),'verified_alignment_locks':['7595641804bcb5dad4d9985714e39a9fe9c51ea1854df9c2e55b3ae556b0c558','e9da167a421c0c118a149a07208aafaa77531c2762079ba2c66919ee2ec7dd25',ROBUST],'strict_source_files':sources}}
  kept=rr.restore(paths,meta,request,previous,c,td/'restore',src);a=kept['automatic_selections'];assert len(a)==1 and a[0]['actual_selected_raw_pcm_sha256']==raw and a[0]['archived_complete_strict_screen']['high']==0 and a[0]['existing_word_measurements'] and a[0]['must_measure_again_before_final_media']
  assert not effective_variants(request,kept,lid)
  assert effective_variants({**request,'resume_verified_automatic_candidates':True},kept,lid)[ids]['seed']==seed
  newtarget={**a[0]['variant'],'settings_sha256':'c'*64,'prior_pcm_sha256':raw,'seed':20270103}
  assert effective_variants({**request,'variants':[newtarget],'resume_verified_automatic_candidates':True},kept,lid)[ids]==newtarget
  # Partial lessons may not have made it to full lesson's speech.json.
  # Verified identical raw and word-clock still do NOT become a past content pass.
  zz=td/'no-prior-screen.zip'
  with zipfile.ZipFile(paths['debug']) as srcz,zipfile.ZipFile(zz,'w',compression=zipfile.ZIP_DEFLATED) as target:
   for obj in srcz.infolist():
    if obj.filename.endswith('.npz'):target.writestr(obj.filename,srcz.read(obj))
  newreq=copy.deepcopy(request);newmeta=copy.deepcopy(meta);newreq['resume_from']['artifacts']['debug'].update(bytes=zz.stat().st_size,digest='sha256:'+rr.digest(zz))
  newmeta[1].update(size_in_bytes=zz.stat().st_size,digest='sha256:'+rr.digest(zz))
  without=rr.restore({**paths,'debug':zz},newmeta,newreq,previous,c,td/'no-screen',src)['automatic_selections'][0]
  assert without['missing_original_screen'] and without['archived_complete_strict_screen'] is None and without['must_measure_again_before_final_media']
  n=copy.deepcopy(request);n['resume_from']['strict_source_files']['tools/strict_group_recovery.py']['git_blob']='0'*40
  try:rr.restore(paths,meta,n,previous,c,td/'bad',src)
  except ValueError:pass
  else:raise AssertionError('changed selector source accepted')
  print(json.dumps({'schema_fixture_not_official_r2':True,'sample_real_prior_run':53208676854,'original_physical_raw':raw,'verified_exact_candidate_and_prior':True,'actual_independent_small_highs':real['high_priority_flags'],'actual_observed_cuts':ee['cuts'],'physically_checked_edited_pace':a[0]['actual_units_per_seconds'],'verified_retained_counts':kept['counts'],'must_remeasure_in_new_workflow':True,'tampered_source_rejected':True}))
if __name__=='__main__':run()
