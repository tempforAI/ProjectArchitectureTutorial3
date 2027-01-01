"""Restore a failed *scoped repair*, preserving multiple historical takes and
alignment versions. Does not promote any result to accepted media. No network
in this module. The downloader must fetch both exact official ZIPs and the
scoped-voice-repair.json at the pinned prior GitHub commit, without redirects
that forward credentials, and validate its Git object id against the request.
"""
from __future__ import annotations
import argparse,hashlib,io,json,re,stat,zipfile
from pathlib import Path,PurePosixPath
import numpy as np
from natural_voice_batch import IDS,digest
from paragraph_recovery import key,aspcm
from adaptive_cadence import POLICY
from natural_voice_provider import reduce_excess_quiet
from continuous_voice import group_plan,cue_rows,raw_pairs
from restore_production_cache import PARENT_RUN,PARENT_SHA,REPO_ID,HEX,h,need,alignrec,candidate
VOICE='974a4c7f5191d409108d41b6c4889fa3b0513ab7a636898ea6dc34426f514f25'
ERP_SELECTED={
 (2,3,4,5):('c5191d7540f93b0e916b9251eb23a9f89726de81aa5a5e102f6d768a1a5cd26c','d365118a617cb9859441b5ff4211b21cb52f9d292b294e2cf20d13101183d415'),
 (6,7,8,9):('dddd126ecd6bef1a5ed3da9fcbf4ee04f151f413c338a1565fae0cc0cba6421e','8e48db99b16cf6a25f76a341c9b82939950acabc3f97dc9d781218435be62e97')}
def gitblob(b):return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
def exactpairs(b):
 def norm(s):
    s=s.translate(str.maketrans('','','“”‘’「」『』'));s=re.sub(r'(?<![A-Za-z])SOAP(?![A-Za-z])','S O A P',s)
    return re.sub(r'(?<![A-Za-z])Redis(?![A-Za-z])','R E D I S',s)
 return [(c,norm(t)) for c,t in raw_pairs(b)]
def join(g):
 p=[r['speech'].strip() for r in g]
 return ''.join(s if j==len(p)-1 or re.search(r'[，。！？；：,.!?;:…][”’」』]*$',s) else s+'。' for j,s in enumerate(p))
class HistoricalCourseMap(dict):
 """Stable source group + alternate immutable cue/word versions."""
 def __init__(self):super().__init__();self.contexts={};self.versions={}
 def get_version(self,lid,ids,sha=None,cue_sha=None):
  vv=self.versions.get((lid,ids),[]);m=[q for q in vv if (sha is None or q[0]['capture_text_sha256']==sha) and (cue_sha is None or q[2]==cue_sha)]
  need(m and len({(q[1],q[2]) for q in m})==1,'unknown or ambiguous text/caption version');return m[0]
def maps(course,lids,approved_erp=False,speech_overrides=()):
 b=course.read_bytes();need(gitblob(b)=='eacdab96ae2583a4872f309f9b49fe6729fe13d7','wrong original public lesson text')
 ret=HistoricalCourseMap();cand={}
 for l in json.loads(b):
  lid=l['id']
  if lid not in lids:continue
  rows=cue_rows(l,exactpairs);versions=[rows];v=[x for x in speech_overrides if x['lesson']==lid]
  if v:
   copyrows=[dict(q) for q in rows];seen={}
   for o in v:
    ix=o['cue'];need(type(ix)is int and 1<=ix<=len(rows) and ix not in seen and rows[ix-1]['caption']==o['caption'] and rows[ix-1]['speech']==o['old_speech'] and isinstance(o['new_speech'],str) and 0<len(o['new_speech'].strip())<=512,'unverified original or duplicated historical pronunciation override')
    seen[ix]=True;copyrows[ix-1]['speech']=o['new_speech']
   versions.append(copyrows)
  for vv in versions:
   original=group_plan(vv);plans=[original]
   if approved_erp and lid=='ch02-05-soa-esb':
    need([[r['cue'] for r in gg] for gg in original[:2]]==[list(range(1,6)),list(range(6,11))],'unexpected ERP source layout')
    plans.append([[vv[0]],vv[1:5],vv[5:9],[vv[9]]]+original[2:])
   for plan in plans:
    for n,g in enumerate(plan):
     text=join(g);th=h(text.encode());ids=tuple(r['cue'] for r in g);ctx={'id':lid,'group':n,'cues':list(ids),'scene':g[0]['scene'],'capture_text_sha256':th}
     cue_src=key([{'cue':r['cue'],'text':r['speech'],'caption':r['caption']} for r in g]);rr=(ctx,text,cue_src);k=(lid,ids)
     if k not in ret:ret[k]=rr
     if rr not in ret.versions.setdefault(k,[]):ret.versions[k].append(rr)
     if ctx not in ret.contexts.setdefault(k,[]):ret.contexts[k].append(ctx)
     for seed in (20270101,20270102):cand[key([VOICE,text,{**ctx,'seed':seed}])]=(lid,ids,None,seed)
 return ret,cand
def pinned_plan(request,prior_bytes,official,paths):
 p=request.get('resume_from',{});batch=request['batch']
 need(request['original_run']==PARENT_RUN and request['original_source']==PARENT_SHA and re.fullmatch('[0-9]{2}',batch) and 0<=int(batch)<=20,'wrong origin/batch')
 need(type(p.get('run_id'))==int and p['run_id']!=PARENT_RUN and re.fullmatch('[0-9a-f]{40}',p.get('source_sha','')) and p['source_sha']!=PARENT_SHA and p['batch']==batch and p['voice_identity']==VOICE,'no exact preceding repair identity')
 need(gitblob(prior_bytes)==p['previous_request_git_blob'] and h(prior_bytes)==p['previous_request_sha256'],'prior scoped request bytes differ from fixed Git object')
 prev=json.loads(prior_bytes);need(prev['batch']==batch and prev['original_run']==PARENT_RUN and prev['original_source']==PARENT_SHA,'previous request was not for this production lineage')
 locks=p['artifacts'];need(set(locks)==set(paths)=={'cache','debug'},'need exact prior cache and diagnostic ZIP')
 seen=[];records={}
 for kind,path in paths.items():
  lock=locks[kind];name='natural-voice-v3-repair-'+kind
  rows=[m for m in official if m['id']==lock['id']];need(len(rows)==1,'original official artifact id missing or ambiguous')
  o=rows[0];w=o.get('workflow_run',{})
  need(o['name']==lock['name']==name and not o['expired'] and w.get('id')==p['run_id'] and w.get('head_sha')==p['source_sha'] and w.get('repository_id')==w.get('head_repository_id')==REPO_ID,'wrong prior repair artifact/project/source')
  need(path.is_file() and not path.is_symlink() and path.stat().st_size==o['size_in_bytes']==lock['bytes'] and 'sha256:'+digest(path)==o['digest']==lock['digest'],'prior official archive bytes or hash differ')
  need(o['id'] not in seen,'duplicate official artifact');seen.append(o['id']);records[kind]=o
 # Hashes constructed from the actual immutable original and repair alignment modules.
 aln=p.get('verified_alignment_locks',[]);need(aln and len(set(aln))==len(aln) and all(re.fullmatch(HEX,s) for s in aln),'missing pinned historical alignment fingerprints')
 return p,prev,records,set(aln)
def allowed_variants(prev,lids,groups,cand):
 old=list(prev.get('known_prior_variants',[]))+list(prev.get('variants',[]));out={}
 for v in old:
  lid=v['lesson'];ids=tuple(v['cues']);vs=v['settings_sha256'];k=(lid,ids,vs)
  need(lid in lids and (lid,ids) in groups and re.fullmatch(HEX,vs) and re.fullmatch(HEX,v['prior_pcm_sha256']) and v['seed'] in (20270101,20270102,20270103) and isinstance(v.get('reason'),str) and bool(v['reason']),'invalid recorded historical variant')
  ctx,text,_=groups.get_version(lid,ids,sha=v['text_sha256']);need(ctx['capture_text_sha256']==v['text_sha256'] and (k not in out or out[k]==v),'variant text/duplicate differs');out[k]=v
  for cc in groups.contexts[lid,ids]:
   if cc['capture_text_sha256']!=v['text_sha256']:continue
   ck=key([VOICE,text,{**cc,'seed':v['seed'],'recovery_variant':vs}]);cand[ck]=(lid,ids,vs,v['seed'])
 return out
def unpack_raw(b,name,lid,groups,permitted):
 with zipfile.ZipFile(io.BytesIO(b)) as z:
  fs=z.infolist();need(sorted(p.filename for p in fs)==['meta.npy','pcm.npy'] and sum(p.file_size for p in fs)<50_000_000,'bad nested raw members')
 with np.load(io.BytesIO(b),allow_pickle=False) as z:
  m=json.loads(str(z['meta']));i=m['identity'];x=z['pcm'];ids=tuple(i['cues']);v=i['variant'];sig=None if v is None else v.get('settings_sha256')
  need((lid,ids) in groups,'raw cue range not in original group plan');ctx,text,_=groups.get_version(lid,ids,sha=i['text_sha256'])
  need(m['key']==name.split('.')[0]==key(i) and i['schema']=='raw-paragraph-pcm/1' and i['lesson']==lid and i['voice_lock']==VOICE and i['text_sha256']==ctx['capture_text_sha256'] and i['scene']==ctx['scene'],'raw not bound to exact voice/original group')
  controls=i['generation_controls'];need(set(controls)=={'seed'},'unrecognized provider controls')
  if v is None:need(controls['seed'] in (20270101,20270102),'unscoped alternative seed')
  else:
   a=permitted.get((lid,ids,sig));need(a and v=={'settings_sha256':sig,'prior_pcm_sha256':a['prior_pcm_sha256']} and controls['seed']==a['seed'] and m['pcm_sha256']!=v['prior_pcm_sha256'],'raw variant was not explicitly selected in pinned prior request')
  need(m['rate']==24000 and x.dtype==np.dtype('<i2') and x.ndim==1 and len(x)==m['samples'] and len(x)>7200 and h(x.tobytes())==m['pcm_sha256'],'corrupt original raw waveform')
  y,_=reduce_excess_quiet(x.astype(np.float32)/32768,24000)
  raw=m['pcm_sha256'];edited=h(aspcm(y,24000).tobytes())
  if lid=='ch02-05-soa-esb' and ids in ERP_SELECTED:
   need(v is None and controls['seed']==20270101 and (raw,edited)==ERP_SELECTED[ids],'regenerated or substituted audio in user-selected ERP excerpt')
  return (lid,ids,sig),dict(raw=raw,edited=edited,seed=controls['seed'],key=m['key'],samples=len(x))
def restore(paths,official,request,prior_bytes,course,out,strict_source_dir=None):
 spec,prev,mi,alocks=pinned_plan(request,prior_bytes,official,paths);batch=request['batch'];lids=IDS[int(batch)*2:int(batch)*2+2]
 approved=prev.get('approved_erp_excerpt',{})
 include_erp=(isinstance(approved,dict) and approved.get('artifact_id')==18427716021 and approved.get('wav_sha256')=='4adb084d02f0e317984048ad7620104fb215ae3bf91323a32de8f732e39530da')
 groups,cmap=maps(course,lids,approved_erp=include_erp,speech_overrides=prev.get('speech_overrides',[]))
 from strict_archive_variants import prepare,check_actual
 history=prepare(paths['cache'],request,prev,groups,cmap,strict_source_dir)
 historical={**prev,'known_prior_variants':[*prev.get('known_prior_variants',[]),*history['variants']]}
 valid=allowed_variants(historical,lids,groups,cmap)
 need(not out.exists(),'fresh restore required');out.mkdir(parents=True,mode=0o700)
 raws={};choices={};alns={};takes={};restored={};selected=set()
 for kind,archive in paths.items():
  kept=0
  with zipfile.ZipFile(archive) as z:
   infos=z.infolist();need(len(infos)<5000 and sum(i.file_size for i in infos)<4_000_000_000,'oversized archive')
   for i in infos:
    p=PurePosixPath(i.filename);parts=p.parts;need(not p.is_absolute() and '..' not in parts and '\\' not in i.filename and chr(0) not in i.filename,'unsafe member')
    if i.is_dir():continue
    need(stat.S_IFMT(i.external_attr>>16) in (0,stat.S_IFREG),'non-regular member')
    if kind=='cache':
     need(len(parts)==2 and parts[0] in lids,'foreign lesson bank item');lid,name=parts;dest=out/'paragraph-cache'/lid/name
    else:
     if len(parts)<2 or parts[-2]!='candidate-take-cache':continue
     name=parts[-1];need(re.fullmatch(HEX+r'\.npz',name),'unknown candidate file');dest=out/'candidate-take-cache'/name
    need(dest not in selected and 0<i.file_size<100_000_000,'oversized/duplicate member');selected.add(dest);b=z.read(i)
    if kind=='cache' and (lid,name) in history['incomplete_choice_names']:
     dest=out/'quarantine-incomplete-selector'/lid/name;dest.parent.mkdir(parents=True,exist_ok=True)
     with dest.open('xb') as f:f.write(b)
     continue
    if kind=='debug':
     candidate(b,name);ck=name.split('.')[0];need(ck in cmap,'candidate does not belong to this actual text, group, voice and permitted seed')
     with np.load(io.BytesIO(b),allow_pickle=False) as q:takes[ck]=h(aspcm(q['samples'],int(q['rate'])).tobytes())
    elif re.fullmatch(HEX+r'\.raw\.npz',name):
     k,v=unpack_raw(b,name,lid,groups,valid);need(k not in raws,'duplicate raw for same controls');raws[k]=v
    elif re.fullmatch(HEX+r'\.alignment\.json',name):
     ar=alignrec(b,name,lid);i2=json.loads(b)['identity'];ids=tuple(ar['cue_ids']);need((lid,ids) in groups and groups.get_version(lid,ids,cue_sha=i2['cue_source_sha256']) and i2['alignment_lock'] in alocks,'unrecognized historical alignment/source')
     k=(lid,ids,i2['alignment_lock'],i2['actual_edited_pcm_sha256']);need(k not in alns,'duplicate alignment for exact PCM/algorithm');alns[k]=name
    elif re.fullmatch('choice-'+HEX+r'\.json',name):
     c=json.loads(b);ids=tuple(c['cue_ids']);sig=c.get('repair_variant');need((lid,ids) in groups,'foreign choice cue range');ctx=groups.get_version(lid,ids,sha=c['text_sha256'])[0]
     ident={'voice_identity':VOICE,'text_sha256':ctx['capture_text_sha256'],'cues':list(ids),'policy':POLICY}
     if sig is not None:
      a=valid.get((lid,ids,sig));need(a and c['selected_seed']==a['seed'] and (c.get('repair_reason')==a['reason'] or ((lid,ids,sig) in history['auto_keys'] and c.get('reason')==a['reason'])),'choice is not an authorized published repair');ident['repair_variant']=sig
     else:need(c['selected_seed'] in (20270101,20270102),'unscoped choice seed')
     cans=c.get('candidates',[]);need(len(cans) in (1,2) and len({z['seed'] for z in cans})==len(cans) and
       c['policy']==POLICY and c['group'] in [cc['group'] for cc in groups.contexts[lid,ids]] and c['text_sha256']==ctx['capture_text_sha256'] and c['schema']=='actual-cadence-selection/1' and c['human_listened'] is False and
       name=='choice-'+key(ident)+'.json' and any(z['seed']==c['selected_seed'] and z['raw_pcm16_sha256']==c['selected_raw_pcm16_sha256'] for z in cans),'bad actual selected take')
     k=(lid,ids,sig);need(k not in choices,'duplicate choice control');choices[k]=c
    else:raise ValueError('unknown original checkpoint '+name)
    dest.parent.mkdir(parents=True,exist_ok=True)
    with dest.open('xb') as f:f.write(b)
    kept+=1
  restored[kind]=kept
 for k,r in raws.items():
  need(k in choices and (choices[k]['selected_seed'],choices[k]['selected_raw_pcm16_sha256'])==(r['seed'],r['raw']),'choice/raw mismatch')
  lid,ids,sig=k
  if sig is not None:
   prior=valid[k]['prior_pcm_sha256']
   need(any(ok[0]==lid and ok[1]==ids and old['raw']==prior for ok,old in raws.items()) or any(cmap[q][0]==lid and cmap[q][1]==ids and amt==prior for q,amt in takes.items()),'archived superseded preimage lost')
 for lid,ids,lock,d in alns:need(any(k[0]==lid and k[1]==ids and r['edited']==d for k,r in raws.items()),'alignment has no matching preserved edited PCM')
 for ck,d in takes.items():
  lid,ids,vs,seed=cmap[ck]
  if (lid,ids,vs) in choices:
   p=next((z for z in choices[lid,ids,vs]['candidates'] if z['seed']==seed),None)
   if p is not None:need(d==p['raw_pcm16_sha256'],'cached candidate differs from actual choice PCM')
 # Never silently forget a successful historical variant and thereby select the
 # old rejected audio. Future requests may supersede it only by naming *that*
 # latest actual prior PCM. Completed media reuse is handled separately.
 verified_automatic=check_actual(history,raws,choices,takes,cmap,alns,groups,paths['debug'],out)
 active={(v['lesson'],tuple(v['cues'])):v for v in request.get('variants',[])}
 reqprev={(v['lesson'],tuple(v['cues'])):v for v in prev.get('variants',[])}
 for k,v in reqprev.items():
  raw=raws.get((*k,v['settings_sha256']))
  if raw is not None:
   n=active.get(k);need(n is not None and (n==v or n.get('prior_pcm_sha256')==raw['raw']),'next request drops or wrongly supersedes a prior real variant')
 evidence={'schema':'v3-official-scoped-repair-restore/2','batch':batch,'source_run':PARENT_RUN,'source_sha':PARENT_SHA,'preimage_run':spec['run_id'],'preimage_sha':spec['source_sha'],
     'previous_request_git_blob':spec['previous_request_git_blob'],'artifacts':{k:{'id':m['id'],'bytes':m['size_in_bytes'],'digest':m['digest'],'restored':restored[k]} for k,m in mi.items()},
     'voice_identity':VOICE,'automatic_selections':verified_automatic,'quarantined_unmaterialized_choices':[list(v) for v in sorted(history['incomplete_choice_names'])],'counts':{'raw':len(raws),'choices':len(choices),'acoustic_alignments':len(alns),'candidate_takes':len(takes)},
     'per_lesson':{lid:{'raw_versions':[{'ids':list(k[1]),'variant':k[2],**v} for k,v in raws.items() if k[0]==lid],
                        'known_alignment_locks':sorted({k[2] for k in alns if k[0]==lid}),
                        'raw_without_alignment':[{'ids':list(k[1]),'variant':k[2],'raw':v['raw']} for k,v in raws.items() if k[0]==lid and not any(a[0]==lid and a[1]==k[1] and a[3]==v['edited'] for a in alns)]} for lid in lids},
     'new_tts_calls':0,'scope':'Exact cache only; not a final media or pronunciation acceptance.'}
 (out/'cache-restore.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2)+'\n');return evidence
def main():
 p=argparse.ArgumentParser(description=__doc__)
 for k in ('cache','debug','official-metadata','request','previous-request','course','out'):p.add_argument('--'+k,type=Path,required=True)
 p.add_argument('--strict-source-dir',type=Path)
 a=p.parse_args();s=restore({'cache':a.cache,'debug':a.debug},json.loads(a.official_metadata.read_text())['artifacts'],json.loads(a.request.read_text()),a.previous_request.read_bytes(),a.course,a.out,a.strict_source_dir or a.previous_request.parent)
 print(json.dumps({k:s[k] for k in ('source_run','source_sha','preimage_run','preimage_sha','batch','counts','new_tts_calls')}))
if __name__=='__main__':main()
