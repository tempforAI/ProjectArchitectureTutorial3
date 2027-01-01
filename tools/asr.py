"""Independent machine listening check. CER is a review aid, not proof of tone or naturalness."""
import argparse, difflib, json, re, subprocess, unicodedata
from pathlib import Path
import numpy as np
import sherpa_onnx as so
def norm(t):
    t=unicodedata.normalize("NFKC",t).lower()
    return "".join(c for c in t if c.isalnum())
def distance(a,b):
    row=list(range(len(b)+1))
    for i,c in enumerate(a,1):
        nxt=[i]
        for j,d in enumerate(b,1):
            nxt.append(min(row[j]+1,nxt[-1]+1,row[j-1]+(c!=d)))
        row=nxt
    return row[-1]
def run(out,id,model):
    tm=json.loads((out/'timing.json').read_text());rate=tm['sample_rate']
    samples=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',str(out/(id+'.mp4')),'-map','0:a:0','-ac','1','-ar',str(rate),'-f','s16le','-'])
    samples=np.frombuffer(samples,'<i2').astype('float32')/32768
    rec=so.OfflineRecognizer.from_paraformer(tokens=str(model/'tokens.txt'),paraformer=str(model/'model.int8.onnx'),num_threads=2)
    outrows=[]
    for j,row in enumerate(tm['lines']):
        s=rec.create_stream();s.accept_waveform(rate,samples[row['start_sample']:min(len(samples),row['end_sample']+int(.035*rate))]);rec.decode_stream(s)
        observed=s.result.text; expected=row['caption']
        n=norm(expected);e=distance(n,norm(observed));outrows.append({'cue':j+1,'caption':expected,'recognized':observed,'chars':len(n),'edits':e,'review':e>max(2,len(n)*.22)})
    total=sum(v['chars'] for v in outrows);edits=sum(v['edits'] for v in outrows);record={'tool':'sherpa-onnx paraformer zh small 2024-03-09','id':id,'screening_only':True,'human_listened':False,'note':'同音词、数字书写及英文简称可能导致误报；命中不证明声调或人类听感。','edits':edits,'chars':total,'raw_character_error_rate':round(edits/max(1,total),4),'high_review_count':sum(v['review'] for v in outrows),'cues':outrows}
    (out/(id+'.asr.json')).write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:record[k] for k in ['id','edits','chars','raw_character_error_rate','high_review_count']},ensure_ascii=False),flush=True)
    for row in outrows:
        if row["review"]: print("V3_ASR_REVIEW "+json.dumps({"id":id,**row},ensure_ascii=False),flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--id',required=True);p.add_argument('--model',type=Path,required=True);a=p.parse_args();run(a.out,a.id,a.model)
