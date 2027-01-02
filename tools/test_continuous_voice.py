from pathlib import Path
from continuous_voice import *
import unittest,tempfile
class A:
    basis="test fixture, not human listening"
    def align(self,y,rate,g):
        ts=np.linspace(.10,(len(y)/rate)-.3,sum(len(norm(r["speech"])) for r in g)).tolist()
        return acoustic_boundaries(g,list("".join(norm(r["speech"]) for r in g)),ts,len(y),rate)
class Cases(unittest.TestCase):
    def test_realanchors_no_letter_rate(self):
        rows=[{"cue":1,"speech":"订单来了。"},{"cue":2,"speech":"库存还有。"}]
        times=[.1,.2,.33,.4,1.81,1.9,2.0,2.1]
        cuts,r=acoustic_boundaries(rows,list("订单来了库存还有"),times,36000,12000)
        self.assertEqual(cuts,[0,21720])
        self.assertEqual(r["boundary_evidence"][1]["first_matched_token"],"库")
    def test_late_token_adjusts_only_to_credible_measured_breath(self):
        fs=16000; x=np.full(2*fs,.16,np.float32);x[round(.75*fs):round(.98*fs)]=0
        tokens=list("先收钱再发货");rows=[dict(cue=1,speech="先收钱。"),dict(cue=2,speech="再发货。")]
        times=[.1,.3,.55,1.15,1.4,1.55]
        cuts,ev=acoustic_boundaries(rows,tokens,times,len(x),fs,audio=x)
        self.assertLess(abs(cuts[1]/fs-.98),.011)
        self.assertIn("voicing_onset_sample",ev["boundary_evidence"][1])
        # Sustained voice must not be cut at an invented pre-roll or a synthetic pause.
        cuts2,ev2=acoustic_boundaries(rows,tokens,times,len(x),fs,audio=np.full_like(x,.16))
        self.assertEqual(cuts2[1],round(1.15*fs));self.assertNotIn("voicing_onset_sample",ev2["boundary_evidence"][1])
    def test_quiet_then_faint_onset_before_vowel(self):
        fs=16000;x=np.full(2*fs,.16,np.float32);x[round(.69*fs):round(.94*fs)]=0.;x[round(.94*fs):round(.99*fs)]=.0085
        rows=[dict(cue=1,speech='订单来了。'),dict(cue=2,speech='给顾客。')];tokens=list('订单来了给顾客')
        cuts,ev=acoustic_boundaries(rows,tokens,[.15,.30,.42,.62,1.10,1.26,1.44],len(x),fs,x)
        self.assertLess(abs(cuts[1]/fs-.94),.011)
    def test_reject_unrelated_audio(self):
        with self.assertRaises(ValueError):acoustic_boundaries([{"cue":1,"speech":"不要让人等五秒。"},{"cue":2,"speech":"顾客会重复点击。"}],list("苹果目录手写故事"),[.1,.2,.3,.4,.5,.6,.7,.8],16000,16000)
    def test_fail_no_timestamps(self):
        with self.assertRaisesRegex(ValueError,"timestamps"):acoustic_boundaries([{"cue":1,"speech":"库存。"}],["库","存"],[],16000,16000)
    def test_preserve_public_fields_and_wave(self):
        lesson={"id":"ch01-demo","scenes":[{"beats":[{"say":"库存先不动。","focus":0},{"say":"顾客先付款。","focus":1,"from":0,"to":1},{"say":"再发一条消息。","focus":2}]}]}
        generated=[]
        def synth(text,ctx):
            x=np.rint(5000*np.sin(np.arange(60000)*.05)).astype("int16")
            generated.append((text,x));return x,16000
        with tempfile.TemporaryDirectory() as tmp:
            out=narrate(lesson,synth,A(),tmp,model="test-only",speaker="test-only",target=25,cap=50)
            tm=json.loads((Path(tmp)/"timing.json").read_text())
            self.assertEqual(tm["alignment_basis"],out["alignment_basis"]);self.assertEqual(out["all_cues"],3);self.assertEqual(len(generated),1);self.assertEqual(out["inserted_silence_samples"],0)
            self.assertEqual(out["wav_pcm16_sha256"],sha(generated[0][1].tobytes()))
            self.assertEqual([r["transfer"] for r in tm["lines"]],[None,[0,1],None]);self.assertEqual([r["caption"] for r in tm["lines"]],[b["say"] for b in lesson["scenes"][0]["beats"]])
    def test_plan_complete_and_separate_scenes(self):
        ll={"scenes":[{"beats":[{"say":"顾客看见了。","focus":0} for _ in range(9)]},{"beats":[{"say":"库存也对上了。","focus":0}]}]}
        rr=cue_rows(ll);gg=group_plan(rr,target=20,cap=25,max_cues=5)
        self.assertEqual([x for g in gg for x in g],rr)
        self.assertTrue(all(len({r["scene"] for r in g})==1 for g in gg))
    def test_silent_or_nan_rejected(self):
        with self.assertRaises(ValueError),tempfile.TemporaryDirectory() as tmp:
            narrate({"id":"sample","scenes":[{"beats":[{"say":"没有声音。","focus":0}]}]},lambda t,c:(np.zeros(24000),24000),A(),tmp,model="test",speaker="test")
if __name__=="__main__":unittest.main()
