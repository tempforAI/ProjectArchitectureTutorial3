"""Restore a production batch's original paragraph cache, never recompress AAC.
Commands expect the original GitHub artifact metadata (REST list .artifacts) and
official archive bytes.  Destination is a fresh private runner temp directory.
Keep archives intact as the preimages, use the restored files as scratch.
"""
from __future__ import annotations
from collections import Counter
from pathlib import Path,PurePosixPath
import argparse,hashlib,io,json,re,shutil,stat,zipfile
import numpy as np
from natural_voice_batch import IDS,digest
from paragraph_recovery import key
from adaptive_cadence import POLICY

PARENT_RUN=53205759817
PARENT_SHA='3fef252ce4fb7691ea9c7cbb3424dadac1562ad0'
REPO_ID=1519813437
HEX=r'[0-9a-f]{64}'
def need(cond,message):
    if not cond:raise ValueError(message)
def h(data):return hashlib.sha256(data).hexdigest()
def arcinfo(path,metadata,name):
    # A requested ID, repository, run, commit, name, size AND SHA, not a filename match.
    matches=[r for r in metadata if r.get('name')==name]
    need(len(matches)==1,'missing or duplicated official artifact '+name);rec=matches[0]
    wr=rec.get('workflow_run',{})
    need(type(rec.get('id'))==int and wr.get('id')==PARENT_RUN and
         wr.get('repository_id')==wr.get('head_repository_id')==REPO_ID and
         wr.get('head_sha')==PARENT_SHA and not rec.get('expired',True),'wrong official run or artifact')
    need(path.is_file() and not path.is_symlink() and path.stat().st_size==rec['size_in_bytes']
         and 'sha256:'+digest(path)==rec['digest'],'archive bytes do not match official GitHub receipt')
    return rec
def rawrec(b,name,lid):
    with zipfile.ZipFile(io.BytesIO(b)) as f:
        infos=f.infolist()
        need(sorted(x.filename for x in infos)==['meta.npy','pcm.npy'] and
             sum(x.file_size for x in infos)<50_000_000,'bad raw checkpoint members')
    with np.load(io.BytesIO(b),allow_pickle=False) as z:
        meta=json.loads(str(z['meta']));x=z['pcm']
        i=meta['identity'];ids=i['cues']
        need(meta['key']==name.split('.')[0]==key(i) and i['schema']=='raw-paragraph-pcm/1'
             and i['lesson']==lid and i['variant'] is None and
             isinstance(ids,list) and ids and all(type(c) is int for c in ids) and ids==list(range(ids[0],ids[-1]+1))
             and re.fullmatch(HEX,i['voice_lock']) and re.fullmatch(HEX,i['text_sha256'])
             and set(i['generation_controls'])=={'seed'} and type(i['generation_controls']['seed']) is int
             and meta['rate']==24000 and x.dtype==np.dtype('<i2') and x.ndim==1
             and len(x)==meta['samples'] and len(x)>7200 and h(x.tobytes())==meta['pcm_sha256'],
             'corrupt or wrong raw paragraph '+lid+'/'+name)
        return {'cue_ids':ids,'seed':i['generation_controls']['seed'],'text_sha256':i['text_sha256'],
                'raw_pcm16_sha256':meta['pcm_sha256'],'samples':meta['samples'],'voice_identity':i['voice_lock']}
def alignrec(b,name,lid):
    r=json.loads(b);i=r['identity'];e=r['evidence'];ids=i['cues']
    need(r['key']==name.split('.')[0]==key(i) and i['schema']=='paragraph-token-evidence/1' and
         i['lesson']==lid and i['rate']==24000 and key(e)==r['evidence_sha256'] and
         len(e['cuts'])==len(ids) and e['cuts'][0]==0 and all(type(c) is int and c>=0 for c in e['cuts']) and
         all(a<b for a,b in zip(e['cuts'],e['cuts'][1:])) and
         ids==[v['cue'] for v in e['receipt']['boundary_evidence']] and bool(e['receipt']['token_timestamps']),
         'bad original acoustic receipt '+lid+'/'+name)
    return {'cue_ids':ids,'actual_edited_pcm_sha256':i['actual_edited_pcm_sha256'],'alignment_lock':i['alignment_lock']}
def choicerec(b,name):
    r=json.loads(b);ids=r['cue_ids'];cs=r['candidates']
    need(r['schema']=='actual-cadence-selection/1' and r['policy']==POLICY and r['human_listened'] is False and
         (1<=len(cs)<=2) and len(set(c['seed'] for c in cs))==len(cs) and
         r['selected_seed'] in (POLICY['primary_seed'],POLICY['alternate_seed']) and
         any(c['seed']==r['selected_seed'] and c['raw_pcm16_sha256']==r['selected_raw_pcm16_sha256'] for c in cs),
         'bad candidate choice '+name)
    return {'cue_ids':ids,'seed':r['selected_seed'],'text_sha256':r['text_sha256'],
            'raw_pcm16_sha256':r['selected_raw_pcm16_sha256'],'extreme':r['extreme_pace_review'],
            'group':r['group'],'key':name.removeprefix('choice-').removesuffix('.json')}
def candidate(b,name):
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        f=z.infolist()
        need(sorted(x.filename for x in f)==['key.npy','rate.npy','samples.npy','sha256.npy']
             and sum(x.file_size for x in f)<100_000_000,'bad candidate members')
    with np.load(io.BytesIO(b),allow_pickle=False) as z:
        x=z['samples']; need(str(z['key'])==name.split('.')[0] and x.dtype in (np.dtype('float32'),np.dtype('<i2')) and x.ndim==1 and
                            int(z['rate'])==24000 and len(x)>7200 and str(z['sha256'])==h(x.tobytes()),'bad PCM candidate')
def restore(cache,debug,metadata,batch,out):
    need(re.fullmatch(r'[0-9]{2}',batch) and 0<=int(batch)<=20 and not out.exists(),'bad batch or restore destination')
    lids=IDS[2*int(batch):2*int(batch)+2]
    m=arcinfo(cache,metadata,'natural-voice-v3-cache-'+batch)
    d=arcinfo(debug,metadata,'natural-voice-v3-debug-'+batch) if debug else None
    out.mkdir(parents=True,mode=0o700);counts=Counter();result={lid:{'raw':[],'alignment':[],'choice':[]} for lid in lids}
    selected=set();receipts=[]
    for archive,kind,meta in [(cache,'cache',m)]+([(debug,'debug',d)] if d else []):
        kept=0
        with zipfile.ZipFile(archive) as f:
            infos=f.infolist();need(len(infos)<5000 and sum(i.file_size for i in infos)<4_000_000_000,'oversized archive')
            for i in infos:
                path=PurePosixPath(i.filename);parts=path.parts
                need(not path.is_absolute() and '..' not in parts and '\\' not in i.filename and chr(0) not in i.filename,
                     'not a normal GitHub archive path')
                if i.is_dir():continue
                need(stat.S_IFMT(i.external_attr>>16) in (0,stat.S_IFREG),'not a regular archive member')
                if kind=='cache':
                    need(len(parts)==2 and parts[0] in lids,'cross-lesson/unexpected bank item '+i.filename)
                    lid,name=parts
                    if re.fullmatch(HEX+r'\.raw\.npz',name): cat='raw';reader=rawrec
                    elif re.fullmatch(HEX+r'\.alignment\.json',name):cat='alignment';reader=alignrec
                    elif re.fullmatch('choice-'+HEX+r'\.json',name):cat='choice';reader=None
                    else:raise ValueError('unsupported original checkpoint '+name)
                    dest=out/'paragraph-cache'/lid/name
                else:
                    if len(parts)<2 or parts[-2]!='candidate-take-cache':continue
                    name=parts[-1];need(re.fullmatch(HEX+r'\.npz',name),'unknown candidate cache name')
                    cat='candidate';dest=out/'candidate-take-cache'/name
                need(dest not in selected and 0<i.file_size<100_000_000,'duplicate or oversized restore member')
                selected.add(dest);b=f.read(i)
                if kind=='cache':
                    record=reader(b,name,lid) if reader else choicerec(b,name)
                    result[lid][cat].append(record)
                else:candidate(b,name)
                dest.parent.mkdir(exist_ok=True,parents=True)
                with dest.open('xb') as fp:fp.write(b)
                kept+=1;counts[cat]+=1
        receipts.append({'id':meta['id'],'name':meta['name'],'bytes':meta['size_in_bytes'],'digest':meta['digest'],'restored_files':kept})
    for lid,r in result.items():
        choices={tuple(x['cue_ids']):x for x in r['choice']}
        raws={tuple(x['cue_ids']):x for x in r['raw']}
        aligned={tuple(x['cue_ids']) for x in r['alignment']}
        need(len(choices)==len(r['choice']) and len(raws)==len(r['raw']) and len(aligned)==len(r['alignment']) and
             aligned<=set(raws)<=set(choices),'broken/duplicated checkpoint acquisition order for '+lid)
        for ids,raw in raws.items():
            choice=choices[ids]
            ck=key({'voice_identity':raw['voice_identity'],'text_sha256':raw['text_sha256'],'cues':list(ids),'policy':POLICY})
            need(ck==choice['key'] and all(raw[k]==choice[k] for k in ('seed','text_sha256','raw_pcm16_sha256')),
                 'choice is not bound to original selected paragraph')
        r['raw_without_alignment']=[list(x) for x in sorted(set(raws)-aligned)]
        r['choice_without_raw']=[list(x) for x in sorted(set(choices)-set(raws))]
    rec={'schema':'v3-official-production-cache-restore/1','source_run':PARENT_RUN,'source_sha':PARENT_SHA,'batch':batch,
         'official_artifacts':receipts,'restored_counts':dict(counts),'lessons':result,'fresh_tts_calls':0,
         'limitation':'Preimages are restored for an independently checked recovery render; this receipt is not a new media pass.'}
    (out/'cache-restore.json').write_text(json.dumps(rec,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    return rec
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--cache',required=True,type=Path);p.add_argument('--debug',type=Path)
    p.add_argument('--batch',required=True);p.add_argument('--official-metadata',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();rec=restore(a.cache,a.debug,json.loads(a.official_metadata.read_text())['artifacts'],a.batch,a.out)
    print(json.dumps({'batch':rec['batch'],'counts':rec['restored_counts'],'artifacts':rec['official_artifacts'],
                      'raw_without_alignment':{k:v['raw_without_alignment'] for k,v in rec['lessons'].items()}}))
if __name__=='__main__':main()
