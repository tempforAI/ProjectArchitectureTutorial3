"""Synthetic evidence-path regressions. These do not evaluate real Mandarin."""
import unittest
import numpy as np
from retry_window_alignment import anchor4,repair_one,LocalRetryAligner
class T(unittest.TestCase):
 def test_four_anchors_need_identical_words_and_clock(self):
  tok=list('先受理送达退款才结账');ts=[i*.15 for i in range(len(tok))]
  self.assertTrue(anchor4(tok,ts,tok,[v+.05 for v in ts],1.2,True))
  self.assertFalse(anchor4(tok,ts,list('滑雪滑雪滑雪滑雪滑'),ts,1.2,True));self.assertFalse(anchor4(tok,ts,tok,[v+.25 for v in ts],1.2,True))
 def test_good_original_uses_one_observation(self):
  class R:
   n=0;basis='fixture'
   def observe(self,x,r):self.n+=1;return list('先收钱再发货'),[.05,.16,.26,.5,.65,.74]
  q=R();a=LocalRetryAligner(q);cuts,e=a.align(np.full(16000,.2,np.float32),16000,[dict(cue=1,speech='先收钱'),dict(cue=2,speech='再发货')]);self.assertEqual(cuts,[0,8000]);self.assertEqual(q.n,1);self.assertNotIn('local_redecode',e)
 def test_never_fabricate_measurements(self):
  class Blank:
   def observe(self,x,r):return [],[]
  tok=list('受理以后核对金额再准备退款凭证');tm=[i*.3 for i in range(len(tok))]
  with self.assertRaisesRegex(ValueError,'no two independently aligned'):repair_one(np.full(10*16000,.2,np.float32),16000,[dict(cue=1,speech='受理以后核对金额'),dict(cue=2,speech='再准备退款凭证')],tok,tm,1,Blank())
if __name__=='__main__':unittest.main()
