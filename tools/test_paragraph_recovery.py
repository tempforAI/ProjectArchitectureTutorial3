import tempfile,unittest,json
from pathlib import Path
import numpy as np
from paragraph_recovery import ParagraphBank,aspcm,dig,VerifiedTokenReplay
from continuous_voice import narrate,cue_rows,group_plan
V='a'*64;A='b'*64
L={'id':'fixture','scenes':[{'beats':[{'say':'先拿到订单。','focus':0},{'say':'再问问库存。','focus':0}]},{'beats':[{'say':'仓库已留货。','focus':0},{'say':'顾客再付款。','focus':0}]}]}
class Fake:
    basis='synthetic fixture, never proves speech quality'
    def __init__(self,fail=0):self.fail=fail;self.n=0
    def align(self,x,r,group):
        self.n+=1
        if self.fail==self.n:raise ValueError('simulated aligner stop')
        return [0,len(x)//2],{'token_timestamps':[{'token':'先','onset':0.02}],'boundary_evidence':[{'cue':r['cue']} for r in group]}
class Suite(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.calls=0
    def render(self,name,provider=None,aligner=None,voice=V,aling=A,variants=None,lesson=L):
        bank=ParagraphBank(self.root/'bank',lesson['id'],voice,aling,variants=variants);under=Fake() if aligner is None else aligner
        bank.check_plan(group_plan(cue_rows(lesson)))
        def gen(text,ctx):
            self.calls+=1
            if provider:return provider(text,ctx)
            return np.full(9600,5500 if ctx['group']==0 else 6000,dtype='<i2'),16000
        al=bank.aligner(under);w=self.root/name;narrate(lesson,bank.synthesizer(gen),al,w,model='fake-fixture',speaker='fake-fixture')
        return bank.attach_receipt(w,al)
    def test_reuse_exact_pcm_timing_and_changed_aligner_only(self):
        old=self.render('a');new=self.render('b')
        self.assertEqual((old['new_provider_calls'],old['fresh_measured_alignments']),(2,2));self.assertEqual((new['new_provider_calls'],new['alignment_receipts_reused']),(0,2))
        for n in ('speech.wav','timing.json','fixture.srt'):self.assertEqual((self.root/'a'/n).read_bytes(),(self.root/'b'/n).read_bytes())
        q=self.render('c',aling='c'*64);self.assertEqual((q['new_provider_calls'],q['fresh_measured_alignments']),(0,2));self.assertEqual(self.calls,2)
    def test_precise_variant_rejects_same_then_runs_one(self):
        old=self.render('a');sig={(3,4):{'settings_sha256':'c'*64,'prior_pcm_sha256':old['events'][1]['raw_pcm_sha256']}}
        with self.assertRaisesRegex(ValueError,'same rejected PCM'):self.render('b',variants=sig)
        def altered(t,c):
            self.assertEqual(c['cues'],[3,4]);self.assertEqual(c['recovery_variant'],'c'*64);return np.full(11200,7000,dtype='<i2'),16000
        new=self.render('c',variants=sig,provider=altered);self.assertEqual((new['raw_pcm_reused'],new['new_provider_calls'],new['fresh_measured_alignments']),(1,1,1))
        self.assertEqual(old['events'][0]['edited_pcm_sha256'],new['events'][0]['edited_pcm_sha256'])
    def test_failed_alignment_resumes_unfinished_group(self):
        with self.assertRaisesRegex(ValueError,'simulated'):self.render('a',aligner=Fake(2))
        self.assertEqual(self.calls,2);out=self.render('b');self.assertEqual((out['raw_pcm_reused'],out['alignment_receipts_reused']),(2,1));self.assertEqual(self.calls,2)
    def test_corrupt_container_does_not_resynthesize_or_forge(self):
        old=self.render('a');fp=self.root/'bank/fixture'/(old['events'][0]['raw_key']+'.raw.npz')
        with np.load(fp,allow_pickle=False) as z:meta=str(z['meta']);x=z['pcm'].copy()
        x[0]+=1
        with fp.open('wb') as f:np.savez(f,meta=meta,pcm=x)
        with self.assertRaisesRegex(ValueError,'corrupt'):self.render('b');self.assertEqual(self.calls,2)
    def test_archived_time_evidence_requires_source_lesson_pcm_rate_and_words(self):
        from continuous_voice import HASHES
        r=16000;x=np.full(16000,.125,np.float32);pcm=aspcm(x,r);rows=[dict(cue=1,speech='先回信。'),dict(cue=2,speech='再退钱。')]
        d={'id':'fixture','schema':'v3-continuous-narration-evidence/1','sample_rate':r,'aligner_hashes':HASHES,'human_listened':False,'all_cues_aligned':True,'all_cues':2,
          'groups':[{'cues':[1,2],'start_sample':0,'end_sample':len(x),'text':'先回信。再退钱。','pcm16_sha256':dig(pcm.tobytes()),
                     'token_timestamps':[{'token':k,'onset':j*.12+.05} for j,k in enumerate('先回信再退钱')]}]}
        p=self.root/'allowed.json';p.write_text(json.dumps(d));allowed=dig(p.read_bytes())
        a=VerifiedTokenReplay(p,allowed,Fake(),expected_lid='fixture',strict=True);cuts,ev=a.align(x,r,rows)
        self.assertEqual(cuts[0],0);self.assertFalse(ev['observed_token_replay']['newly_decoded'])
        with self.assertRaisesRegex(ValueError,'actual PCM'):a.align(x,24000,rows)
        with self.assertRaisesRegex(ValueError,'actual PCM'):a.align(-x,r,rows)
        with self.assertRaisesRegex(ValueError,'actual PCM'):a.align(x,r,[dict(cue=1,speech='快付款。'),rows[1]])
        with self.assertRaisesRegex(ValueError,'lesson or audio'):VerifiedTokenReplay(p,allowed,Fake(),expected_lid='different')
        with self.assertRaisesRegex(ValueError,'untrusted'):VerifiedTokenReplay(p,'2'*64,Fake(),expected_lid='fixture')
    def test_seed_is_part_of_input_identity_not_a_hidden_setting(self):
        count=[];text='订单';ctx={'id':'fixture','cues':[1,2],'scene':0,'group':0,'capture_text_sha256':dig(text.encode())}
        def make(x,c):count.append(c['seed']);return np.full(9600,c['seed'],dtype='<i2'),16000
        for seed in (11,12,11):
            bk=ParagraphBank(self.root/'bank','fixture',V,A);pcm,_=bk.synthesizer(make)(text,dict(ctx,seed=seed))
            self.assertEqual(round(pcm[0]*32768),seed)
        self.assertEqual(count,[11,12])
    def test_bad_pair_or_pcm_rejected(self):
        with self.assertRaisesRegex(ValueError,'complete current semantic group'):self.render('a',variants={(2,):{'settings_sha256':'f'*64,'prior_pcm_sha256':'4'*64}})
        with self.assertRaisesRegex(ValueError,'lossless'):aspcm(np.full(8000,.123456,dtype=np.float32),16000)
if __name__=='__main__':unittest.main()
