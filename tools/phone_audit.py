"""Audit actual phonemes/words emitted by the fixed Kokoro frontend.
This is not human listening and does not establish pronunciation or expressiveness.
"""
from __future__ import annotations
import argparse,json,re,subprocess,sys,tempfile
from pathlib import Path
import voice
SUSPECT=set("重行得长调为藏传应还结解强量乐角处朝背转数薄觉折似差供识率读模")
MARK="山顶"
def cases(lessons,ids):
    rows=[]
    for l in json.loads(lessons.read_text(encoding="utf-8")):
        if l["id"] not in ids:continue
        n=0
        for si,s in enumerate(l["scenes"]):
            for bi,b in enumerate(s["beats"]):
                for cap,speech in voice.paired(b):
                    n+=1
                    if not speech.endswith(("。","？","；","！","?",";","!")):speech+="。"
                    if MARK in speech:raise ValueError("ambiguous lexical marker")
                    if cap.startswith(tuple("”’）』」】》")):raise ValueError("orphan caption closing punctuation: "+l["id"])
                    rows.append({"id":l["id"],"cue":n,"scene":si,"beat":bi,"caption":cap,"speech":speech})
    return rows
def emit(lessons,model,ids):
    import sherpa_onnx as sk
    rows=cases(lessons,ids)
    k=sk.OfflineTtsKokoroModelConfig(model=str(model/"model.int8.onnx"),voices=str(model/"voices.bin"),tokens=str(model/"tokens.txt"),
        lexicon=str(voice.lecture_english_lexicon(model))+","+str(voice.lecture_lexicon(model)))
    t=sk.OfflineTts(sk.OfflineTtsConfig(model=sk.OfflineTtsModelConfig(kokoro=k,num_threads=1,debug=True)))
    for start in range(0,len(rows),60):
        phrase="啊。"+"".join(MARK+"。"+c["speech"] for c in rows[start:start+60])
        t.generate(text=phrase,sid=14,speed=.96,callback=lambda samples,progress:0)
def parse(path):
    rows=[];skipped=[];cur=None;previous=""
    for line in path.open(encoding="utf-8",errors="strict"):
        if "OOV word skipped" in line or "OOV character skipped" in line:
            skipped.append({"candidate_cue":len(rows), "frontend":line.strip()})
        if "Generate:506 Split it into" in line:cur=None;previous="";continue
        m=re.search(r"Lexicon matched: '([^']+)' -> '([^']*)'",line)
        if not m:continue
        w,ph=m[1],m[2].strip()
        if w=="顶" and previous=="山":
            if cur is not None:
                if cur[-1][0]!="山":raise ValueError("lexical marker mismatch")
                cur.pop()
            cur=[];rows.append(cur);previous="";continue
        if cur is not None:cur.append((w,ph))
        previous=w
    return rows,skipped
def han(x):return "".join(re.findall(r"[\u3400-\u9fff]",x))
def scan(lessons,model,ids,out,strict):
    source=cases(lessons,ids)
    with tempfile.TemporaryDirectory(prefix="v3-frontend-") as temp:
        log=Path(temp)/"frontend.log"
        with log.open("wb") as f:
            subprocess.run([sys.executable,str(Path(__file__).resolve()),"--lessons",str(lessons),"--model",str(model),"--ids",*ids,"--emit"],stdout=f,stderr=f,check=True,timeout=1800)
        rows,skipped=parse(log)
    if len(source)!=len(rows):raise ValueError(f"actual frontend cues {len(rows)} differs from source {len(source)}")
    result=[];lost=[];mismatch=[];deltas=[]
    for c,r in zip(source,rows):
        expected=han(c["speech"]);observed=han("".join(w for w,_ in r))
        it=iter(observed)
        covered=expected==observed or (bool(re.search("[0-9]",c["speech"])) and all(any(v==a for v in it) for a in expected))
        if expected!=observed:
            delta={"id":c["id"],"cue":c["cue"],"speech":c["speech"],"expected":expected,"observed":observed,"covered":covered}
            if covered:deltas.append(delta)
            else:lost.append(delta)
        actual_words={w for w,_ in r}
        matched=[{"word":w,"phones":p} for w,p in r if w in voice.OVERRIDES or w.lower() in voice.ENGLISH_OVERRIDES]
        for w,p in r:
            goal=voice.OVERRIDES.get(w,voice.ENGLISH_OVERRIDES.get(w.lower()))
            if goal is not None and goal!=p:mismatch.append({"id":c["id"],"cue":c["cue"],"word":w,"expected":goal,"actual":p})
        candidates=[{"word":w,"phones":p} for w,p in r if any(ch in SUSPECT for ch in w)]
        potential=[w for w in voice.OVERRIDES if w in c["speech"] and w not in actual_words]
        result.append({**c,"all_han_covered":covered,"contextual_tokens":matched,"polyphone_tokens":candidates,"possible_overlaps":potential})
    out.mkdir(parents=True,exist_ok=True)
    for lid in ids:
        part=[c for c in result if c["id"]==lid]
        if not part:raise ValueError("no actual phone scan for "+lid)
        bad=[s for s in skipped if 0<s["candidate_cue"]<=len(result) and result[s["candidate_cue"]-1]["id"]==lid]
        # Unknown segmentation position is not ignored; the batch global check below blocks publication.
        report={"id":lid,"schema":1,"all_cues":len(part),"model_sha256":voice.MODEL_SHA,
            "actual_oov_words_or_characters":len(bad),"all_expected_han_covered":all(c["all_han_covered"] for c in part),
            "contextual_token_matches":sum(len(c["contextual_tokens"]) for c in part),"human_listened":False,"cues":part}
        folder=out/lid;folder.mkdir(exist_ok=True)
        (folder/(lid+".phones.json")).write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    summary={"ids":ids,"cues":len(result),"oov":skipped,"missing_han":lost,"override_mismatches":mismatch,"numeric_deltas":deltas,
             "all_expected_han_covered":not lost,"human_listened":False,"method":"fixed model actual lexical debug trace, not the perceived acoustic voice"}
    (out/"frontend-summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"lessons":len(ids),"cues":len(result),"actual_oov":len(skipped),"missing_han":len(lost),"overrides_wrong":len(mismatch)},ensure_ascii=False),flush=True)
    if strict and (skipped or lost or mismatch):raise ValueError("actual frontend omitted text or differs; investigate the retained diagnostic")
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--lessons",type=Path,required=True);p.add_argument("--model",type=Path,required=True);p.add_argument("--ids",nargs="+",required=True);p.add_argument("--out",type=Path);p.add_argument("--emit",action="store_true");p.add_argument("--strict",action="store_true")
    a=p.parse_args()
    if a.emit:emit(a.lessons.resolve(),a.model.resolve(),a.ids)
    else:scan(a.lessons.resolve(),a.model.resolve(),a.ids,a.out,a.strict)
if __name__=="__main__":main()
