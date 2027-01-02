"""Only split a real rejected same-voice paragraph at reviewed semantic boundaries.
No content, captions, voice settings, playback rate or acceptance thresholds change.
"""
from __future__ import annotations
import hashlib,json,re,zipfile
from pathlib import Path
from adaptive_cadence import units,POLICY
from paragraph_recovery import key
def need(ok,why):
    if not ok:raise ValueError(why)
def digest_bytes(b):return hashlib.sha256(b).hexdigest()
def joined(rows):
    s=[r['speech'].strip() for r in rows]
    return ''.join(t if j==len(s)-1 or re.search(r'[，。！？；：,.!?;:…][”’」』]*$',t) else t+'。' for j,t in enumerate(s))
def apply_splits(lid,rows,groups,repair,locked):
    notices=[];strict_ids=set()
    for spec in repair.get('group_splits',[]):
        if spec['lesson']!=lid:continue
        need(repair.get('resume_from') and locked is not None,'split needs a genuine failed preceding run')
        old=tuple(spec['original_cues'])
        old_matches=[i for i,g in enumerate(groups) if tuple(r['cue'] for r in g)==old]
        need(len(old_matches)==1 and len(old)>=3,'split is not one original semantic paragraph')
        i=old_matches[0];prior=groups[i];txt=joined(prior)
        need(key([{'cue':r['cue'],'text':r['speech'],'caption':r['caption']} for r in prior])==spec['original_cue_source_sha256'] and digest_bytes(txt.encode())==spec['original_text_sha256'] and units(txt)==spec['original_source_units'],'split altered reviewed source words, captions or units')
        parts=spec['parts'];need(len(parts)==2 and all(p['cues'] for p in parts),'only one narrow binary semantic split permitted')
        need(tuple(c for p in parts for c in p['cues'])==old and all(tuple(p['cues']) not in strict_ids for p in parts),'split duplicated or removed cues')
        sub=[[rows[c-1] for c in p['cues']] for p in parts]
        need([r for g in sub for r in g]==prior and all(len({r['scene'] for r in g})==1 for g in sub),'split crossed or changed source paragraphs')
        need(all(digest_bytes(joined(g).encode())==p['text_sha256'] for g,p in zip(sub,parts)) and ''.join(joined(g) for g in sub)==txt,'subgroups altered exact joined spoken text')
        entry=spec['failure_entry'];zpath=Path(locked)/'debug.zip';lk=repair['resume_from']['artifacts']['debug']
        need(zpath.is_file() and zpath.stat().st_size==lk['bytes'],'wrong real failure archive')
        with zpath.open('rb') as f:
            h=hashlib.sha256()
            for b in iter(lambda:f.read(1048576),b''):h.update(b)
        need('sha256:'+h.hexdigest()==lk['digest'],'wrong real failure archive SHA')
        with zipfile.ZipFile(zpath) as z:
            mm=[x for x in z.infolist() if x.filename==entry]
            need(len(mm)==1 and 0<mm[0].file_size<=2_000_000 and mm[0].file_size==spec['failure_bytes'],'exact preceding strict-failure evidence missing')
            raw=z.read(mm[0])
        need(digest_bytes(raw)==spec['failure_sha256'],'preceding real strict-failure receipt differs')
        record=json.loads(raw);ts=record['trials']
        need(record['cue_ids']==list(old) and len(ts)==3 and {t['seed'] for t in ts}=={20270101,20270102,20270103} and all(t.get('rejected') and t.get('accepted') is not True and re.fullmatch('[0-9a-f]{64}',t.get('raw_pcm16_sha256','')) for t in ts),'not a true fixed three-seed failure')
        need({str(t['seed']):t['raw_pcm16_sha256'] for t in ts}==spec['rejected_raw_by_seed'],'fixed failed raw takes differ')
        groups=groups[:i]+sub+groups[i+1:]
        for g in sub:strict_ids.add(tuple(r['cue'] for r in g))
        notices.append({'original_cues':list(old),'original_text_sha256':spec['original_text_sha256'],'original_source_units':units(txt),'parts':parts,'source_clock_failure_run':repair['resume_from']['run_id'],'source_failure_entry_sha256':spec['failure_sha256'],'rejected_raw_by_seed':spec['rejected_raw_by_seed'],'no_source_word_or_caption_changed':True,'no_global_pause_or_speed_change':True})
    return groups,strict_ids,notices
def verify_split_pace(speech,notices):
    for notice in notices:
        gs=[]
        for p in notice['parts']:
            matches=[g for g in speech['groups'] if g['cues']==p['cues']]
            need(len(matches)==1,'split group not in actual final speech')
            g=matches[0];d=(g['end_sample']-g['start_sample'])/speech['sample_rate'];u=units(g['text'])
            need(d>0 and POLICY['review_min_units_per_second']<=u/d<=POLICY['review_max_units_per_second'],'split group actual pace below unchanged original bound')
            gs.append({'cues':g['cues'],'units':u,'seconds':d,'units_per_second':u/d,'actual_pcm16_sha256':g['pcm16_sha256'],'actual_time_token_count':len(g['token_timestamps'])})
        total=sum(x['units'] for x in gs);seconds=sum(x['seconds'] for x in gs)
        need(total==notice['original_source_units'] and POLICY['review_min_units_per_second']<=total/seconds<=POLICY['review_max_units_per_second'],'combined original paragraph pace not within unchanged allowance')
        notice.update(actual_parts=gs,combined_source_units=total,combined_seconds=seconds,combined_units_per_second=total/seconds,unchanged_original_bounds=[POLICY['review_min_units_per_second'],POLICY['review_max_units_per_second']],human_listened=False)
    return notices
