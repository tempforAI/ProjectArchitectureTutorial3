from pathlib import Path
import json,wave,numpy as np,sherpa_onnx as so
from direct_adjacent_repeat import anchored_repeat
from dual_speech_screen import review
B=Path('/tmp/v3-full-recovery-53205759817');D=B/'tight-06';o=json.load(open(D/'observed.json'));row=o['rows'][-1];src=row['speech'];start=o['strict']['cuts'][-1]
P=Path('/tmp/speech-prosody-repro/models/sherpa-onnx-paraformer-zh-small-2024-03-09')
a=so.OfflineRecognizer.from_paraformer(tokens=str(P/'tokens.txt'),paraformer=str(P/'model.int8.onnx'),num_threads=2)
with wave.open(str(D/'edited.wav'),'rb') as w:w.setpos(start);x=np.frombuffer(w.readframes(w.getnframes()-start),'<i2').astype('float32')/32768
st=a.create_stream();st.accept_waveform(24000,x);a.decode_stream(st);sm=st.result.text
big=''.join(z['token'] for z in o['strict']['evidence']['token_timestamps'] if z['onset']>=start/24000-.012)
# Independently measured unconstrained full observation. A stitched paragraph
# may suppress this naturally duplicated phrase; never fabricate observations.
full=''.join(z[0] for z in o['large'] if z[1]>=start/24000-.012)
out=anchored_repeat(row['caption'],src,full,sm);assert len(out)==1 and out[0]['inserted_fragment']=='业务同事', (full,sm,out)
assert not anchored_repeat(src,src,full,sm.replace('业务同事业务同事','业务同事'))
expected_repeat=src.replace('业务同事','业务同事业务同事');assert not anchored_repeat(expected_repeat,expected_repeat,full,sm)
assert not anchored_repeat('业务同事换一个支付方式','业务同事换一个支付方式','业务同事业务同事尝试另一条路','业务同事业务同事尝试另一条路')
assert not anchored_repeat('一次又一次这样说','一次又一次这样说','一次又一次这样说','一次又一次这样说')
print(json.dumps({'actual_cache':o['original_artifact'],'native_pcm':o['raw']['raw'],'cut_seconds':start/24000,'real_whole_group_big_on_cut':full,'real_cut_small':sm,'stitched_big_on_cut':big,'existing_flags_original_big':review(src,src,full,sm),'extra_flags_original_big':out,'extra_flags_stitched_big':anchored_repeat(src,src,big,sm),'negative_cases':4},ensure_ascii=False))
