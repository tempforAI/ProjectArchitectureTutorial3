"""Extract 8 previously measured lesson artifacts only from the exact pinned source.
New repair choices must already be present in the previous *actual speech* to
reuse the 8 files. An archive source is not automatically its synthesis source.
"""
from pathlib import Path,PurePosixPath
import argparse,json,zipfile,stat,re,shutil,tempfile,hashlib
from restore_production_cache import arcinfo,PARENT_RUN,PARENT_SHA,REPO_ID
from restore_repair_cache import gitblob,h,VOICE
from natural_voice_batch import IDS,public_names,load_course,checked_qa,validate_speech,digest,read_json,require
def lock_debug(debug,metadata,batch,request,previous):
 require(re.fullmatch('[0-9]{2}',batch) and 0<=int(batch)<21,'invalid batch')
 if request is None or not request.get('resume_from'):
    meta=arcinfo(debug,metadata,'natural-voice-v3-debug-'+batch)
    if request is not None:
        require(request['original_run']==PARENT_RUN and request['original_source']==PARENT_SHA and request['batch']==batch,'wrong original media request')
        lock=request['artifacts']['debug']; require((meta['id'],meta['name'],meta['size_in_bytes'],meta['digest'])==(lock['id'],lock['name'],lock['bytes'],lock['digest']),'original debug explicit lock differs')
    return meta,'original-production',None
 require(request['original_run']==PARENT_RUN and request['original_source']==PARENT_SHA and request['batch']==batch,'wrong repair origin or batch')
 r=request['resume_from'];require(previous is not None and gitblob(previous)==r['previous_request_git_blob'] and h(previous)==r['previous_request_sha256'],'wrong preceding official request')
 pv=json.loads(previous);require(pv['batch']==r['batch']==batch and pv['original_run']==PARENT_RUN and pv['original_source']==PARENT_SHA and r['voice_identity']==VOICE,'wrong previous repair identity')
 d=r['artifacts']['debug'];mm=[m for m in metadata if m['id']==d['id']];require(len(mm)==1,'wrong scoped debug actual ID');m=mm[0];w=m['workflow_run']
 require(not m['expired'] and m['name']==d['name']=='natural-voice-v3-repair-debug' and w['id']==r['run_id'] and w['id']!=PARENT_RUN and w['head_sha']==r['source_sha'] and w['head_sha']!=PARENT_SHA and w['repository_id']==w['head_repository_id']==REPO_ID and debug.is_file() and not debug.is_symlink() and debug.stat().st_size==m['size_in_bytes']==d['bytes'] and 'sha256:'+digest(debug)==m['digest']==d['digest'],'wrong official preceding repair run/source/bytes')
 return m,'previous-scoped-repair',pv
def selected_controls(sp,request,lid):
 want={tuple(v['cues']):v for v in request.get('variants',[]) if v['lesson']==lid}
 actual={tuple(t['cue_ids']):t for t in sp['cadence_selection']};groups={tuple(g['cues']):g for g in sp['groups']}
 if any(ids not in actual or ids not in groups or actual[ids].get('repair_variant')!=v['settings_sha256'] or actual[ids].get('selected_seed')!=v['seed'] or actual[ids].get('text_sha256')!=groups[ids]['capture_text_sha256'] or actual[ids].get('selected_raw_pcm16_sha256')==v['prior_pcm_sha256'] for ids,v in want.items()):return None
 if request.get('approved_erp_excerpt') and lid=='ch02-05-soa-esb':
    wanted=request['approved_erp_excerpt']
    if wanted.get('artifact_id')!=18427716021 or wanted.get('wav_sha256')!='4adb084d02f0e317984048ad7620104fb215ae3bf91323a32de8f732e39530da':raise ValueError('unrecognized ERP preimage')
    for ids in [(2,3,4,5),(6,7,8,9)]:
        ee=groups.get(ids,{}).get('human_selected_erp_archive_replay',{})
        if ee.get('official_artifact')!=wanted['artifact_id'] or ee.get('approved_excerpt_wav_sha256')!=wanted['wav_sha256']:return None
 return [{'cues':list(ids),'settings_sha256':v['settings_sha256'],'seed':v['seed'],'superseded_original_raw_sha256':v['prior_pcm_sha256'],'actual_selected_raw_sha256':actual[ids]['selected_raw_pcm16_sha256'],'actual_edited_group_sha256':groups[ids]['pcm16_sha256']} for ids,v in want.items()]
def restore(root,debug,metadata,batch,restored,request=None,previous=None):
 meta,origin,pv=lock_debug(debug,metadata,batch,request,previous);request=request or {};source=meta['workflow_run']; lessons,seconds=load_course(root)
 lids=IDS[2*int(batch):2*int(batch)+2];base=restored/'prior-dist'; require(restored.is_dir() and not restored.is_symlink() and not base.exists(),'fresh media restore required')
 dstmeta=restored/'prior-media-sources.json';require(not dstmeta.exists(),'existing media evidence')
 receipt={'schema':'v3-checked-prior-media/2','batch':batch,'artifact_run':source['id'],'artifact_source':source['head_sha'],'artifact_id':meta['id'],'artifact_zip_sha256':meta['digest'][7:],'artifact_bytes':meta['size_in_bytes'],'provenance':origin,'original_run':PARENT_RUN,'original_source':PARENT_SHA,'accepted':{},'skipped':{},'does_not_establish_a_new_render_or_human_listening':True}
 if pv:receipt.update(previous_request_git_blob=request['resume_from']['previous_request_git_blob'],previous_request_sha256=request['resume_from']['previous_request_sha256'])
 with tempfile.TemporaryDirectory(prefix='checked-prior-',dir=restored) as tmp,zipfile.ZipFile(debug) as z:
    stage=Path(tmp)/'stage';stage.mkdir();found={lid:{} for lid in lids};infos=z.infolist();require(len(infos)<6000 and sum(v.file_size for v in infos)<4_000_000_000,'excessive previous diagnostic')
    for i in infos:
        p=PurePosixPath(i.filename);parts=p.parts;require(not p.is_absolute() and '..' not in parts and '\\' not in i.filename and chr(0) not in i.filename,'unsafe debug member')
        if i.is_dir() or len(parts)<3 or parts[-3]!='dist' or parts[-2] not in lids:continue
        lid,name=parts[-2:];require(stat.S_IFMT(i.external_attr>>16) in (0,stat.S_IFREG) and 0<i.file_size<95_000_000 and name in public_names(lid) and name not in found[lid],'unexpected previous media member')
        found[lid][name]=i
    from continuous_voice import cue_rows
    from restore_repair_cache import exactpairs
    for lid,files in found.items():
        if set(files)!=set(public_names(lid)):receipt['skipped'][lid]='complete eight files not present';continue
        out=stage/lid;out.mkdir()
        for name,i in files.items():
            with z.open(i) as r,(out/name).open('xb') as f:shutil.copyfileobj(r,f,1<<20)
            require((out/name).stat().st_size==i.file_size,'truncated original member')
        rawqa=read_json(out/(lid+'.qa.json'))
        if rawqa.get('passed') is not True:
            receipt['skipped'][lid]='original completed measurements did not pass';shutil.rmtree(out);continue
        q=checked_qa(out/(lid+'.qa.json'),lid,seconds[lid]);tm=read_json(out/(lid+'.timing.json'));sp=validate_speech(read_json(out/(lid+'.speech.json')),lid,tm,guard_required=True);a=read_json(out/(lid+'.asr.json'))
        # Some failed lessons already have eight dist files (e.g. dual-content
        # screen retakes). Never make these prevent an otherwise accepted sibling.
        if not(a['id']==lid and a['screening_only'] is True and a['dual_content_screen']['high_priority_flags']==0 and not sp['extreme_pace_review_groups'] and q['terminal_guard_check']['original_native_clock_covered'] is True):
            receipt['skipped'][lid]='previous media did not pass all independent gates';shutil.rmtree(out);continue
        tuples=selected_controls(sp,request,lid)
        if tuples is None:receipt['skipped'][lid]='different explicitly requested speech controls';shutil.rmtree(out);continue
        orig=next(x for x in lessons if x['id']==lid);rows=cue_rows(orig,exactpairs)
        require([(v['cue'],v['caption']) for v in tm['lines']]==[(v['cue'],v['caption']) for v in rows] and a['dual_content_screen']['cues_examined']==len(rows),'missing original cues or unchecked second screen')
        for name,k in [(lid+'.mp4','video'),(lid+'.srt','srt'),(lid+'.timing.json','timing')]:
            f=out/name;require(digest(f)==q['inputs'][k]['sha256'] and f.stat().st_size==q['inputs'][k]['bytes'],'previous measured file bytes differ')
        require(digest(out/(lid+'.contact.png'))==q['contact_sheet']['sha256'] and (out/(lid+'-poster.png')).read_bytes().startswith(b'\x89PNG\r\n\x1a\n'),'missing/mismatched visual artifacts')
        receipt['accepted'][lid]={'source_of_accepted_artifact':source['head_sha'],'from_run':source['id'],'from_artifact':meta['id'],'original_or_repair':origin,'materialized_variants':tuples,'files':{n:{'bytes':(out/n).stat().st_size,'sha256':digest(out/n),'original_entry':files[n].filename} for n in public_names(lid)},'duration_seconds':q['media']['durations_seconds']['format'],'source_cues_verified':len(rows),'high_priority_flags':0,'fresh_render':False}
        from archived_auto_media_controls import bind
        av=bind(restored,lid,request,out/(lid+'.speech.json'))
        if av:receipt['accepted'][lid]['materialized_automatic_variants']=av
    stage.rename(base)
 dstmeta.write_text(json.dumps(receipt,indent=2,ensure_ascii=False)+'\n')
 print(json.dumps({'batch':batch,'debug_artifact':meta['id'],'actual_previous_source':source['head_sha'],'actual_previous_run':source['id'],'accepted_prior_lessons':list(receipt['accepted']),'skipped':receipt['skipped'],'fresh_render':False}))
 return receipt
def previous_media_proof(restored,lid,request):
 """Use instead of forbidding ANY variant for the lesson: old matching variants
 were genuinely synthesized and already verified. A changed/superseding variant
 still refuses reuse. No discovery of unpinned local files."""
 rec=read_json(restored/'prior-media-sources.json');p=rec['accepted'][lid];r=request.get('resume_from');lock=(r or request)['artifacts']['debug']
 require(rec['batch']==request['batch'] and rec['artifact_run']==(r['run_id'] if r else request['original_run']) and rec['artifact_source']==(r['source_sha'] if r else request['original_source']) and lock['id']==rec['artifact_id'] and lock['digest']=='sha256:'+rec['artifact_zip_sha256'] and lock['bytes']==rec['artifact_bytes'],'media lineage changed')
 v=[(q['cues'],q['settings_sha256'],q['seed'],q['prior_pcm_sha256']) for q in request.get('variants',[]) if q['lesson']==lid]
 require(sorted(v)==sorted((q['cues'],q['settings_sha256'],q['seed'],q['superseded_original_raw_sha256']) for q in p['materialized_variants']),'explicit new requested variant not in prior media')
 root=restored/'prior-dist'/lid;require(not root.is_symlink() and set(p['files'])==set(public_names(lid))==set(q.name for q in root.iterdir()),'wrong media count')
 for n,attrs in p['files'].items():
    f=root/n;require(f.is_file() and not f.is_symlink() and attrs['bytes']==f.stat().st_size and attrs['sha256']==digest(f),'previous verified file changed')
 from archived_auto_media_controls import bind
 av=bind(restored,lid,request,root/(lid+'.speech.json'))
 if 'materialized_automatic_variants' in p:require(av==p['materialized_automatic_variants'],'automatic archived media proof changed')
 return {**({'materialized_automatic_variants':av} if av else {}),**{k:p[k] for k in ('source_of_accepted_artifact','from_run','from_artifact','original_or_repair','materialized_variants','fresh_render')}}
def main():
 p=argparse.ArgumentParser()
 for k in ('debug','metadata','restored'):p.add_argument('--'+k,type=Path,required=True)
 p.add_argument('--batch',required=True);p.add_argument('--request',type=Path);p.add_argument('--previous-request',type=Path);p.add_argument('--root',type=Path,default=Path.cwd())
 a=p.parse_args();restore(a.root,a.debug,json.loads(a.metadata.read_text())['artifacts'],a.batch,a.restored,read_json(a.request) if a.request else None,a.previous_request.read_bytes() if a.previous_request else None)
if __name__=='__main__':main()

