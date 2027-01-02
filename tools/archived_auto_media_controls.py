"""Bind an accepted complete prior media file to an actual dynamic take, not a config claim."""
from pathlib import Path
import io,json
import numpy as np
from paragraph_recovery import key,aspcm
from natural_voice_provider import reduce_excess_quiet
from restore_production_cache import need,h
from strict_archive_variants import WHY,VOICE
def bind(restored,lid,request,speech_path):
 sp=json.loads(speech_path.read_bytes());a={tuple(s['cue_ids']):s for s in sp.get('cadence_selection',[]) if s.get('reason')==WHY and s.get('repair_variant')}
 if not a:return []
 prior=request.get('resume_from');rrpath=restored/'cache-restore.json'
 need(prior and rrpath.is_file() and not rrpath.is_symlink(),'dynamic media requires exact original checked acoustic cache')
 rr=json.loads(rrpath.read_bytes());need(rr['batch']==request['batch'] and rr['preimage_sha']==prior['source_sha'] and rr['preimage_run']==prior['run_id'] and rr['voice_identity']==VOICE and all(rr['artifacts'][q]['id']==prior['artifacts'][q]['id'] and rr['artifacts'][q]['digest']==prior['artifacts'][q]['digest'] for q in ('cache','debug')),'different historical complete-media restoration')
 rows={tuple(v['cues']):v for v in sp['groups']};tr={tuple(v['cue_ids']):v for v in sp.get('strict_group_recovery',[]) if not v.get('approved_erp_exact')};proofs=[]
 vals=rr.get('automatic_selections',[])
 for ids,c in a.items():
    sig=c['repair_variant'];actual=[v for v in vals if v['variant']['lesson']==lid and v['variant']['cues']==list(ids) and v['variant']['settings_sha256']==sig]
    need(len(actual)==1,'exact observed selected take not in checked previous cache');v=actual[0];vs=v['variant'];g=rows[ids];last=tr[ids]['trials'][-1];arc=v['archived_complete_strict_screen']
    need(arc and arc['high']==0 and key(last)==arc['actual_strict_trial_sha256'] and last['accepted'] and last['screen']['high_priority_flags']==0 and last['screen']['human_listened'] is False and not v['quarantined_no_original_clock'] and not v['missing_original_screen'] and bool(v['existing_word_measurements']),'no measured clock and strictly screened complete media')
    need(c['selected_seed']==last['seed']==tr[ids]['selected_seed']==vs['seed'] and last['raw_pcm16_sha256']==tr[ids]['selected_raw_pcm16_sha256']==c['selected_raw_pcm16_sha256']==v['actual_selected_raw_pcm_sha256'] and last['edited_pcm16_sha256']==v['actual_edited_pcm_sha256']==g['pcm16_sha256'] and vs['text_sha256']==g['capture_text_sha256']==c['text_sha256'] and h(g['text'].encode())==vs['text_sha256'],'inconsistent actual media selected identity')
    base=restored/'paragraph-cache'/lid;raws=[r for r in rr['per_lesson'][lid]['raw_versions'] if r['ids']==list(ids) and r['variant']==sig]
    need(len(raws)==1,'missing or ambiguous preceding selected raw');f=base/(raws[0]['key']+'.raw.npz');need(f.is_file() and not f.is_symlink(),'missing original selected take')
    with np.load(f,allow_pickle=False) as z:
        m=json.loads(str(z['meta']));i=m['identity'];pcm=z['pcm'];need(i['voice_lock']==VOICE and i['generation_controls']=={'seed':vs['seed']} and i['variant']=={'settings_sha256':sig,'prior_pcm_sha256':vs['prior_pcm_sha256']} and i['cues']==list(ids) and i['text_sha256']==vs['text_sha256'] and i['lesson']==lid and key(i)==m['key']==raws[0]['key'] and len(pcm)==m['samples'] and pcm.dtype==np.dtype('<i2') and m['rate']==24000 and h(pcm.tobytes())==last['raw_pcm16_sha256'],'actual bank audio/identity changed');y,_=reduce_excess_quiet(pcm.astype(np.float32)/32768,24000);need(h(aspcm(y,24000).tobytes())==g['pcm16_sha256'],'actual selected waveform changed')
    genuine=[]
    for obs in v['existing_word_measurements']:
        f=base/obs['member'];need(f.is_file() and not f.is_symlink(),'missing prior acoustic clock');m=json.loads(f.read_bytes());e=m['evidence'];i=m['identity'];need(key(i)==m['key']==f.name.split('.')[0] and key(e)==m['evidence_sha256'] and i['lesson']==lid and i['cues']==list(ids) and i['actual_edited_pcm_sha256']==g['pcm16_sha256'] and i['alignment_lock']==obs['lock'],'different historical clock')
        if e['receipt']['token_timestamps']==g['token_timestamps'] and e['receipt']['boundary_evidence']==g['boundary_evidence']:genuine.append(obs['member'])
    need(bool(genuine),'complete media does not use any measured bank clock')
    proofs.append({'cues':list(ids),'settings_sha256':sig,'seed':vs['seed'],'superseded_original_raw_sha256':vs['prior_pcm_sha256'],'actual_selected_raw_sha256':last['raw_pcm16_sha256'],'actual_edited_group_sha256':g['pcm16_sha256'],'actual_strict_trial_sha256':key(last),'actual_matching_clock_members':genuine})
 return proofs
