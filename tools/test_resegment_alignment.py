import unittest,numpy as np
from resegment_alignment import merge,windows,resegment
def v(words,times,m):return (list(words),list(times),[m]*len(words))
class U(unittest.TestCase):
 def test_real_overlap_only(self):
    x=v('一二三四五六七八九十',[i*.3 for i in range(10)],[0,75000]);y=v('三四五六七八九十百千',[.6+i*.3 for i in range(10)],[11000,94000])
    (w,ts,froms),r=merge(x,y,24000);self.assertEqual(''.join(w),'一二三四五六七八九十百千');self.assertEqual(r['left_four'],r['right_four'])
    self.assertTrue(all(any(a==b and abs(t-z)<1e-9 for a,z in zip(c[0],c[1])) for b,t in zip(w,ts) for c in [(x[0]+y[0],x[1]+y[1])]))
 def test_different_times_rejected(self):
    a=v('甲乙丙丁戊己庚辛',[i*.3 for i in range(8)],[0,60000]);b=v('甲乙丙丁戊己庚辛',[i*.3+.4 for i in range(8)],[1000,62000])
    with self.assertRaisesRegex(ValueError,'no four-token'):merge(a,b,24000)
 def test_no_splice_on_three_units(self):
    a=v('甲乙丙丁戊己庚辛',[i*.3 for i in range(8)],[0,60000]);b=v('子乙丙丁子己庚辛',[i*.3 for i in range(8)],[0,60000])
    with self.assertRaisesRegex(ValueError,'no four-token'):merge(a,b,24000)
 def test_no_source_words_no_certificate(self):
    class Fake:
      def observe(self,x,r):return ['甲']*20,[i*.3 for i in range(20)]
    rows=[{'cue':i+1,'speech':'这是单独测试词语','caption':'这是单独测试词语'} for i in range(2)]
    with self.assertRaisesRegex(ValueError,'no two full locally measured'):resegment(np.zeros(24000*24,np.float32),24000,rows,2,Fake())
 def test_measured_intervals_cover_both_ends(self):
    for span,step in ((12,5.6),(14.1,6.6)):
       w=windows(692870,24000,span,step);self.assertEqual(w[0][0],0);self.assertEqual(w[-1][1],692870)
       self.assertTrue(all(a1>b0 for (_,a1),(b0,_) in zip(w,w[1:])))
 def test_archived_cue_requires_exact_pcm_and_speech_and_ids(self):
    from resegment_alignment import archived_hint
    from paragraph_recovery import key,aspcm,dig
    a=(np.arange(24000,dtype=np.float32)%200)/32768
    rows=[{'speech':'原来的句子','cue':7}];dg=dig(aspcm(a,24000).tobytes());lock={dg:((7,),key([rows[0]['speech']]),7,123)}
    self.assertEqual(archived_hint(a,24000,rows,lock)['cue'],7)
    self.assertIsNone(archived_hint(a+.000030517578125,24000,rows,lock))
    self.assertIsNone(archived_hint(a,24000,[{'speech':'改动后的句子','cue':7}],lock))
    self.assertIsNone(archived_hint(a,24000,[{'speech':'原来的句子','cue':8}],lock))
if __name__=='__main__':unittest.main()
