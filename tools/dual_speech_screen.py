"""Independent two-decoder content triage for continuous Mandarin teaching films.
It cannot verify natural prosody, exact pronunciation or human acceptance. A cross-engine
flag calls for review of the real audio. Paraformer Large and Small share a model family.
No reference is substituted for an observation. No file writes in screen().
"""
from __future__ import annotations
import collections,json,re,unicodedata
from functools import lru_cache
from pathlib import Path
import argparse
HAN=re.compile(r'^[\u3400-\u9fff]$')
ZH='零〇一二两三四五六七八九'
D=dict(zip(ZH,'001223456789'))
U={'十':10,'百':100,'千':1000,'万':10000,'亿':100000000}
PAT=re.compile(r'百分之(?:[零〇一二两三四五六七八九十百千万亿]+(?:点[零〇一二两三四五六七八九]+)?|\d+(?:[.点]\d+)?)|\d+(?:[.点]\d+)?%|\d+(?:[.点]\d+)?|[零〇一二两三四五六七八九十百千万亿]+(?:点[零〇一二两三四五六七八九]+)?|[a-z]|[\u3400-\u9fff]')
NUMUNITS=('毫秒','分钟','小时','个月','百分比','倍','成','秒','天','年','万','亿','人','台','次','笔','份','个','条','件','张','层','元','家','吨','行','列','页','种','块','套')
NEG=set('不没无未非勿莫仅只')
FILL={'嗯','呃','额','啊','呀','哦','哎','唉','哎呀','嗯嗯','呃呃'}
ALIAS={'tidb':('tiedb',),'redis':('瑞迪斯','雷迪斯'),'json':('jason',),'jsonb':('jasonb',),'nginx':('enginex',),'postgresql':('postgres',),'k8s':('kubernetes',)}
def req(v,e):
    if not v:raise ValueError(e)
def numeric(s):
    if s[0].isdigit():return s.replace('点','.')
    lhs,sep,rhs=s.partition('点')
    if not any(c in U for c in lhs):out=''.join(D[c] for c in lhs)
    else:
        total=sec=num=0
        for c in lhs:
            if c in D:num=int(D[c])
            elif c in '十百千':sec+=(num or 1)*U[c];num=0
            elif c=='万':total+=(sec+num)*10000;sec=num=0
            else:total=(total+sec+num)*100000000;sec=num=0
        out=str(total+sec+num)
    return out+('.'+''.join(D[c] for c in rhs) if sep else '')
def units(text):
    norm='';src=[]
    for i,c in enumerate(text):
        x=unicodedata.normalize('NFKC',c).casefold();norm+=x;src.extend([i]*len(x))
    out=[]
    for m in PAT.finditer(norm):
        s=m[0]
        if s.startswith('百分之'):k='#pct:'+numeric(s[3:])
        elif s.endswith('%'):k='#pct:'+numeric(s[:-1])
        else:k='#'+numeric(s) if s[0].isdigit() or s[0] in D or s[0] in U else s
        out.append((k,src[m.start()],src[m.end()-1]+1))
    return out
@lru_cache(maxsize=8192)
def phones(c):
    if not HAN.fullmatch(c):return frozenset()
    from pypinyin import pinyin,Style
    return frozenset(pinyin(c,style=Style.NORMAL,heteronym=True)[0])
@lru_cache(maxsize=8192)
def toned(c):
    if not HAN.fullmatch(c):return frozenset()
    from pypinyin import pinyin,Style
    return frozenset(pinyin(c,style=Style.TONE3,heteronym=True,neutral_tone_with_five=True)[0])
def numeric_readalike(src,obs,obs_unit,normalized_obs):
    """'时二次' and '十二次' have the very same heard numeric syllables.
    Check the original syllable string just before the aligned measure. Do not
    infer an alternative quantity from the last partial Arabic/Chinese fragment."""
    if obs_unit is None or obs_unit>=len(normalized_obs):return False
    before=obs[:normalized_obs[obs_unit][1]].rstrip()
    variants={src}
    if src.isdigit():
        digits="零一二三四五六七八九";variants.add(''.join(digits[int(t)] for t in src))
        value=int(src)
        if 10<=value<=99:
            ten,one=divmod(value,10);variants.add((digits[ten] if ten>1 else '')+'十'+(digits[one] if one else ''))
    for orig in variants:
        if not orig or not all(HAN.fullmatch(c) for c in orig):continue
        actual=before[-len(orig):]
        if len(actual)==len(orig) and all(x==y or bool(toned(x)&toned(y)) for x,y in zip(orig,actual)):return True
    return False
def sim(x,y):return x==y or bool(phones(x)&phones(y))
def trace(a,b):
    # A deletion is explicitly a reference unit with NO matched or substituted
    # observation. An unrelated substitution has a separate, weaker interpretation.
    n,m=len(a),len(b);req(n<1800 and m<2200,'overlong cue for content screen')
    prev=[3*j for j in range(m+1)];back=[bytearray([2])*(m+1)]
    for i,x in enumerate(a,1):
        curr=[i*3]+[0]*m;bs=bytearray(m+1);bs[0]=1
        for j,y in enumerate(b,1):
            opts=(prev[j-1]+(0 if x==y else 1 if sim(x,y) else 3),prev[j]+3,curr[j-1]+3)
            v=min(opts);curr[j]=v;bs[j]=opts.index(v)
        prev=curr;back.append(bs)
    idx=[None]*n;adds=collections.defaultdict(list);i=n;j=m
    while i or j:
        z=back[i][j]
        if z==0:idx[i-1]=j-1;i-=1;j-=1
        elif z==1:i-=1
        else:adds[i].append(j-1);j-=1
    return idx,{k:sorted(v) for k,v in adds.items()}
def runs(ix):
    out=[]
    for i in sorted(ix):
        if out and i==out[-1][-1]+1:out[-1].append(i)
        else:out.append([i])
    return out
def tight_text(s):return ''.join(x[0].replace('#','') for x in units(s))
def flattened_units(rows):
    chars=[];unit_indices=[]
    for i,r in enumerate(rows):
        term=r[0].replace('#','')
        chars.extend(term);unit_indices.extend([i]*len(term))
    return ''.join(chars),unit_indices
def surface_matches(text,rows,forms):
    """Literal Latin identifier boundaries; E R P and ERP become the same.
    Do not silently treat jsonb as positive evidence of json or sop as soap."""
    surface,ixmap=flattened_units(rows)
    for f in forms:
        for m in re.finditer(re.escape(f),surface):
            l,h=m.span()
            lo=ixmap[l];hi=ixmap[h-1]+1
            cstart,cend=rows[lo][1],rows[hi-1][2]
            if cstart and re.match('[a-zA-Z0-9]',text[cstart-1]):continue
            if cend<len(text) and re.match('[a-zA-Z0-9]',text[cend]):continue
            yield f,lo,hi
def review(caption,source,big,small):
    ref=units(source);br=units(big);sr=units(small);a=[x[0] for x in ref];b=[x[0] for x in br];c=[x[0] for x in sr]
    req(bool(a),'empty reference');bi,badd=trace(a,b);si,sadd=trace(a,c)
    good=lambda i:0<=i<len(a) and bi[i] is not None and si[i] is not None and sim(a[i],b[bi[i]]) and sim(a[i],c[si[i]])
    missing=lambda i:bi[i] is None and si[i] is None
    wrong=lambda i:(bi[i] is None or not sim(a[i],b[bi[i]])) and (si[i] is None or not sim(a[i],c[si[i]]))
    def anchors(lo,hi):
        left=[i for i in range(max(0,lo-3),lo) if good(i)]
        right=[i for i in range(hi,min(len(a),hi+3)) if good(i)]
        return left,right
    flags=[]
    def flag(kind,lo,hi,high=False,**extra):
        start=ref[lo][1] if lo<len(ref) else len(source);end=ref[hi-1][2] if hi>lo else start
        left,right=anchors(lo,hi)
        flags.append(dict(kind=kind,priority='high' if high else 'review',source_unit_range=[lo,hi],
            source_character_range=[start,end],source_fragment=source[start:end], 
            left_right_matched_units=[left,right],large_unit_positions=bi[lo:hi],small_unit_positions=si[lo:hi],**extra))
    flagged=set()
    for run in runs(i for i in range(len(a)) if HAN.fullmatch(a[i]) and missing(i)):
        if len(run)<4:continue
        lo,hi=run[0],run[-1]+1;left,right=anchors(lo,hi)
        stable=(bool(left) or lo==0) and (bool(right) or hi==len(a))
        flag('shared_contiguous_deletion',lo,hi,stable,han_count=len(run));flagged.update(run)
    for run in runs(i for i in range(len(a)) if HAN.fullmatch(a[i]) and wrong(i) and i not in flagged):
        if len(run)>=4:flag('unconfirmed_phrase_or_substitution',run[0],run[-1]+1,False,han_count=len(run))
    for i,key in enumerate(a):
        if key in NEG and wrong(i):
            left,right=anchors(i,i+1)
            # When both decoders agree on a contrary lexical item, retain which one.
            alt=b[bi[i]] if bi[i] is not None and si[i] is not None and b[bi[i]]==c[si[i]] else None
            if (left or i==0) and (right or i+1==len(a)):
                flag('polarity_or_exclusivity_check',i,i+1,(missing(i) or alt is not None),both_observed_as=alt)
        if not key.startswith('#') or not wrong(i):continue
        unit='percent' if key.startswith('#pct:') else next((u for u in NUMUNITS if source[ref[i][2]:].startswith(u)),None)
        if not unit:continue
        if unit=='percent':
            left,right=anchors(i,i+1)
            if not ((left or i==0) and (right or i+1==len(a))):continue
        elif i+1==len(a) or not good(i+1):continue
        alt=b[bi[i]] if bi[i] is not None and si[i] is not None and b[bi[i]]==c[si[i]] and b[bi[i]].startswith('#') else None
        if unit!='percent' and i+1<len(a):
            src=source[ref[i][1]:ref[i][2]]
            rb=numeric_readalike(src,big,bi[i+1],br);rs=numeric_readalike(src,small,si[i+1],sr)
            if rb and rs:continue
            if rb or rs:
                # One recognizer has a phonetic equivalent, so this is not two agreeing
                # contradictory readings. Keep only the weaker follow-up when useful.
                flag('single_decoder_numeric_uncertainty',i,i+1,False,measure=unit,canonical_quantity=key)
                continue
        flag('quantity_or_unit_check',i,i+1,bool(alt or missing(i)),measure=unit,canonical_quantity=key,both_observed_as=alt)
    # Compare insertions at the same position or one unit away (tokenizer ambiguity).
    inspected=set()
    for bpos,bix in badd.items():
        for spos,six in sadd.items():
            if abs(bpos-spos)>1:continue
            for p in range(len(bix)):
                for q in range(len(six)):
                    if p and q and sim(b[bix[p-1]],c[six[q-1]]):continue
                    k=0
                    while p+k<len(bix) and q+k<len(six) and sim(b[bix[p+k]],c[six[q+k]]):k+=1
                    if not k:continue
                    observed=b[bix[p]:bix[p+k-1]+1];obs=''.join(observed)
                    if not all(HAN.fullmatch(o) for o in observed):continue
                    filler=obs in FILL; near=''.join(a[max(0,bpos-max(k+4,14)):min(len(a),bpos+max(k+4,14))])
                    repeat=k>=4 and obs in near
                    if not (filler or repeat or k>=4):continue
                    key=(bpos,obs);left,right=anchors(bpos,bpos)
                    if key in inspected:continue
                    inspected.add(key);flag('shared_added_filler' if filler else ('shared_long_repetition' if repeat else 'shared_extra_phrase'),
                       bpos,bpos,(bool(left) or bpos==0) and (bool(right) or bpos==len(a)),inserted_fragment=obs,
                       paragraph_added_units=bix[p:p+k],aac_added_units=six[q:q+k],independently_aligned_boundaries=[bpos,spos])
    for term in sorted(set(re.findall(r'(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*(?:[./+-][A-Za-z0-9]+)*',caption))):
        key=tight_text(term);forms=(key,*ALIAS.get(key,()))
        if len(key)<2:continue
        locations=list(surface_matches(source,ref,forms))
        if not locations:
            # A new Chinese alias may be intentional; unknown pronunciation mappings must
            # not silently disappear from the audit or be given a made-up spoken index.
            i=caption.find(term)
            flags.append(dict(kind='technical_term_missing_synthesis_mapping',priority='review',term=term,
                     source_unit_range=None,source_character_range=None,source_fragment=None,
                     caption_character_range=[i,i+len(term)],warning='Caption term has no documented source pronunciation mapping; inspect the supplied speech text.'))
            continue
        for matched,l,h in locations:
            source_spelling=source[ref[l][1]:ref[h-1][2]]
            # If a distinct Chinese realization was explicitly requested, only its own
            # surface (or the exact canonical Latin name) counts. Spelling out the name
            # is likewise checked against actual letters, not any generic near-sounding name.
            if re.search(r'[\u3400-\u9fff]',matched): accepted=tuple(dict.fromkeys((key,matched)))
            elif re.fullmatch(r'(?i)[a-z](?:[ .,、-]+[a-z])+',source_spelling):accepted=(key,)
            else:accepted=forms
            if next(surface_matches(big,br,accepted),None) or next(surface_matches(small,sr,accepted),None):continue
            flag('technical_term_surface_unconfirmed',l,h,False,term=term,matched_synthesis_surface=matched,
                 warning='Approximate transliterations and separate letter names may be transcribed differently.')
    return flags
def screen(timing,speech,asr):
    lid=timing['id'];rows=timing['lines'];rate=timing['sample_rate'];n=len(rows);small=asr['cues'];groups=speech['groups']
    req(lid==speech['id']==asr['id'] and n==len(small)==speech['all_cues'] and n>0,'incompatible evidence')
    req(asr['screening_only'] is True and asr['human_listened'] is False and speech['human_listened'] is False,'unsupported acceptance claim')
    req([c for g in groups for c in g['cues']]==list(range(1,n+1)),'paragraph cue inventory mismatch')
    hits=[];counts=collections.Counter();high=0
    for g in groups:
        tokens=g['token_timestamps'];req(tokens and all(float(t['onset'])>=0 for t in tokens) and all(a['onset']<=b['onset'] for a,b in zip(tokens,tokens[1:])), 'missing monotone acoustic token evidence')
        for cue in g['cues']:
            r=rows[cue-1];obs=small[cue-1];req(r['cue']==obs['cue']==cue and r['caption']==obs['caption'],'cue identity differs')
            lo=(r['start_sample']-g['start_sample'])/rate;hi=(r['end_sample']-g['start_sample'])/rate
            # 65ms boundary tolerance for the paragraph recognizer; retain exact token indices.
            ii=[k for k,t in enumerate(tokens) if max(0.,lo-.065)<=t['onset']<hi-.027]
            raw=''.join(tokens[k]['token'].replace('@@','') for k in ii)
            flags=review(r['caption'],r['speech'],raw,obs['recognized'])
            if flags:
                counts.update(x['kind'] for x in flags);high+=sum(x['priority']=='high' for x in flags)
                hits.append(dict(cue=cue,at_seconds=round(r['start_sample']/rate,3),caption=r['caption'],synthesis_text=r['speech'],
                                paragraph_asr=raw,final_aac_cue_asr=obs['recognized'],para_token_index_range=[min(ii),max(ii)+1] if ii else [],flags=flags))
    return dict(schema='dual-asr-content-screen/1',id=lid,screening_only=True,human_listened=False,
        method='Independent recognition of paragraph PCM (Paraformer Large) and final AAC per cue (Paraformer Small). Same model family. Homophones and numeric forms normalized for screening; not pronunciation proofs.',
        limitation='Concordant recognizer errors remain possible. No flags is not human approval. Confirm high items against the audio or a separate controlled synthesis; never replace observed words with the reference.',
        thresholds=dict(consecutive_missing_han=4,shared_repetition_min_han=4,max_insertion_boundary_separation=1,recognizer_edge_tolerance_ms=65),
        cues_examined=n,flagged_cues=len(hits),high_priority_flags=high,other_review_flags=sum(counts.values())-high,counts=dict(counts),items=hits)
def main():
    p=argparse.ArgumentParser();p.add_argument('timing',type=Path);p.add_argument('speech',type=Path);p.add_argument('asr',type=Path);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    req(not a.out.exists(),'refusing to overwrite existing report');result=screen(*(json.loads(z.read_text(encoding='utf8')) for z in (a.timing,a.speech,a.asr)))
    a.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(json.dumps({k:v for k,v in result.items() if k!='items'},ensure_ascii=False))
if __name__=='__main__':main()
