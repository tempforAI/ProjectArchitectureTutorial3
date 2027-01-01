"""Actual b01-r1 intact group; default production wrapper only, no force, no TTS."""
import json,wave,hashlib
from pathlib import Path
import numpy as np
from continuous_voice import ParaformerAnchorAligner
from resegment_alignment import with_strict_segmented_retry,archived_hint
from strict_group_recovery import ProvisionalRecognizer
from direct_adjacent_repeat import anchored_repeat
from paragraph_recovery import aspcm
B=Path('/tmp/v3-full-recovery-53205759817');p=B/'tight-01r1';t=json.load(open(p/'target.json'));rr=t['rows']
with wave.open(str(p/'edited.wav'),'rb') as w:x=np.frombuffer(w.readframes(w.getnframes()),'<i2').astype(np.float32)/32768
need=lambda v: (_ for _ in ()).throw(ValueError('unexpected actual input/result')) if not v else None
need(hashlib.sha256(aspcm(x,24000).tobytes()).hexdigest()==t['raw']['edited'])
locator=archived_hint(x,24000,rr);need(locator['cue']==60 and locator['original_cache_artifact']==18430897614 and locator['original_run']==53208491442)
m=with_strict_segmented_retry(ParaformerAnchorAligner('/tmp/v3-prosody-align/asr',threads=2));c,ev=m.align(x,24000,rr)
small=ProvisionalRecognizer('/tmp/speech-prosody-repro/models/sherpa-onnx-paraformer-zh-small-2024-03-09');review=small.screen(x,24000,rr,c,ev)
need(review['high_priority_flags']==0)
extra=[]
for i,row in enumerate(rr):
 a=c[i];b=c[i+1] if i+1<len(c) else len(x);large=''.join(z['token'] for z in ev['token_timestamps'] if a/24000-.065<=z['onset']<b/24000-.027);sm=small.observe(x[a:min(len(x),b+840)],24000)
 extra+=anchored_repeat(row['caption'],row['speech'],large,sm)
need(not extra)
e={'real_input':t['original_artifact'],'actual_default_wrapper':True,'cue_ids':t['cues'],'native_raw_sha256':t['raw']['raw'],'actual_edited_sha256':t['raw']['edited'],'cuts':c,'actual_acoustic_evidence':ev,'provisional_dual':review,'additional_adjacent_repetition_flags':extra,'new_tts':0};(p/'repaired-production-evidence.json').write_text(json.dumps(e,ensure_ascii=False,indent=2))
print(json.dumps({k:v for k,v in e.items() if k not in ('actual_acoustic_evidence','provisional_dual')}),flush=True)
