"""Immutable, raw-PCM paragraph checkpoints. Local recovery only: never import from lossy MP4.
usage = ParagraphBank(root, lid, voice_sha, alignment_sha, variants={tuple(cues): {"settings_sha256":revision_sha,"prior_pcm_sha256":old_pcm_sha}})
raw_synth = bank.synthesizer(active_raw_provider)
# Call raw_synth(text, {**ctx, "seed": actual_seed}) BEFORE any caching; surface
# all per-group controls, rather than implicitly changing them inside active_raw_provider.
# Apply any fixed quiet/trim policy AFTER raw_synth; retain both signatures in project provenance.
align = bank.aligner(real_timestamp_aligner)
narrate(..., your_postprocessing_wrapper(raw_synth), align, ...)
bank.attach_receipt(work, align)  # before checking render, ASR, or hashing public output
Archive root after success AND failure, outside the public eight files per lesson.
New voice/engine/style/seed => new voice_sha (all audio correctly invalidated).
New aligner code/model => new alignment_sha (only alignment invalidated). A local
variant requests a genuinely new controlled line/seed/policy from the adapter, not
a fake re-roll of identical deterministic settings. Never overwrite a bad first take.
"""
from __future__ import annotations
from pathlib import Path
from collections import Counter
import hashlib,json,os,re,tempfile
import numpy as np
HEX=re.compile(r'[0-9a-f]{64}')
def req(x,why):
    if not x:raise ValueError(why)
def dig(x):return hashlib.sha256(x).hexdigest()
def key(obj):return dig(json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode())
def checkedsha(v,why):req(isinstance(v,str) and HEX.fullmatch(v),why);return v
def load(p):
    req(p.is_file() and not p.is_symlink(),'missing or unsafe checkpoint '+p.name)
    return json.loads(p.read_text(encoding='utf8'))
def atomic(p,writer):
    fd,name=tempfile.mkstemp(dir=p.parent,prefix='incomplete-',suffix='.tmp');os.close(fd)
    try:
        writer(Path(name))
        with open(name,'rb') as f:os.fsync(f.fileno())
        # Fail closed on simultaneous writers; one owner per lesson in a batch.
        os.link(name,p)
    finally:
        if os.path.exists(name):os.unlink(name)
def save_json(p,obj):atomic(p,lambda q:q.write_text(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n',encoding='utf8'))
def aspcm(x,rate):
    a=np.asarray(x);req(a.ndim==1 and isinstance(rate,int) and 8000<=rate<=96000 and a.size>.3*rate,'unsupported audio shape/rate')
    if a.dtype==np.int16:return a.astype('<i2',copy=False)
    req(a.dtype.kind=='f' and np.isfinite(a).all() and np.max(abs(a))<=1.01,'unsafe waveform')
    out=np.rint(np.clip(a,-1,32767/32768)*32768).astype('<i2')
    # Exact original float is relevant if filtering precedes final quantization. Current
    # QPCM provider emits float32 on exact 1/32768 grid. Refuse other floats unless the
    # provider explicitly supplies PCM16: do not silently change its former sound.
    req(np.array_equal(out.astype(np.float64)/32768,a.astype(np.float64)),'raw provider is not lossless PCM16 grid; supply original PCM16 or a versioned lossless float cache')
    return out
class ParagraphBank:
    def __init__(self,root,lid,voice_sha,alignment_sha,*,variants=None):
        req(isinstance(lid,str) and re.fullmatch('[a-z0-9][a-z0-9-]{0,90}',lid),'bad lesson identity')
        self.voice=checkedsha(voice_sha,'pin SHA256 over weights, worker binary/source, speaker, style, seed and normalization policy')
        self.alignment=checkedsha(alignment_sha,'pin SHA256 over aligner model, tokens, code and settings')
        self.root=Path(root)/lid;self.root.mkdir(exist_ok=True,parents=True);req(not self.root.is_symlink(),'symlink checkpoint directory')
        self.lid=lid;self.variants={} if variants is None else dict(variants)
        for ids,v in self.variants.items():
            req(type(ids)==tuple and ids and all(type(i)==int and i>=1 for i in ids) and list(ids)==list(range(ids[0],ids[-1]+1)),'invalid targeted contiguous cue range');req(isinstance(v,dict) and set(v)=={'settings_sha256','prior_pcm_sha256'},'variant must identify the archived prior take and new settings');checkedsha(v['settings_sha256'],'variant needs new settings');checkedsha(v['prior_pcm_sha256'],'variant needs archived PCM SHA')
        self.prev=None;self.events=[];self.ids=set()
    def check_plan(self,planned):
        ranges=[tuple(r['cue'] for r in group) for group in planned]
        req(len(set(ranges))==len(ranges) and set(self.variants)<=set(ranges),'explicit target not a complete current semantic group: failed closed')
    def synthesizer(self,generate):
        def synth(text,context):
            ids=tuple(context['cues']);req(context.get('id')==self.lid and ids and all(type(i)==int and i>0 for i in ids)
                 and list(ids)==list(range(ids[0],ids[-1]+1)) and context['capture_text_sha256']==dig(text.encode('utf8')),'operator provided incompatible text/lesson/cues')
            req(ids not in self.ids,'bank instance used twice for a group; start a new run-scoped bank')
            self.ids.add(ids);variant=self.variants.get(ids)
            controls={k:v for k,v in context.items() if k not in {'id','group','cues','scene','capture_text_sha256'}}
            req(len(json.dumps(controls,ensure_ascii=False,sort_keys=True,allow_nan=False))<8192,'oversized generation control fingerprint')
            ident=dict(schema='raw-paragraph-pcm/1',lesson=self.lid,cues=list(ids),scene=context['scene'],voice_lock=self.voice,
                       text_sha256=context['capture_text_sha256'],generation_controls=controls,variant=variant)
            sig=key(ident);p= self.root/(sig+'.raw.npz')
            if p.exists():
                req(p.is_file() and not p.is_symlink() and p.stat().st_size<=50_000_000,'invalid raw checkpoint')
                import zipfile
                with zipfile.ZipFile(p) as container:
                    req(sorted(f.filename for f in container.infolist())==['meta.npy','pcm.npy'] and
                        sum(f.file_size for f in container.infolist())<=50_000_000,'invalid raw checkpoint container')
                with np.load(p,allow_pickle=False) as z:
                    rec=json.loads(str(z['meta']));pcm=z['pcm']
                req(rec.get('identity')==ident and rec.get('key')==sig,'cache metadata identity differs')
                rate=rec['rate'];req(pcm.dtype==np.int16 and pcm.ndim==1 and 8000<=rate<=96000 and
                    dig(pcm.tobytes())==rec['pcm_sha256'] and len(pcm)==rec['samples'],'corrupt cached paragraph PCM');reuse=True
            else:
                adjusted=dict(context)
                if variant:adjusted['recovery_variant']=variant['settings_sha256']
                x,rate=generate(text,adjusted);pcm=aspcm(x,rate);pcm_sha=dig(pcm.tobytes())
                if variant:req(pcm_sha!=variant['prior_pcm_sha256'],'targeted regeneration produced the same rejected PCM; provider did not change settings or speech')
                rec=dict(key=sig,identity=ident,pcm_sha256=pcm_sha,samples=len(pcm),rate=rate)
                def wr(path):
                    with path.open('wb') as f:np.savez(f,pcm=pcm,meta=json.dumps(rec,ensure_ascii=False,sort_keys=True,separators=(',',':')))
                atomic(p,wr);reuse=False
            if variant:req(rec['pcm_sha256']!=variant['prior_pcm_sha256'],'rejected variant cannot be reused')
            event=dict(cues=list(ids),group=context.get('group'),raw_key=sig,variant=variant,generation_controls=controls,raw_pcm_sha256=rec['pcm_sha256'],raw_reused=reuse)
            self.events.append(event);self.prev=event
            return pcm.astype(np.float32)/32768,rate
        return synth
    def aligner(self,underlying):
        bank=self
        class CachedAligner:
            basis=underlying.basis
            def align(self,y,rate,group):
                ctx=bank.prev;ids=[r['cue'] for r in group]
                req(ctx and ctx['cues']==ids and 'alignment_key' not in ctx,'out-of-order align request')
                pcm=aspcm(y,rate)
                ident=dict(schema='paragraph-token-evidence/1',lesson=bank.lid,cues=ids,alignment_lock=bank.alignment,basis=self.basis,
                           actual_edited_pcm_sha256=dig(pcm.tobytes()),rate=rate,
                           cue_source_sha256=key([{'cue':r['cue'],'text':r['speech'],'caption':r['caption']} for r in group]))
                sig=key(ident);p=bank.root/(sig+'.alignment.json')
                if p.exists():
                    rec=load(p);req(rec.get('identity')==ident and rec.get('key')==sig and key(rec.get('evidence'))==rec.get('evidence_sha256'),'invalid cached acoustic record')
                    cuts,ev=rec['evidence']['cuts'],rec['evidence']['receipt'];reuse=True
                else:
                    cuts,ev=underlying.align(y,rate,group);reuse=False
                req(isinstance(cuts,list) and len(cuts)==len(ids) and cuts[0]==0 and all(type(v)==int and 0<=v<len(pcm) for v in cuts)
                    and all(a<b for a,b in zip(cuts,cuts[1:])) and [r['cue'] for r in ev['boundary_evidence']]==ids and ev.get('token_timestamps'),'invalid measured boundary receipt')
                if not reuse:
                    evid=dict(cuts=cuts,receipt=ev);save_json(p,dict(key=sig,identity=ident,evidence=evid,evidence_sha256=key(evid)))
                ctx.update(alignment_key=sig,alignment_reused=reuse,edited_pcm_sha256=ident['actual_edited_pcm_sha256'])
                return cuts,ev
        out=CachedAligner();out.original_aligner=underlying;return out
    def attach_receipt(self,work,wrapped):
        from continuous_voice import HASHES,ParaformerAnchorAligner
        p=Path(work)/(self.lid+'.speech.json');report=load(p)
        req('recovery' not in report and len(report['groups'])==len(self.events) and all(e['cues']==g['cues'] and e.get('edited_pcm_sha256')==g['pcm16_sha256'] for e,g in zip(self.events,report['groups'])),'assembled speech does not match actual paragraph checkpoints')
        req(set(self.variants)<=set(self.ids),'explicit target not a complete current semantic group: failed closed')
        pre=sum(x['raw_reused'] for x in self.events);aligned=sum(x['alignment_reused'] for x in self.events)
        rr=dict(schema='paragraph-recovery/1',scope='Total historical source synthesis calls, including unchanged clips restored bit-identically. Fresh calls and cached uses below.',raw_pcm_reused=pre,new_provider_calls=len(self.events)-pre,
            alignment_receipts_reused=aligned,fresh_measured_alignments=len(self.events)-aligned,voice_lock=self.voice,alignment_lock=self.alignment,raw_stage='provider PCM16 before pause edits',events=self.events)
        report['recovery']=rr
        origin=wrapped.original_aligner
        if isinstance(origin,VerifiedTokenReplay):origin=origin.original_aligner
        if isinstance(origin,ParaformerAnchorAligner):report['aligner_hashes']=HASHES
        # Only the new canonical speech report in fresh work; not the checkpoint or upstream source.
        tmp=p.with_name(p.name+'.recovery.tmp');req(not tmp.exists(),'existing work receipt temporary');save_json(tmp,report);os.replace(tmp,p);return rr

class VerifiedTokenReplay:
    """Replay ORIGINAL observed token times only for the exact signed receipt + exact
    edited PCM16 + identical cue inventory and words. Recompute boundaries using the
    current measured algorithm. No reference words are substituted for observations.
    The supplied allowed SHA must be from the already verified immutable artifact;
    do not take it from an untrusted sidecar or use for differently edited audio.
    """
    def __init__(self,path,allowed_receipt_sha,underlying,*,expected_lid,strict=False):
        from continuous_voice import HASHES
        p=Path(path);checkedsha(allowed_receipt_sha,'pin the received official report')
        req(p.is_file() and not p.is_symlink() and p.stat().st_size<30_000_000 and dig(p.read_bytes())==allowed_receipt_sha,'untrusted prior token receipt')
        s=load(p);req(s.get('schema')=='v3-continuous-narration-evidence/1' and s.get('human_listened') is False and s['aligner_hashes']==HASHES and s.get('all_cues_aligned') is True,
             'unrecognized acoustic evidence or different recognizer')
        self.source=allowed_receipt_sha;self.basis=underlying.basis;self.original_aligner=underlying
        req(s['id']==expected_lid and type(s['sample_rate'])==int,'archived receipt lesson or audio rate mismatch')
        self.lid=s['id'];self.rate=s['sample_rate'];self.strict=strict;self.groups={tuple(g['cues']):g for g in s['groups']}
        req(len(self.groups)==len(s['groups']) and [i for g in s['groups'] for i in g['cues']]==list(range(1,s['all_cues']+1)),'bad archived cue coverage')
        self.replayed=0;self.fresh=0
    def align(self,y,rate,rows):
        from continuous_voice import acoustic_boundaries,norm
        ids=tuple(r['cue'] for r in rows);g=self.groups.get(ids);pcm=aspcm(y,rate)
        if g and g['end_sample']-g['start_sample']==len(pcm) and self.rate==rate and g['pcm16_sha256']==dig(pcm.tobytes()) and norm(g['text'])==''.join(norm(r['speech']) for r in rows):
            obs=g['token_timestamps'];req(bool(obs),'no archived observed token evidence')
            cuts,ev=acoustic_boundaries(rows,[v['token'] for v in obs],[float(v['onset']) for v in obs],len(pcm),rate,audio=y)
            ev['observed_token_replay']={'source_receipt_sha256':self.source,'source_lesson':self.lid,'edited_pcm_sha256':g['pcm16_sha256'],'original_provider_reused_times':True,'newly_decoded':False}
            self.replayed+=1;return cuts,ev
        if self.strict:raise ValueError('no matching signed observation for the actual PCM and cue words; refusing invented timing')
        self.fresh+=1;return self.original_aligner.align(y,rate,rows)
