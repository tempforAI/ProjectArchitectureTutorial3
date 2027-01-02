import copy,hashlib,json,tempfile,unittest,wave
from pathlib import Path
from terminal_guard import apply_terminal_guard,GUARD
class Tests(unittest.TestCase):
    def source(self,folder,rate=24000):
        lid='test-course';pcm=(b'\x12\x08\x45\xf1')*12000;n=len(pcm)//2
        with wave.open(str(folder/'speech.wav'),'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate);w.writeframes(pcm)
        lines=[{'caption':'第一句。','start_sample':0,'end_sample':12000,'next_sample':12000},{'caption':'最后一个字。','start_sample':12000,'end_sample':n,'next_sample':n}]
        tm={'sample_rate':rate,'total_samples':n,'lines':lines};e={'total_samples':n,'wav_pcm16_sha256':hashlib.sha256(pcm).hexdigest(),'inserted_silence_samples':0,'synthesis_calls':1}
        (folder/'timing.json').write_text(json.dumps(tm));(folder/(lid+'.speech.json')).write_text(json.dumps(e));(folder/(lid+'.srt')).write_text('original captions unchanged\n');return lid,pcm,tm,e
    def test_native_prefix_endpoints_captions_and_counts(self):
        with tempfile.TemporaryDirectory() as f:
            p=Path(f);lid,pcm,tm,e=self.source(p);srt=(p/(lid+'.srt')).read_bytes();r=apply_terminal_guard(p,lid)
            with wave.open(str(p/'speech.wav')) as w:actual=w.readframes(w.getnframes())
            self.assertEqual(actual,pcm+b'\0\0'*GUARD);self.assertEqual(r['added_zero_samples'],4800)
            t=json.loads((p/'timing.json').read_text());self.assertEqual([x['end_sample'] for x in t['lines']],[x['end_sample'] for x in tm['lines']]);self.assertEqual(t['lines'][0],tm['lines'][0]);self.assertEqual(t['lines'][-1]['next_sample'],tm['total_samples']+4800);self.assertEqual((p/(lid+'.srt')).read_bytes(),srt)
            e2=json.loads((p/(lid+'.speech.json')).read_text());self.assertEqual(e2['native_generation_audio']['wav_pcm16_sha256'],e['wav_pcm16_sha256']);self.assertEqual(e2['synthesis_calls'],1);self.assertEqual(e2['between_cue_inserted_silence_samples'],0);self.assertEqual(e2['inserted_silence_samples'],4800)
    def test_double_application_is_rejected_without_write(self):
        with tempfile.TemporaryDirectory() as f:
            p=Path(f);lid,*_=self.source(p);apply_terminal_guard(p,lid);before={x.name:x.read_bytes() for x in p.iterdir()}
            with self.assertRaisesRegex(ValueError,'already applied'):apply_terminal_guard(p,lid)
            self.assertEqual(before,{x.name:x.read_bytes() for x in p.iterdir()})
    def test_wrong_rate_rejected_before_write(self):
        with tempfile.TemporaryDirectory() as f:
            p=Path(f);lid,*_=self.source(p,16000);before={x.name:x.read_bytes() for x in p.iterdir()}
            with self.assertRaisesRegex(ValueError,'24k'):apply_terminal_guard(p,lid)
            self.assertEqual(before,{x.name:x.read_bytes() for x in p.iterdir()})
if __name__=='__main__':unittest.main()
