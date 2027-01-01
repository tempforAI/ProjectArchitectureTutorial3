"""Controlled alternate-take tests; synthetic fixtures, not naturalness evidence."""
import hashlib,json,pathlib,tempfile,unittest,numpy as np
from adaptive_cadence import choose,units

TEXT="每张订单先记清楚顾客付款和库存的变化然后确认每一项工作是否成功送达切记不要漏掉退款回执"
RATE=24000;U=units(TEXT)
def signal(d):
    return (np.rint(.1*np.sin(2*np.pi*220*np.arange(int(RATE*d))/RATE)*32768).astype(np.int16).astype(np.float32)/32768)
class Model:
    def __init__(self,loss):self.loss=loss
    def observe(self,x,rate):return list(TEXT if not self.loss or len(x)>RATE*U/3.0 else TEXT[:-12]),[]
def run_case(main,alt,loss):
    with tempfile.TemporaryDirectory() as tmp:
        seen=[]
        def raw(text,ctx):
            seed=ctx.get("seed",20270101);seen.append(seed)
            return signal(main if seed==20270101 else alt),RATE
        p=pathlib.Path(tmp)/"receipt.json"
        ctx={"group":0,"cues":[1,2],"capture_text_sha256":hashlib.sha256(TEXT.encode()).hexdigest()}
        choose(raw,Model(loss),TEXT,ctx,p)
        return seen,json.loads(p.read_text())["selected_seed"]
class T(unittest.TestCase):
    def test_normal_rate_no_retry(self):self.assertEqual(run_case(U/4,U/3.5,False),([20270101],20270101))
    def test_real_alternative_improves(self):self.assertEqual(run_case(U/2.4,U/3.6,False),([20270101,20270102],20270102))
    def test_faster_missing_words_rejected(self):self.assertEqual(run_case(U/2.4,U/3.6,True),([20270101,20270102],20270101))
if __name__=="__main__":unittest.main()
