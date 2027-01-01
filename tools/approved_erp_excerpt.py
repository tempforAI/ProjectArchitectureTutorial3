"""Replay the exact two user-selected public ERP pilot paragraphs. No TTS,
ASR, guessed timings, lost captions, MP4 decoding or cross-lesson matching.
The approved segment is source lesson cues 2..9, not its opening or ending.
"""
from pathlib import Path
import copy,hashlib,io,json,stat,wave,zipfile
import numpy as np
from continuous_voice import HASHES,BASIS,cue_rows
from natural_voice_provider import EXPECTED,PAUSE_POLICY,reduce_excess_quiet
from paragraph_recovery import key,aspcm,save_json,load
from restore_production_cache import need,h,digest,REPO_ID
from restore_repair_cache import exactpairs,join,gitblob,VOICE
LID='ch02-05-soa-esb';RUN=53203091941;ID=18427716021
SOURCE='3cf5a1666b69183b34a09468f85d904d706213ad';SIZE=28840899;ARCHIVE='82b3e3113f81d0fd3310380f6172b2034ef406c7a1d587cd150d674c52f24b90'
FULL_WAV='4adb084d02f0e317984048ad7620104fb215ae3bf91323a32de8f732e39530da';FULL_PCM='afaa93bab01a50b31c37da710b975f0b6fc1f35e487667ba2ea97285ad522aba'
PART_RAW=('c5191d7540f93b0e916b9251eb23a9f89726de81aa5a5e102f6d768a1a5cd26c','dddd126ecd6bef1a5ed3da9fcbf4ee04f151f413c338a1565fae0cc0cba6421e')
PART_ED=('d365118a617cb9859441b5ff4211b21cb52f9d292b294e2cf20d13101183d415','8e48db99b16cf6a25f76a341c9b82939950acabc3f97dc9d781218435be62e97')
def pcm(b):
 with wave.open(io.BytesIO(b),'rb') as w:
    need((w.getframerate(),w.getnchannels(),w.getsampwidth(),w.getcomptype())==(24000,1,2,'NONE'),'not original 24kHz mono PCM')
    v=np.frombuffer(w.readframes(w.getnframes()),'<i2').copy();need(len(v)==w.getnframes(),'truncated original PCM');return v
def wavbytes(x):
 b=io.BytesIO()
 with wave.open(b,'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(24000);w.writeframes(x.astype('<i2',copy=False).tobytes())
 return b.getvalue()
class ApprovedERP:
 def __init__(self,archive,official,course):
    m=[v for v in official if v.get('id')==ID];need(len(m)==1,'approved official pilot not uniquely identified');m=m[0];wr=m['workflow_run']
    need(wr['id']==RUN and wr['head_sha']==SOURCE and wr['repository_id']==wr['head_repository_id']==REPO_ID and m['name']=='v3-voice-cadence-comparison' and not m['expired'] and m['size_in_bytes']==SIZE and m['digest']=='sha256:'+ARCHIVE,'wrong official user-selected ERP pilot')
    need(archive.is_file() and not archive.is_symlink() and archive.stat().st_size==SIZE and digest(archive)==ARCHIVE,'wrong archive bytes')
    coursebytes=course.read_bytes();need(gitblob(coursebytes)=='eacdab96ae2583a4872f309f9b49fe6729fe13d7','wrong actual source revision')
    lessons=[l for l in json.loads(coursebytes) if l['id']==LID];need(len(lessons)==1,'wrong ERP source')
    rr=cue_rows(lessons[0],exactpairs);need(len(rr)>10 and [r['cue'] for r in rr[:10]]==list(range(1,11)),'invalid real course row list')
    self.parts={};self.origin={'official_run':RUN,'source_sha':SOURCE,'official_artifact':ID,'official_artifact_sha256':ARCHIVE,'approved_excerpt_wav_sha256':FULL_WAV,
        'approved_excerpt_pcm16_sha256':FULL_PCM,'source_group_count':2,'source_model':EXPECTED['id'],'stock_voice':EXPECTED['speaker'],'original_technical_voice_parameters':EXPECTED,
        'historical_acoustic_model':HASHES,'scope':'User selected the 45.111s ERP excerpt; this does not state approval of an entire course or other speech.'}
    with zipfile.ZipFile(archive) as z:
        seen={}
        for name in z.infolist():
            if name.filename.startswith(LID+'/') and not name.is_dir():
                need(name.filename not in seen and stat.S_IFMT(name.external_attr>>16) in (0,stat.S_IFREG) and 0<name.file_size<16_000_000,'invalid official ERP member')
                seen[name.filename]=name
        def get(n):return z.read(seen[LID+'/'+n])
        prov=json.loads(get('provider.json'));report=json.loads(get(LID+'.speech.json'));tm=json.loads(get('timing.json'));sc=json.loads(get('source-cues.json'));total=get('new-edited.wav')
        need(h(total)==FULL_WAV and h(get('speech.wav'))==FULL_WAV and prov['provider']==EXPECTED and prov['synthesis_calls']==2 and
             report['model']==EXPECTED['id'] and report['speaker']==EXPECTED['speaker'] and report['aligner_hashes']==HASHES and report['alignment_basis']==BASIS and
             report['sample_rate']==tm['sample_rate']==24000 and report['total_samples']==tm['total_samples']==1082664 and report['wav_pcm16_sha256']==FULL_PCM and len(report['groups'])==2 and len(tm['lines'])==len(sc)==8,'not confirmed ERP voice, asset or clock')
        self.full=pcm(total);need(h(self.full.tobytes())==FULL_PCM and len(self.full)==1082664 and prov['provider']['seed']==20270101,'original approved PCM or actual seed differs')
        raw_parts=[]
        for k,g in enumerate(report['groups']):
            oldids=list(range(4*k+1,4*k+5));ids=tuple(i+1 for i in oldids);real=[rr[i-1] for i in ids];oldrows=[tm['lines'][i-1] for i in oldids];p=prov['groups'][k]
            need(g['cues']==oldids and g['group']==k and g['scene']==0 and all(r['scene']==0 for r in real) and g['text']==p['input_text']==join(real) and h(g['text'].encode())==g['capture_text_sha256'] and p['cue_context']['capture_text_sha256']==g['capture_text_sha256'],'ERP paragraph text/group differs')
            for old,r,ix in zip(oldrows,real,oldids):
                need(old['cue']==ix and sc[ix-1]['cue']==ix and old['caption']==r['caption']==sc[ix-1]['caption'] and old['speech']==r['speech'],'not exactly matching actual course caption/speech')
            raw=pcm(get(f'raw-group-{k}.wav'));ed=pcm(get(f'edited-group-{k}.wav'));y,pause=reduce_excess_quiet(raw.astype(np.float32)/32768,24000)
            need(len(raw)==(551040,549120)[k] and len(ed)==(541464,541200)[k] and
                 h(raw.tobytes())==PART_RAW[k] and h(ed.tobytes())==g['pcm16_sha256']==PART_ED[k] and np.array_equal(aspcm(y,24000),ed) and
                 pause==p['pause_reduction'] and pause['policy']==PAUSE_POLICY and np.array_equal(self.full[g['start_sample']:g['end_sample']],ed),'approved raw/edited samples or pause policy differ')
            cuts=[r['start_sample']-g['start_sample'] for r in oldrows];ev={v:copy.deepcopy(g[v]) for v in ('token_timestamps','recognized_units','edit_distance','reference_units','boundary_evidence')}
            need(cuts[0]==0 and len(cuts)==4 and all(a<b for a,b in zip(cuts,cuts[1:])) and oldrows[-1]['end_sample']==g['end_sample'] and
                [e['cue'] for e in ev['boundary_evidence']]==oldids and all(e['boundary_sample']==cut for e,cut in zip(ev['boundary_evidence'][1:],cuts[1:])) and
                all(0<=e['onset']<len(ed)/24000+.025 for e in ev['token_timestamps']) and all(a['onset']<=b['onset'] for a,b in zip(ev['token_timestamps'],ev['token_timestamps'][1:])),'old acoustic or caption clock corrupt')
            for e,i in zip(ev['boundary_evidence'],ids):e['source_pilot_cue']=e['cue'];e['cue']=i
            proof={**self.origin,'source_pilot_cues':oldids,'original_course_cues':list(ids),'pilot_group':k,'raw_pcm_sha256':PART_RAW[k],'edited_pcm_sha256':PART_ED[k],
              'original_group_evidence_sha256':key(g),'original_relative_cuts':cuts,'original_token_timestamps_sha256':key(g['token_timestamps']),'new_model_calls':0,'new_asr_calls':0,'historical_cuts_and_tokens_preserved':True}
            ev['human_selected_erp_archive_replay']=proof
            self.parts[ids]=(raw,ed,real,cuts,ev,proof);raw_parts.append(raw)
        need(np.array_equal(np.concatenate(raw_parts),pcm(get('new-raw.wav'))) and prov['input_text']==''.join(g['text'] for g in report['groups']),'archived raw or text order differs')
 def wrap_raw(self,normal):
    """Use inside candidate PCM cache, outside measured actual model call counter."""
    def call(t,ctx):
        block=self.parts.get(tuple(ctx['cues'])) if ctx.get('id')==LID else None
        if block is None:return normal(t,ctx)
        raw,ed,rows,cuts,ev,proof=block
        need(ctx.get('seed',20270101)==20270101 and ctx.get('scene')==0 and t==join(rows) and ctx['capture_text_sha256']==h(t.encode()) and 'recovery_variant' not in ctx,'cannot substitute another take for exact approved ERP source')
        return raw.astype(np.float32)/32768,24000
    return call
 def wrap_alignment(self,bank,checked):
    """Wrap an official-history or normal bank aligner; the two confirmed
    groups alone use the pilot cuts. Keep bank.attach_receipt unmodified."""
    source=self
    class ApprovedOrOther:
        basis=checked.basis;original_aligner=checked.original_aligner
        def align(self,y,rate,rows):
            ids=tuple(r['cue'] for r in rows);block=source.parts.get(ids) if bank.lid==LID else None
            if block is None:return checked.align(y,rate,rows)
            ctx=bank.prev;raw,ed,real,cuts,ev,proof=block
            need(ctx and 'alignment_key' not in ctx and ctx['cues']==list(ids) and ctx['raw_pcm_sha256']==proof['raw_pcm_sha256'] and ctx['generation_controls']=={'seed':20270101} and ctx['variant'] is None and bank.voice==VOICE and rate==24000 and
                 all(x['cue']==r['cue'] and x['speech']==r['speech'] and x['caption']==r['caption'] for x,r in zip(rows,real)) and np.array_equal(aspcm(y,rate),ed),'PCM/row/seed mismatch for immutable user-selected preimage')
            ident={'schema':'paragraph-token-evidence/1','lesson':bank.lid,'cues':list(ids),'alignment_lock':bank.alignment,'basis':self.basis,'actual_edited_pcm_sha256':proof['edited_pcm_sha256'],'rate':rate,
                'cue_source_sha256':key([{'cue':r['cue'],'text':r['speech'],'caption':r['caption']} for r in rows])}
            sig=key(ident);p=bank.root/(sig+'.alignment.json');evidence={'cuts':list(cuts),'receipt':copy.deepcopy(ev)};r={'key':sig,'identity':ident,'evidence':evidence,'evidence_sha256':key(evidence)}
            if p.exists():need(load(p)==r,'existing current record conflicts with immutable approved cuts')
            else:save_json(p,r)
            ctx.update(alignment_key=sig,alignment_reused=True,edited_pcm_sha256=proof['edited_pcm_sha256'],approved_erp_raw_and_cuts=proof)
            return list(cuts),copy.deepcopy(ev)
    return ApprovedOrOther()
 def verify_native(self,wav_path,timing):
    """Run after assembling/terminal guard; the *PCM prefix/inset* can be
    bit-identical even though the final lossy AAC cannot be hash-identical."""
    need(timing.get('id')==LID,'wrong final lesson');rows=timing['lines'][1:9];need(len(rows)==8 and [z['cue'] for z in rows]==list(range(2,10)),'missing final ERP cues')
    a=rows[0]['start_sample'];b=rows[-1]['end_sample'];need(b-a==1082664 and all(x['end_sample']==y['start_sample'] for x,y in zip(rows,rows[1:])),'approved full-group sample clock changed')
    with wave.open(str(wav_path),'rb') as w:
        need((w.getframerate(),w.getnchannels(),w.getsampwidth())==(24000,1,2),'different final native encoding');w.setpos(a);ed=np.frombuffer(w.readframes(b-a),'<i2')
    need(len(ed)==1082664 and h(ed.tobytes())==FULL_PCM and h(wavbytes(ed))==FULL_WAV,'approved ERP excerpt not literally present')
    for r,cut in zip(rows,self.parts[(2,3,4,5)][3]+[541464+k for k in self.parts[(6,7,8,9)][3]]):need(r['start_sample']-a==cut,'remapped subtitle start differs')
    return {**self.origin,'start_sample_in_course':a,'end_sample_in_course':b,'native_samples_bit_identical':len(ed),'actual_source_cues':list(range(2,10)),'remapped_subtitle_times_identical':True,'not_claiming_lossy_aac_bit_identity':True}
