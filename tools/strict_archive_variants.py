"""Identify actual auto-selected source-bound takes from a public repair.
This is NOT a license to accept media, force alignment, or skip a new content
gate. Check exact source, original and selected PCM+controls, raw samples,
genuine observed clock, and durable strict-screen evidence when it exists.
"""
from pathlib import Path,PurePosixPath
import io,json,re,zipfile,stat,hashlib
import numpy as np
from adaptive_cadence import POLICY,units
from paragraph_recovery import key
from restore_production_cache import HEX,h,need
from natural_voice_provider import reduce_excess_quiet
WHY='strict real alignment/provisional content/pace selection'
VOICE='974a4c7f5191d409108d41b6c4889fa3b0513ab7a636898ea6dc34426f514f25'
ROBUST='d65dcd86b7858aeef3f23520756c5f8b2556722f3831f5e2e2d36532b7e8ef94'
SG_BLOBS={'317d9186442ccd31d9939fbaea67a0d48439f050'}
BLOCK='88b5cc03ee19cfc9af7ac1f055ce6ee8d87d3804366794afa762c9166900456e'
def gitblob(b):return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
def source_proof(request,directory):
 files=request['resume_from'].get('strict_source_files',{})
 if not files:return None
 need(directory and set(files)=={'tools/natural_voice_batch.py','tools/strict_group_recovery.py'},'both actual public selector and recorder source required')
 data={}
 for remote,lock in files.items():
    path=Path(directory)/remote
    need(path.is_file() and not path.is_symlink() and path.stat().st_size<220000,'missing fixed prior source')
    b=path.read_bytes();need(gitblob(b)==lock['git_blob'] and h(b)==lock['sha256'],'prior source fingerprint differs');data[remote]=b
 b=data['tools/natural_voice_batch.py'];start=b.index(b'                    if selected_seed!=choice["selected_seed"]:');end=b.index(b'                held[ids]=',start)
 need(h(b[start:end])==BLOCK and files['tools/strict_group_recovery.py']['git_blob'] in SG_BLOBS,'unreviewed actual candidate/recorder implementation')
 return {'source_git_commit':request['resume_from']['source_sha'],'public_files':files,'selection_protocol_sha256':BLOCK}
def prep_map(groups,cmap,old):
 for k,versions in groups.versions.items():
    lid,ids=k
    for ctx,text,_ in versions:
        salts={None}
        salts.update(v['settings_sha256'] for v in old if v['lesson']==lid and v['cues']==list(ids) and v['text_sha256']==ctx['capture_text_sha256'])
        for seed in (20270101,20270102,20270103):
            for s in salts:
                cc={**ctx,'seed':seed}
                if s:cc['recovery_variant']=s
                cmap[key([VOICE,text,cc])]=(lid,ids,s,seed)
def raw_header(z,ent):
 b=z.read(ent)
 with zipfile.ZipFile(io.BytesIO(b)) as nested:
    f=nested.infolist();need(sorted(a.filename for a in f)==['meta.npy','pcm.npy'] and sum(a.file_size for a in f)<50_000_000,'bad nested bank')
 with np.load(io.BytesIO(b),allow_pickle=False) as sub:return json.loads(str(sub['meta']))
def prepare(cache,request,prev,groups,cmap,source_dir):
 proof=source_proof(request,source_dir);old=list(prev.get('known_prior_variants',[]))+list(prev.get('variants',[]))
 if proof:prep_map(groups,cmap,old)
 out={'proof':proof,'variants':[],'auto_keys':set(),'records':{},'incomplete_choice_names':set()}
 with zipfile.ZipFile(cache) as z:
    infos=z.infolist();need(len(infos)<5000 and sum(x.file_size for x in infos)<4_000_000_000,'oversized archive')
    raw_headers=[];choices={}
    for e in infos:
        path=PurePosixPath(e.filename);parts=path.parts
        if e.is_dir():continue
        need(len(parts)==2 and not path.is_absolute() and '..' not in parts and '\\' not in e.filename and stat.S_IFMT(e.external_attr>>16) in (0,stat.S_IFREG) and 0<e.file_size<100_000_000,'unsafe acoustic metadata')
        lid,n=parts
        if n.startswith('choice-'):
            c=json.loads(z.read(e));k=(lid,tuple(c['cue_ids']),c.get('repair_variant'))
            need(k not in choices,'duplicate previous choice');choices[k]=c
        elif n.endswith('.raw.npz'):raw_headers.append((lid,n,raw_header(z,e)))
    for (lid,ids,sig),c in choices.items():
        if not sig or c.get('reason')!=WHY:continue
        need(proof,'actual historical automatic take requires fixed public recorder and selector source')
        need(re.fullmatch(HEX,sig) and c.get('repair_reason') is None and c['schema']=='actual-cadence-selection/1' and c['policy']==POLICY and c['selected_seed'] in (20270101,20270102,20270103) and c.get('human_listened') is False and c.get('extreme_pace_review') is False,'unsupported actual strict auto record')
        ctx,text,cs=groups.get_version(lid,ids,sha=c['text_sha256'])
        ident={'voice_identity':VOICE,'text_sha256':c['text_sha256'],'cues':list(ids),'policy':POLICY,'repair_variant':sig}
        selected=c['selected_raw_pcm16_sha256'];seed=c['selected_seed'];need(len(c['candidates'])==1 and c['candidates'][0]['seed']==seed and c['candidates'][0]['raw_pcm16_sha256']==selected,'ambiguous automatic winner')
        actual=[(n,m) for l,n,m in raw_headers if l==lid and m['identity'].get('cues')==list(ids) and (m['identity'].get('variant') or {}).get('settings_sha256')==sig]
        # The recorder writes the choice before committing the bank. A runner
        # interrupted between these steps must not discard its completed siblings.
        # Keep the no-raw choice in quarantine, never as a selected valid take.
        if not actual:
            possible={q['selected_raw_pcm16_sha256'] for (ol,oi,os),q in choices.items() if ol==lid and oi==ids and os is None}
            possible.update(v['prior_pcm_sha256'] for v in old if v['lesson']==lid and v['cues']==list(ids))
            need(any(sig==key({'scope':'strict actual same-voice recovery','lesson':lid,'cues':list(ids),'prior':p,'seed':seed,'text':c['text_sha256']}) for p in possible),'unrecognized partial choice settings')
            out['incomplete_choice_names'].add((lid,'choice-'+key(ident)+'.json'));continue
        need(len(actual)==1,'duplicate auto raw records')
        n,m=actual[0];i=m['identity'];prior=i['variant']['prior_pcm_sha256'];need(m['key']==key(i)==n.split('.')[0] and m['pcm_sha256']==selected and i['voice_lock']==VOICE and i['text_sha256']==ctx['capture_text_sha256'] and i['generation_controls']=={'seed':seed} and re.fullmatch(HEX,prior) and prior!=selected,'auto choice vs raw control identity differs')
        need(sig==key({'scope':'strict actual same-voice recovery','lesson':lid,'cues':list(ids),'prior':prior,'seed':seed,'text':c['text_sha256']}),'auto settings digest does not derive from immutable recipe')
        alt=next((v for v in old if v['lesson']==lid and v['cues']==list(ids) and v['prior_pcm_sha256']==prior and v['text_sha256']==c['text_sha256']),None)
        base=choices.get((lid,ids,None));need((base and base['selected_raw_pcm16_sha256']==prior and base['selected_seed']!=seed) or alt,'no actual earlier rejected selection/preimage')
        v={'lesson':lid,'cues':list(ids),'seed':seed,'prior_pcm_sha256':prior,'text_sha256':c['text_sha256'],'reason':WHY,'settings_sha256':sig}
        out['variants'].append(v);out['auto_keys'].add((lid,ids,sig));out['records'][lid,ids,sig]={'choice':c,'source':text,'cue_source_sha256':cs,'parent_salt':(alt['settings_sha256'] if alt else None),'raw':n,'choice_name':'choice-'+key(ident)+'.json'}
 return out
def check_actual(hist,raws,choices,takes,cmap,alns,groups,debug,out):
 if not hist['variants']:return []
 results=[];receipts={}
 with zipfile.ZipFile(debug) as z:
    for e in z.infolist():
        p=PurePosixPath(e.filename)
        if e.is_dir() or not p.name.endswith('.speech.json') or p.is_absolute() or '..' in p.parts:continue
        need(0<e.file_size<20_000_000,'oversized speech diagnostics');b=z.read(e);s=json.loads(b);lid=s.get('id')
        for t in s.get('strict_group_recovery',[]):
            if t.get('approved_erp_exact'):continue
            k=(lid,tuple(t['cue_ids']),t.get('selected_raw_pcm16_sha256'))
            if k in receipts:need(receipts[k][0]==t,'contradictory copies of actual strict acoustic checks')
            receipts[k]=(t,h(b),e.filename)
 for v in hist['variants']:
    lid=v['lesson'];ids=tuple(v['cues']);sig=v['settings_sha256'];k=(lid,ids,sig);rg=hist['records'][k];r=raws[k];c=choices[k]
    need(r['raw']==c['selected_raw_pcm16_sha256'] and r['seed']==c['selected_seed']==v['seed'],'wrong actual raw take')
    cn=rg['choice_name'];entry=out/'paragraph-cache'/lid/cn;need(entry.is_file() and json.loads(entry.read_bytes())==c,'missing authentic original selection evidence')
    cand=[q for q,d in takes.items() if d==r['raw'] and cmap[q][0]==lid and cmap[q][1]==ids and cmap[q][2] in {rg['parent_salt'],sig,None} and cmap[q][3]==r['seed']]
    sources=[z for (l,ii,sk),z in raws.items() if l==lid and ii==ids and sk!=sig and (z['raw'],z['seed'])==(r['raw'],r['seed'])]
    prior=[q for q,d in takes.items() if d==v['prior_pcm_sha256'] and cmap[q][0]==lid and cmap[q][1]==ids]
    need((cand or sources) and (prior or any(l==lid and ii==ids and x['raw']==v['prior_pcm_sha256'] for (l,ii,sk),x in raws.items())),'missing physical candidate or older superseded sound')
    f=out/'paragraph-cache'/lid/rg['raw']
    with np.load(f,allow_pickle=False) as bank:
        z=bank['pcm'];need(h(z.tobytes())==r['raw'],'changed auto sound');y,_=reduce_excess_quiet(z.astype(np.float32)/32768,24000)
    pcm=h(np.rint(y*32768).astype('<i2').tobytes());duration=len(y)/24000;u=units(rg['source']);pace=u/duration;pc=c['candidates'][0]
    need(pcm==r['edited']==pc['candidate_pcm16_sha256'] and pc['source_units']==u and abs(pc['units_per_second']-pace)<1e-7 and abs(pc['edited_seconds']-duration)<1e-7 and (u<POLICY['minimum_units_for_retry'] or POLICY['review_min_units_per_second']<=pace<=POLICY['review_max_units_per_second']),'automatic take lacks its actual measured bounded cadence')
    clocks=[(a,n) for a,n in alns.items() if a[0]==lid and a[1]==ids and a[3]==pcm]
    # Absence of an actual old clock never creates one. Keep genuine raw in
    # quarantine until the current strict measurement can produce word cuts.
    proof=None;tup=receipts.get((lid,ids,r['raw']))
    if tup:
        tr,sha,origin=tup;ts=tr['trials'];p=ts[-1]
        need(tr['selected_seed']==r['seed'] and tr.get('human_listened') is False and p.get('accepted') is True and p['seed']==r['seed'] and p['raw_pcm16_sha256']==r['raw'] and p['edited_pcm16_sha256']==pcm and abs(p['units_per_second']-pace)<1e-6 and p['screen'].get('high_priority_flags')==0 and p['screen'].get('screening_only') is True and p['screen'].get('human_listened') is False and not any(f['priority']=='high' for i in p['screen']['items'] for f in i['flags']),'archived complete provisional checks differ from this audio')
        proof={'member':origin,'member_sha256':sha,'actual_strict_trial_sha256':key(p),'high':0}
    evidence={'variant':v,'actual_selected_raw_pcm_sha256':r['raw'],'actual_edited_pcm_sha256':pcm,'actual_units_per_seconds':pace,'selection_record_sha256':h(entry.read_bytes()),'superseded_intent_settings_sha256':rg['parent_salt'],'candidate_file_keys':cand,'prior_candidate_file_keys':prior,'existing_word_measurements':[{'lock':a[2],'member':n} for a,n in clocks],'archived_complete_strict_screen':proof,'must_measure_again_before_final_media':True,'may_reuse_only_the_measured_candidate':True,'missing_original_screen':proof is None,'quarantined_no_original_clock':not bool(clocks)}
    results.append(evidence)
 return results

def effective_variants(request,restore_evidence,lesson):
 """Use prior winners as starting raw takes only in explicitly opted-in replay;
 fresh current per-group content/word clock/pace gates remain compulsory.
 Deliberately prefer a new explicitly targeting request over any old auto winner."""
 declared={tuple(v['cues']):v for v in request.get('variants',[]) if v['lesson']==lesson}
 origin=request.get('resume_from')
 if not origin or not request.get('resume_verified_automatic_candidates'):return declared
 rr=restore_evidence;need(rr['preimage_run']==origin['run_id'] and rr['preimage_sha']==origin['source_sha'] and rr['artifacts']['cache']['digest']==origin['artifacts']['cache']['digest'] and rr['artifacts']['debug']['digest']==origin['artifacts']['debug']['digest'] and rr['batch']==request['batch'],'different actual automatic recovery lineage')
 for a in rr.get('automatic_selections',[]):
    v=a['variant'];ids=tuple(v['cues'])
    if v['lesson']!=lesson or a['quarantined_no_original_clock']:continue
    need(a['must_measure_again_before_final_media'] and a['candidate_file_keys'] is not None and a['selection_record_sha256'] and a['existing_word_measurements'],'candidate has not met the prior raw/clock lock')
    old=declared.get(ids)
    if old and old['settings_sha256'] not in (v['settings_sha256'],a['superseded_intent_settings_sha256']):continue
    if old and old['prior_pcm_sha256']==a['actual_selected_raw_pcm_sha256']:continue
    declared[ids]=dict(v)
 return declared
