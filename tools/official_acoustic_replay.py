"""Replay verified historical cuts on exact immutable source and PCM only."""
from pathlib import PurePosixPath
import copy,json,re,stat,zipfile
from continuous_voice import ParaformerAnchorAligner,HASHES,BASIS
from paragraph_recovery import key,aspcm
from restore_production_cache import PARENT_RUN,PARENT_SHA,REPO_ID,HEX,h,need,digest,alignrec
from restore_repair_cache import VOICE,maps,allowed_variants,unpack_raw
from natural_voice_batch import IDS
KNOWN=('7595641804bcb5dad4d9985714e39a9fe9c51ea1854df9c2e55b3ae556b0c558','234c47d9ccd3d798d693393262a39be027f10cc40ce6b42d3f67c4efbeda9747','e9da167a421c0c118a149a07208aafaa77531c2762079ba2c66919ee2ec7dd25','d65dcd86b7858aeef3f23520756c5f8b2556722f3831f5e2e2d36532b7e8ef94')
class OfficialAcousticIndex:
 @classmethod
 def from_zip(cls,archive,official,request,course,previous=None,verified_restore=None):
    """Supply official REST artifact rows, exact request, original course path.
    For repair archives, previous is the verified previous request's actual bytes.
    """
    batch=request['batch'];need(re.fullmatch('[0-9]{2}',batch) and 0<=int(batch)<21 and request['original_run']==PARENT_RUN and request['original_source']==PARENT_SHA,'wrong origin')
    prior=request.get('resume_from')
    if prior:
        from restore_repair_cache import gitblob
        need(previous is not None and gitblob(previous)==prior['previous_request_git_blob'] and h(previous)==prior['previous_request_sha256'],'pinned prior request differs')
        pv=json.loads(previous);need(pv['batch']==batch and pv['original_run']==PARENT_RUN and pv['original_source']==PARENT_SHA and prior['voice_identity']==VOICE,'wrong prior recipe')
        run=prior['run_id'];source=prior['source_sha'];lock=prior['artifacts']['cache'];name='natural-voice-v3-repair-cache';active=prior['verified_alignment_locks']
    else:pv={'variants':[]};run=PARENT_RUN;source=PARENT_SHA;name='natural-voice-v3-cache-'+batch;lock=request['artifacts']['cache'];active=[KNOWN[0]]
    need(active and len(set(active))==len(active) and set(active)<=set(KNOWN),'unrecognized acoustic engine or algorithm')
    can=[x for x in official if x['id']==lock['id']];need(len(can)==1,'artifact ID not unique');meta=can[0];wr=meta['workflow_run']
    need(meta['name']==lock['name']==name and not meta['expired'] and wr['id']==run and wr['head_sha']==source and wr['repository_id']==wr['head_repository_id']==REPO_ID and archive.is_file() and not archive.is_symlink() and archive.stat().st_size==meta['size_in_bytes']==lock['bytes'] and 'sha256:'+digest(archive)==meta['digest']==lock['digest'],'unverified official cache archive')
    flag=pv.get('approved_erp_excerpt',{});has_erp=isinstance(flag,dict) and flag.get('artifact_id')==18427716021 and flag.get('wav_sha256')=='4adb084d02f0e317984048ad7620104fb215ae3bf91323a32de8f732e39530da'
    lids=IDS[int(batch)*2:int(batch)*2+2];groups,ca=maps(course,lids,approved_erp=has_erp,speech_overrides=pv.get('speech_overrides',[]))
    if verified_restore and prior:
        rr=json.loads((verified_restore/'cache-restore.json').read_text());need(rr['preimage_run']==run and rr['preimage_sha']==source and rr['batch']==batch and rr['artifacts']['cache']['id']==lock['id'] and rr['artifacts']['cache']['digest']==lock['digest'] and rr['voice_identity']==VOICE,'wrong official automatic evidence index')
        vv=[x['variant'] for x in rr.get('automatic_selections',[])];pv={**pv,'known_prior_variants':[*pv.get('known_prior_variants',[]),*vv]}
    variants=allowed_variants(pv,lids,groups,ca);ix=cls();ix.by={};ix.orig={}
    ix.origin={'official_artifact':lock['id'],'official_zip_sha256':meta['digest'][7:],'source_run':run,'source_git_commit':source,'batch':batch,'verified_voice_identity':VOICE,'timestamp_model_files':HASHES}
    raw=[];aa=[];seen=set()
    with zipfile.ZipFile(archive) as z:
        files=z.infolist();need(len(files)<5000 and sum(p.file_size for p in files)<4_000_000_000,'oversized official cache')
        for ent in files:
            p=PurePosixPath(ent.filename)
            if ent.is_dir():continue
            need(len(p.parts)==2 and p.parts[0] in lids and '..' not in p.parts and not p.is_absolute() and '\\' not in ent.filename and stat.S_IFMT(ent.external_attr>>16) in (0,stat.S_IFREG) and 0<ent.file_size<100_000_000 and ent.filename not in seen,'invalid bank member')
            seen.add(ent.filename);lid,n=p.parts
            if re.fullmatch(HEX+r'\.raw\.npz',n):raw.append(unpack_raw(z.read(ent),n,lid,groups,variants))
            elif re.fullmatch(HEX+r'\.alignment\.json',n):
                b=z.read(ent);alignrec(b,n,lid);ob=json.loads(b);i=ob['identity'];ids=tuple(i['cues']);ev=ob['evidence'];cuts=ev['cuts']
                need(i['basis']==BASIS and i['rate']==24000 and groups.get_version(lid,ids,cue_sha=i['cue_source_sha256']) and i['alignment_lock'] in active and all(type(k)is int and k>=0 for k in cuts) and all(b1-a1>.15*24000 for a1,b1 in zip(cuts,cuts[1:])), 'old model, source or cuts differ')
                ts=ev['receipt']['token_timestamps'];need(all(isinstance(t['token'],str) and type(t['onset']) in (int,float) and t['onset']>=0 for t in ts) and all(a['onset']<=b['onset'] for a,b in zip(ts,ts[1:])),'bad original observed clock')
                aa.append((lid,ids,i,ob,h(b),ent.filename))
            else:need(re.fullmatch('choice-'+HEX+r'\.json',n),'unknown bank member')
    for (lid,ids,v),r in raw:ix.orig[lid,ids,r['raw']]=r
    for lid,ids,i,ob,fsha,name in aa:
        rr=[r for k,r in raw if k[0]==lid and k[1]==ids and r['edited']==i['actual_edited_pcm_sha256']];need(rr,'missing exact source raw and edited PCM')
        for r in rr:ix.by.setdefault((lid,ids,r['raw'],r['edited'],i['cue_source_sha256']),[]).append((KNOWN.index(i['alignment_lock']),ob,fsha,name))
    return ix
 def for_bank(self,bank,real):
    """Use in place of bank.aligner(real); keep normal bank.attach_receipt."""
    need(isinstance(real,ParaformerAnchorAligner) and bank.voice==VOICE,'real checked aligner and same voice required')
    inner=bank.aligner(real);outer=self
    class PriorOrNew:
        basis=real.basis;original_aligner=real
        def align(self,y,rate,rows):
            ctx=bank.prev;ids=tuple(r['cue'] for r in rows);need(ctx and list(ids)==ctx['cues'] and 'alignment_key' not in ctx,'out-of-order or repeated group')
            ed=h(aspcm(y,rate).tobytes());src=key([{'cue':r['cue'],'text':r['speech'],'caption':r['caption']} for r in rows]);raw=ctx['raw_pcm_sha256']
            candidates=sorted(outer.by.get((bank.lid,ids,raw,ed,src),[]),key=lambda z:z[0])
            if not candidates:return inner.align(y,rate,rows)
            meta=outer.orig[bank.lid,ids,raw];need(ctx.get('generation_controls',{}).get('seed')==meta['seed'] and rate==24000,'old selected raw controls differ')
            _,o,file_sha,fn=candidates[0];e=o['evidence'];c=e['cuts']
            if any(max(abs(a-b) for a,b in zip(c,q[1]['evidence']['cuts']))>int(.11*rate) for q in candidates[1:]):raise ValueError('conflicting verified historical cuts for '+bank.lid+' '+str(list(ids)))
            need(c[-1]<len(y)-.149*rate and all(a['onset']<len(y)/rate+.025 for a in e['receipt']['token_timestamps']),'original clock is not within unchanged edited PCM')
            proof={**outer.origin,'original_alignment_lock':o['identity']['alignment_lock'],'original_alignment_key':o['key'],'original_entry':fn,'original_entry_sha256':file_sha,'original_evidence_sha256':o['evidence_sha256'],'original_raw_pcm16_sha256':raw,'actual_edited_pcm16_sha256':ed,'unchanged_speech_caption_sha256':src,'exact_selected_seed':meta['seed'],'cuts_unchanged':True,'all_original_observed_tokens_unchanged':True,'new_asr_calls':0}
            old=copy.deepcopy(e['receipt']);old['historical_measured_replay']=proof
            ctx.update(alignment_key=o['key'],alignment_reused=True,edited_pcm_sha256=ed,historical_alignment=proof)
            return list(c),old
    return PriorOrNew()
