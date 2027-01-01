"""Continuous Mandarin narration; timestamps are acoustic anchors, not estimated reading time.
The TTS adapter returns (mono_float_wave, sample_rate) for a whole semantic group.
Only the synthesized speech input may be normalized. Captions/scene/beat remain untouched.
"""
from __future__ import annotations
from collections import Counter
from pathlib import Path
import hashlib,json,math,os,re,tempfile,unicodedata,wave
import numpy as np
from functools import lru_cache
@lru_cache(maxsize=8192)
def _phones(c):
    if not ('\u3400'<=c<='\u9fff'):return frozenset()
    from pypinyin import pinyin,Style
    return frozenset(pinyin(c, style=Style.NORMAL,heteronym=True)[0])
def equivalent(a,b):return a==b or bool(_phones(a) & _phones(b))

ALIGN_REV="def027084691107096b5ebba69785756d63de6c5"
HASHES={"model.int8.onnx":"f36a0433bcf096bd6d6f11b80a3ac8bed110bdca632fe0d731df8d1a84475945","tokens.txt":"59aba8873a2ed1e122c25fee421e25f283b63290efbde85c1f01a853d83cb6e6"}
BASIS="continuous paragraph audio > Paraformer lexical token onsets > monotone text alignment; zero estimated-duration cuts"
def need(value,message):
    if not value: raise ValueError(message)
def sha(b):return hashlib.sha256(b).hexdigest()
def write_json(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")
def digest_file(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        while chunk:=f.read(1024*1024):h.update(chunk)
    return h.hexdigest()
def norm(s):
    s=unicodedata.normalize("NFKC",s).casefold()
    return "".join(c for c in s if c.isalnum())
def splits(s):
    # Keep closing quotation marks in the sentence they belong to.
    return [m.group(0).strip() for m in re.finditer(r'[^。！？；!?;\n]+[。！？；!?;]*[”’」』）】]*',s.strip()) if m.group(0).strip()]
def raw_pairs(beat):
    c=beat["say"];v=beat.get("speech",c);a=splits(c);b=splits(v)
    if len(a)!=len(b) or "".join(a)!=c.strip() or "".join(b)!=v.strip():return [(c,v)]
    return list(zip(a,b))
def cue_rows(lesson,pair_fn=raw_pairs):
    rows=[]
    for si,s in enumerate(lesson["scenes"]):
        for bi,beat in enumerate(s["beats"]):
            pairs=pair_fn(beat)
            need("".join(x[0].strip() for x in pairs).replace(" ","")==beat["say"].strip().replace(" ",""),"caption split lost characters")
            for caption,speech in pairs:
                need(norm(caption) and norm(speech),"empty spoken cue")
                rows.append(dict(cue=len(rows)+1,scene=si,beat=bi,caption=caption,speech=speech,focus=beat['focus'],
                    transfer=[beat["from"],beat["to"]] if "from" in beat and "to" in beat else None))
    return rows
def group_plan(rows,target=95,cap=152,max_cues=7):
    """Balance natural paragraphs without using character count to time even one caption."""
    need(10<=target<=cap<=650 and max_cues>=2,"invalid grouping settings");out=[]
    for scene in sorted(set(r["scene"] for r in rows)):
        rr=[r for r in rows if r["scene"]==scene]
        n=len(rr); dp=[(float("inf"),None)]*(n+1);dp[0]=(0,None)
        for j in range(1,n+1):
            for k in range(max(0,j-max_cues),j):
                length=sum(len(norm(r["speech"])) for r in rr[k:j])
                if length>cap and j-k>1:continue
                cost=(length/target-1)**2 + (2.3 if j-k==1 and n>1 else 0)
                if j<n:
                    if rr[j-1]["beat"]==rr[j]["beat"]:cost+=.7
                    if rr[j-1]["speech"].rstrip("”’」』").endswith(("?","？")):cost+=.65
                    if rr[j]["speech"].startswith(("因为","换句话说","也就是","而是","比如","但是","所以","它指")):cost+=.25
                val=dp[k][0]+cost
                if val<dp[j][0]:dp[j]=(val,k)
        pieces=[];j=n
        while j:
            k=dp[j][1];need(k is not None,"cannot construct safe paragraph group");pieces.append(rr[k:j]);j=k
        out.extend(reversed(pieces))
    need([r["cue"] for g in out for r in g]==[r["cue"] for r in rows],"grouping reordered or lost a cue");return out

def text_alignment(reference,observed):
    """Exact global dynamic-programming alignment, including insertions, substitutions and deletions."""
    n=len(reference);m=len(observed);need(0<n<1600 and 0<m<2000,"invalid lexical unit count")
    prev=[3*j for j in range(m+1)];back=[bytearray([2])*(m+1)]
    for i,rc in enumerate(reference,1):
        curr=[i*3]+[0]*m;bs=bytearray(m+1);bs[0]=1
        for j,ac in enumerate(observed,1):
            opts=(prev[j-1]+(0 if rc==ac else 1 if equivalent(rc,ac) else 3),prev[j]+3,curr[j-1]+3)
            v=min(opts);curr[j]=v;bs[j]=opts.index(v)
        prev=curr;back.append(bs)
    pairs={};diagonal={};raw_edits=0;i=n;j=m
    while i or j:
        q=back[i][j]
        if q==0:
            diagonal[i-1]=j-1
            if equivalent(reference[i-1],observed[j-1]):pairs[i-1]=j-1
            raw_edits+=int(reference[i-1]!=observed[j-1])
            i-=1;j-=1
        elif q==1:i-=1;raw_edits+=1
        else:j-=1;raw_edits+=1
    return pairs,diagonal,raw_edits
class ParaformerAnchorAligner:
    basis=BASIS
    def __init__(self,model_dir,threads=2):
        import sherpa_onnx as so
        m=Path(model_dir)
        for name,d in HASHES.items():need(digest_file(m/name)==d,"incorrect timestamp model "+name)
        self.rec=so.OfflineRecognizer.from_paraformer(tokens=str(m/"tokens.txt"),paraformer=str(m/"model.int8.onnx"),num_threads=threads)
    def observe(self,x,rate):
        stream=self.rec.create_stream();stream.accept_waveform(rate,np.asarray(x,np.float32));self.rec.decode_stream(stream)
        res=stream.result
        return list(res.tokens),list(res.timestamps)
    def align(self,x,rate,rows):
        tokens,times=self.observe(x,rate)
        return acoustic_boundaries(rows,tokens,times,len(x),rate,audio=x)

def acoustic_boundaries(rows,tokens,times,n,rate,audio=None):
    """Place boundaries only at a real next-cue token onset. Fail on uncertain boundary.
    A missing leading character can instead use preceding + succeeding reliable text
    anchors and an observed low-energy interval in that interval (not linear interpolation).
    Native provider durations can be supplied by a different aligner implementing align().
    """
    need(len(tokens)==len(times)>0 and n>0,"no real token timestamps")
    need(all(0<=t<n/rate+.025 and math.isfinite(t) for t in times) and all(a<=b for a,b in zip(times,times[1:])),"non-monotone timestamp model evidence")
    refparts=[norm(r["speech"]) for r in rows];ref="".join(refparts);observed="";time_map=[];token_map=[]
    for k,(tok,t) in enumerate(zip(tokens,times)):
        chars=norm(tok);observed+=chars;time_map.extend([t]*len(chars));token_map.extend([k]*len(chars))
    matches,diagonal,edits=text_alignment(ref,observed)
    need(edits/max(len(ref),len(observed))<=.45 and len(matches)/max(len(ref),len(observed))>=.62,"paragraph differs substantially from synthesized text")
    bounds=[0];ev=[];base=0
    for j,part in enumerate(refparts):
        hit=[(i,matches[base+i]) for i in range(len(part)) if base+i in matches]
        need(len(hit)>=max(1,math.ceil(.40*len(part))),"low lexical coverage at cue "+str(rows[j]["cue"]))
        record=dict(cue=rows[j]["cue"],exact_matched_units=sum(1 for i,k in hit if part[i]==observed[k]),lexical_or_homophone_matched_units=len(hit),reference_units=len(part),reference_text=part,
            first_match=hit[0][0],last_match=hit[-1][0],spoken_start_index=base,source="paragraph edge" if j==0 else "real matched token onset", 
            first_matched_token=tokens[token_map[hit[0][1]]],first_matched_onset=round(time_map[hit[0][1]],4))
        if j:
            # An exact acoustically anchored cue prefix; reject late matches rather than timing by length.
            good=hit[0][0]==0 and ((len(hit)>1 and hit[1][0]<=3) or len(part)<=3)
            if good:
                first=hit[0][1]
                if part[0]!=observed[first]:record["source"]="homophone token onset with matched right context"
            else:
                # A misrecognized prefix: even the substitute must have an observed token
                # onset. Prove its position with immediate correct context on *both* sides.
                prior=[(a,matches[a]) for a in range(max(0,base-4),base) if a in matches]
                first=diagonal.get(base)
                supported=(first is not None and len(prior)>=2 and prior[-1][0]==base-1 and
                           prior[-1][1]==first-1 and hit[0][0]<=2 and hit[0][1]-first==hit[0][0] and
                           len(hit)>=3 and hit[1][0]<=4)
                if supported:record["source"]="actual substituted token onset bracketed by matched left and right context"
                else:
                    need(audio is not None and prior and hit[0][0]<=3,"unanchored cue onset "+str(rows[j]["cue"]))
                    # Evidence-informed boundary: search only BETWEEN matched words on both
                    # sides for a unique acoustic breath, not any fixed/proportional reading time.
                    left=prior[-1][1];right=hit[0][1]
                    lo=round(time_map[left]*rate);hi=round(time_map[right]*rate)
                    need(.1*rate<hi-lo<1.85*rate,"unbounded word bracket at cue "+str(rows[j]["cue"]))
                    step=max(1,round(.01*rate));vals=[]
                    for p in range(lo,hi-step+1,step):
                        vals.append(float(np.sqrt(np.mean(audio[p:p+step]**2))))
                    runs=[];begin=None
                    for u,z in enumerate(vals+[1.]):
                        if z<.006 and begin is None:begin=u
                        if z>=.006 and begin is not None:
                            if u-begin>=6:runs.append((u-begin,begin,u))
                            begin=None
                    runs.sort(reverse=True)
                    need(runs and (len(runs)==1 or runs[0][0]>=runs[1][0]*1.7),"no unique acoustic breath at cue "+str(rows[j]["cue"]))
                    length,bb,ee=runs[0];edge=lo+ee*step
                    # Breath must lead to actual subsequent voiced content near a decoded token,
                    # not a late silence inside an incorrectly synthesized/stalled cue.
                    candidates=[k for k in range(left+1,right+1) if k==0 or token_map[k-1]!=token_map[k]]
                    hit_near=[k for k in candidates if abs(time_map[k]-edge/rate)<=.19]
                    need(hit_near and edge>bounds[-1]+.15*rate,"no measured next onset near unique breath")
                    first=min(hit_near,key=lambda k:abs(time_map[k]-edge/rate))
                    record.update(source="quiet-to-voiced transition between nearest lexical anchors",bracket_start=round(lo/rate,4),bracket_end=round(hi/rate,4),breath_end_sample=edge,breath_ms=round(length*step*1000/rate))
            k=token_map[first]
            need(first==0 or token_map[first-1]!=k,"cue starts inside unresolved ASR subword")
            boundary=record.get("breath_end_sample",min(n-1,round(time_map[first]*rate)))
            # A recognizer occasionally fires a first token on the last syllable of the
            # previous cue, before a substantial audible break. Recover only when a second
            # lexical anchor *and* the actual pause-to-voice transition give evidence.
            if audio is not None and len(hit)>1 and hit[0][0]==0 and hit[1][0]==1 and hit[1][1]>hit[0][1]+1:
                right=round(time_map[hit[1][1]]*rate)
                if .35*rate<right-boundary<1.25*rate:
                    hop=round(rate*.01);runs=[];start=None
                    for p in range(boundary,right+hop,hop):
                        quiet=(p+hop<right and np.sqrt(np.mean(audio[p:p+hop]**2))<.006)
                        if quiet and start is None:start=p
                        if not quiet and start is not None:
                            if p-start>=.14*rate:runs.append((start,p))
                            start=None
                    if len(runs)==1 and right-runs[0][1]>.06*rate:
                        ss,ee=runs[0]
                        events=[k for k in range(hit[0][1]+1,hit[1][1]) if abs(time_map[k]-ee/rate)<.16]
                        if events:
                            boundary=ee;record.update(source="corrected early repeated ASR token using measured pause and next observed token",breath_end_sample=ee,breath_ms=round(1000*(ee-ss)/rate))
            # When a lexical token's frame fires late, prefer the measured end of an
            # immediately preceding substantial pause. No detected pause = leave the
            # lexical timestamp untouched (do not search for a convenient arbitrary dip).
            if audio is not None and "breath_end_sample" not in record:
                hop=max(1,round(.005*rate)); low=max(bounds[-1]+int(.15*rate),boundary-round(.43*rate))
                hi=min(n,boundary+round(.045*rate));window=audio[low:hi]
                levels=np.array([float(np.sqrt(np.mean(window[k:k+hop]**2))) for k in range(0,len(window)-hop+1,hop)])
                if len(levels)>25:
                    threshold=max(.002,min(.007,.045*float(np.max(levels))));quiet=levels<threshold
                    spans=[];begin=None
                    for k2,z in enumerate(np.r_[quiet,False]):
                        if z and begin is None:begin=k2
                        if not z and begin is not None:
                            # Light initial consonants may last 35–65ms before the vowel.
                            # Keep the measured onset, do not snap forward into the vowel.
                            if k2-begin>=15 and k2+6<=len(levels) and np.max(levels[k2:min(k2+13,len(levels))])>=threshold*2.5:
                                edge=low+k2*hop
                                if boundary-round(.28*rate)<=edge<=boundary+round(.015*rate):
                                    spans.append((edge,k2-begin))
                            begin=None
                    if len(spans)==1:
                        edge,frames=spans[0]
                        record.update(original_lexical_anchor_sample=boundary,voicing_onset_sample=edge,
                            measured_preceding_quiet_ms=round(frames*hop*1000/rate,2),onset_refinement="observed 5ms frame RMS transition")
                        boundary=edge
            record.update(chosen_actual_token=tokens[k],chosen_token_onset=round(time_map[first],4),boundary_sample=boundary);need(bounds[-1]+int(.15*rate)<boundary,"overlap or implausibly short acoustic span");bounds.append(boundary)
        ev.append(record);base+=len(part)
    need(n-bounds[-1]>=.15*rate,"missing final spoken cue")
    return bounds,dict(token_timestamps=[{"token":tok,"onset":round(t,5)} for tok,t in zip(tokens,times)],recognized_units=observed,
            edit_distance=edits,reference_units=len(ref),boundary_evidence=ev)

def cached_synthesizer(fn,folder,signature):
    """Cache the uncut paragraph before alignment; a failed align need not regenerate it.
    The caller pins every influence on generation including converter/weight SHA, voice,
    generation/normalization settings and precision in a separate stable signature.
    No shell execution; every local cache entry is bound to full text and cue context.
    """
    need(bool(signature),"cache requires pinned model/voice/generation settings")
    folder=Path(folder);folder.mkdir(exist_ok=True,parents=True)
    def cached(text,context):
        key=sha(json.dumps([signature,text,context],ensure_ascii=False,sort_keys=True,separators=(",",":")).encode())
        dst=folder/(key+".npz")
        if dst.is_file():
            with np.load(dst,allow_pickle=False) as f:
                x=f["samples"];rate=int(f["rate"])
                need(str(f["key"])==key and str(f["sha256"])==sha(x.tobytes()) and x.ndim==1,"corrupt segment cache")
                return x,rate
        x,rate=fn(text,context);x=np.asarray(x)
        need(x.ndim==1 and x.dtype.kind in "fi" and x.size>0 and np.isfinite(x).all() and 8000<=rate<=96000,"invalid synthesized cache record")
        with tempfile.NamedTemporaryFile(dir=folder,suffix=".npz",delete=False) as tmp:
            name=tmp.name
            try:
                np.savez(tmp,samples=x,key=key,rate=int(rate),sha256=sha(x.tobytes()))
                tmp.flush();os.fsync(tmp.fileno())
            except BaseException:
                os.unlink(name);raise
        os.replace(name,dst)
        return x,rate
    return cached

def stamp(sample,rate):
    ms=round(sample*1000/rate);return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"
def narrate(lesson,synthesizer,aligner,work,*,model,speaker,pair_fn=raw_pairs,target=95,cap=152,max_cues=7,planned_groups=None):
    """synthesizer(text,context)->(mono float [-1,1] or signed PCM16 array,rate).
    Caller owns provider provenance and its chosen voice. No music or external audio sources.
    """
    work=Path(work);work.mkdir(exist_ok=True,parents=True)
    lid=lesson["id"];outputs=[work/"speech.wav",work/"timing.json",work/(lid+".srt"),work/(lid+".speech.json")]
    need(all(not p.exists() for p in outputs),"voice outputs already exist")
    rows=cue_rows(lesson,pair_fn);grouped=group_plan(rows,target=target,cap=cap,max_cues=max_cues) if planned_groups is None else planned_groups
    need(all(isinstance(g,list) and g for g in grouped) and [r for group in grouped for r in group]==rows,"explicit grouping altered or omitted a reviewed cue")
    records=[];lines=[];parts=[];pos=0;rate=None
    for gi,group in enumerate(grouped):
        # Preserve original internal punctuation and let synthesizer decide its phrasing.
        parts_text=[r["speech"].strip() for r in group];text="".join((s if j==len(group)-1 or re.search(r'[，。！？；：,.!?;:…][”’」』]*$',s) else s+"。") for j,s in enumerate(parts_text))
        need(norm(text)=="".join(norm(x) for x in parts_text),"paragraph join altered spoken words")
        ctx={"id":lid,"group":gi,"cues":[r["cue"] for r in group],"scene":group[0]["scene"],"capture_text_sha256":sha(text.encode())}
        x,fs=synthesizer(text,ctx);x=np.asarray(x);need(x.dtype==np.int16 or x.dtype.kind=="f","unexpected waveform dtype")
        if x.dtype==np.int16:pcm=x.astype("<i2",copy=False);y=pcm.astype(np.float32)/32768
        else:
            need(np.isfinite(x).all() and np.max(abs(x))<=1.01,"nonfinite or clipped source waveform");pcm=np.rint(np.clip(x,-1,32767/32768)*32768).astype("<i2");y=pcm.astype(np.float32)/32768
        need(y.ndim==1 and 8000<=fs<=96000 and (rate is None or fs==rate) and len(y)>.3*fs and np.max(abs(y))>.025,"bad or silent paragraph")
        rate=fs;cuts,receipt=aligner.align(y,fs,group)
        need(len(cuts)==len(group) and len(receipt["boundary_evidence"])==len(group) and all(e["cue"]==r["cue"] for e,r in zip(receipt["boundary_evidence"],group)) and cuts[0]==0 and all(isinstance(c,int) for c in cuts) and all(b>a for a,b in zip(cuts,cuts[1:])) and cuts[-1]<len(pcm),"incomplete paragraph evidence")
        for row,a,b in zip(group,cuts,cuts[1:]+[len(pcm)]):
            lines.append({**row,"start_sample":pos+a,"end_sample":pos+b,"next_sample":pos+b,"paragraph":gi})
        records.append({**ctx,"text":text,"start_sample":pos,"end_sample":pos+len(pcm),"pcm16_sha256":sha(pcm.tobytes()),**receipt})
        parts.append(pcm);pos+=len(pcm)
    need(rate and len(lines)==len(rows) and [r["cue"] for r in lines]==list(range(1,len(rows)+1)),"incomplete assembled course")
    dtype=np.dtype("<i2");combined=np.concatenate(parts).astype(dtype,copy=False)
    with wave.open(str(outputs[0]),"wb") as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(rate);f.writeframes(combined.tobytes())
    write_json(outputs[1],dict(id=lid,model=model,speaker=speaker,alignment_basis=aligner.basis,sample_rate=rate,total_samples=pos,lines=lines))
    outputs[2].write_text("\n\n".join(f'{i}\n{stamp(r["start_sample"],rate)} --> {stamp(r["end_sample"],rate)}\n{r["caption"]}' for i,r in enumerate(lines,1))+"\n",encoding="utf8")
    report={"schema":"v3-continuous-narration-evidence/1","id":lid,"model":model,"speaker":speaker,"alignment_basis":aligner.basis,
         "aligner_hashes":HASHES if isinstance(aligner,ParaformerAnchorAligner) else None,"all_cues":len(rows),"all_cues_aligned":True,
         "all_spoken_text_retained":True,"retention_scope":"exact supplied synthesis-text lexical units, not a claim that each word was acoustically perfect",
         "continuous_paragraphs":len(records),"synthesis_calls":len(records),"groups_with_multiple_cues":sum(len(rec["cues"])>1 for rec in records),
         "inserted_silence_samples":0,"per_cue_audio_trimming":False,"human_listened":False,"wav_pcm16_sha256":sha(combined.tobytes()),
         "sample_rate":rate,"total_samples":pos,"groups":records}
    write_json(outputs[3],report);return report
