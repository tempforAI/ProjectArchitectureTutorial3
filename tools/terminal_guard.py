"""Append exactly one 200ms encoder safety tail, never silence between spoken cues.

Call after real speech alignment and before draw.render. Real cue end_samples and
the SRT remain unchanged. Encoding evidence distinguishes original generated PCM
from the added tail. Acceptance must test between_cue_inserted_silence_samples=0
and terminal_guard.added_zero_samples=4800, not claim that no zeros were added.
"""
from pathlib import Path
import hashlib,json,wave

RATE=24000;GUARD=4800
def require(x,why):
    if not x:raise ValueError(why)
def hashbytes(b):return hashlib.sha256(b).hexdigest()
def apply_terminal_guard(folder,lesson_id):
    folder=Path(folder);wp=folder/'speech.wav';tp=folder/'timing.json';ep=folder/(lesson_id+'.speech.json');sp=folder/(lesson_id+'.srt')
    timing=json.loads(tp.read_text(encoding='utf8'));e=json.loads(ep.read_text(encoding='utf8'));original_lines=json.loads(json.dumps(timing['lines']));original_srt=sp.read_bytes()
    require('terminal_guard' not in timing and 'terminal_guard' not in e,'terminal guard already applied')
    with wave.open(str(wp),'rb') as w:
        require((w.getnchannels(),w.getsampwidth(),w.getframerate())==(1,2,RATE),'need exact mono PCM16 24k input')
        n=w.getnframes();pcm=w.readframes(n)
    require(len(pcm)==n*2 and timing['sample_rate']==RATE and timing['total_samples']==e['total_samples']==n,'source audio clock differs')
    require(timing['lines'] and timing['lines'][-1]['next_sample']==n and timing['lines'][-1]['end_sample']<=n,'last cue native clock differs')
    require(e['wav_pcm16_sha256']==hashbytes(pcm),'original native PCM receipt differs')
    require(type(e['inserted_silence_samples']) is int and e['inserted_silence_samples']==0,'not a zero-gap continuous source')
    newpcm=pcm+b'\x00\x00'*GUARD
    receipt={'schema':1,'purpose':'one terminal encoder-flush safety guard after all spoken audio; not TTS, not a cue pause',
             'sample_rate':RATE,'native_generated_samples':n,'added_zero_samples':GUARD,'added_seconds':GUARD/RATE,'output_samples':n+GUARD,
             'native_pcm16_sha256':hashbytes(pcm),'output_pcm16_sha256':hashbytes(newpcm),'native_prefix_preserved_sample_exact':True,
             'all_original_cue_ends_preserved':True,'source_caption_bytes_preserved':True,'between_cue_inserted_silence_samples':0,'application_count':1}
    timing['lines'][-1]['next_sample']=n+GUARD;timing['total_samples']=n+GUARD;timing['terminal_guard']=receipt
    e['native_generation_audio']={'total_samples':n,'wav_pcm16_sha256':e['wav_pcm16_sha256'],'inserted_silence_samples':e['inserted_silence_samples']}
    e['total_samples']=n+GUARD;e['wav_pcm16_sha256']=hashbytes(newpcm)
    e['inserted_silence_samples']=GUARD;e['between_cue_inserted_silence_samples']=0;e['terminal_guard']=receipt
    expected=json.loads(json.dumps(original_lines));expected[-1]['next_sample']=n+GUARD
    require(timing['lines']==expected,'guard altered a spoken cue')
    tmp=wp.with_name('speech.guard-tmp.wav');require(not tmp.exists(),'stale guard temp file')
    with wave.open(str(tmp),'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(RATE);w.writeframes(newpcm)
    tmp.replace(wp)
    tp.write_text(json.dumps(timing,ensure_ascii=False,indent=2)+'\n',encoding='utf8');ep.write_text(json.dumps(e,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    (folder/'terminal-guard.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    with wave.open(str(wp),'rb') as w:actual=w.readframes(w.getnframes())
    require(actual[:n*2]==pcm and actual[n*2:]==b'\0\0'*GUARD and sp.read_bytes()==original_srt,'guard output parity failed')
    return receipt
