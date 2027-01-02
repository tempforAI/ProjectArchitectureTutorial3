import unittest,copy
from dual_speech_screen import review,screen
def cases(ref,b,s=None):
    return review(ref,ref,b,b if s is None else s)
class Test(unittest.TestCase):
    def test_drop(self):
        r="系统先保留退款回执再通知仓库。";bad="系统先再通知仓库。"
        f=cases(r,bad);self.assertTrue(any(q["kind"]=="shared_contiguous_deletion" and q["priority"]=="high" and q["source_fragment"]=="保留退款回执" and q["large_unit_positions"]==[None]*6 for q in f))
        self.assertFalse(any(q["kind"]=="shared_contiguous_deletion" for q in cases(r,bad,r)))
    def test_homophone_not_pitch_claim(self):self.assertFalse(cases("我们核对账号，不动库存。","我们核对帐号不动库存","我们和对帐号不动酷存"))
    def test_numbers(self):
        self.assertFalse(cases("订单等两秒，成功率是百分之八十五。","订单等2秒成功率是85%"))
        f=cases("订单要等五秒再试。","订单要等4秒再试","订单要等四秒再试")
        self.assertTrue(any(q["kind"]=="quantity_or_unit_check" and q["both_observed_as"]=="#4" and q["priority"]=="high" for q in f))
        self.assertTrue(any(q["kind"]=="quantity_or_unit_check" and q["measure"]=="percent" for q in cases("成功率是百分之八十五。","成功率是70%")))
    def test_observed_part_of_chinese_number_not_a_false_count(self):
        r="原演示六份订单同时来，合计十二次调用。"
        self.assertFalse(cases(r,"原演示六份订单同时来合计时二次调用"))
        self.assertFalse(cases("让这十套能合作。","让这时套能合作"))
        self.assertFalse(cases("合计12次调用。","合计时二次调用"))
        self.assertTrue(any(q["priority"]=="high" and q.get("both_observed_as")=="#2" for q in cases(r,"原演示六份订单同时来合计两次调用")))
    def test_negation(self):
        f=cases("顾客不能再次扣款。","顾客能再次扣款。")
        self.assertTrue(any(q["kind"]=="polarity_or_exclusivity_check" and q["source_fragment"]=="不" and q["priority"]=="high" for q in f))
    def test_filler_and_repeat(self):
        f=cases("库存足够，再发货。","库存足够嗯再发货")
        self.assertTrue(any(q["kind"]=="shared_added_filler" and q["inserted_fragment"]=="嗯" for q in f))
        r="订单受理以后核对金额再发短信。";wrong="订单受理以后核对金额核对金额再发短信。"
        f=cases(r,wrong);self.assertTrue(any(q["kind"]=="shared_long_repetition" and q["inserted_fragment"]=="核对金额" for q in f))
        self.assertFalse(any(q["kind"]=="shared_long_repetition" for q in cases(r,wrong,r)))
    def test_english(self):
        self.assertFalse(cases("ERP接收JSON消息。","E R P接收Jason消息","erp接收JSON消息"))
        f=cases("仓库通过Redis读取缓存。","仓库通过瑞底斯读取缓存")
        self.assertTrue(any(q["kind"]=="technical_term_surface_unconfirmed" and q["priority"]=="review" for q in f));self.assertFalse(any(q["priority"]=="high" for q in f))
    def test_source_alias_and_spaced_letter_span(self):
        for caption,spoken,b,s,expected in [('这种格式叫JSON。','这种格式叫 Jason。','这种格式叫j三','这种格式叫接三','Jason'),
              ('这个接口叫 ERP。','这个接口叫 E R P。','这个接口叫一二劈','这个接口叫一阿匹','E R P')]:
            ft=[x for x in review(caption,spoken,b,s) if x['kind']=='technical_term_surface_unconfirmed']
            self.assertEqual(len(ft),1);self.assertEqual(ft[0]['source_fragment'],expected);self.assertEqual(ft[0]['priority'],'review')
            self.assertFalse(any(x['kind']=='technical_term_surface_unconfirmed' for x in review(caption,spoken,b,spoken)))
        self.assertTrue(any(x['kind']=='technical_term_surface_unconfirmed' for x in cases('这种格式叫JSON。','这种格式叫JSONB。')))
        self.assertFalse(any(x['kind']=='technical_term_surface_unconfirmed' for x in cases('Redis干的是简单的活。','red斯干的是简单的活','redis g 的是简单的活。')))
    def test_spoken_mandarin_name_does_not_bypass_term_screen(self):
        r='Redis干的是更简单的活。';spoken='瑞迪斯干的是更简单的活。'
        flags=review(r,spoken,'release干的是更简单的活','raders干的是更简单的活')
        f=[x for x in flags if x['kind']=='technical_term_surface_unconfirmed'];self.assertEqual(len(f),1);self.assertEqual(f[0]['source_fragment'],'瑞迪斯')
        self.assertFalse(any(x['kind']=='technical_term_surface_unconfirmed' for x in review(r,spoken,'release干的是更简单的活',spoken)))
    def test_exact_localized_or_spelled_redis_does_not_approve_lookalikes(self):
        for spoken,good in [('雷迪斯','雷迪斯'),('R E D I S','r e d i s'),('瑞迪斯','瑞迪斯')]:
            source=f'这叫{spoken}。';cap='这叫Redis。'
            for a,b in [('Ryris','raders'),('瑞丽丝','ladi四')]:
                self.assertTrue(any(f['kind']=='technical_term_surface_unconfirmed' for f in review(cap,source,'这叫'+a,'这叫'+b)))
            self.assertFalse(any(f['kind'].startswith('technical_term') for f in review(cap,source,'这叫'+good,'这叫raders')))
        for spoken,bad in [('雷迪斯','瑞迪斯'),('R E D I S','雷迪斯')]:
            self.assertTrue(any(f['kind']=='technical_term_surface_unconfirmed' for f in review('这叫Redis。','这叫'+spoken,'这叫'+bad,'这叫'+bad)))
    def test_undocumented_input_alias_is_visible_without_forged_source_position(self):
        f=review('再看看TiDB。','再看看 Tie D B。','再看看tidb','再看看泰弟比')
        self.assertFalse([v for v in f if v['kind'].startswith('technical_term')])
        f=review('再看看Redis。','再看看缓存。','再看看缓存','再看看缓存')
        ft=[v for v in f if v['kind']=='technical_term_missing_synthesis_mapping']
        self.assertTrue(ft);self.assertIsNone(ft[0]['source_unit_range']);self.assertEqual(ft[0]['caption_character_range'],[3,8])
    def test_complete_interface_and_validation(self):
        r="顾客不能再次扣款";wrong="顾客能再次扣款";tm={"id":"a","sample_rate":16000,"lines":[{"cue":1,"start_sample":0,"end_sample":32000,"caption":r,"speech":r}]}
        sp={"id":"a","all_cues":1,"human_listened":False,"groups":[{"cues":[1],"start_sample":0,"token_timestamps":[{"token":c,"onset":i*.14} for i,c in enumerate(wrong)]}]}
        a={"id":"a","screening_only":True,"human_listened":False,"cues":[{"cue":1,"caption":r,"recognized":wrong}]}
        out=screen(tm,sp,a);self.assertEqual(out["high_priority_flags"],1);x=out["items"][0];self.assertEqual(x["paragraph_asr"],wrong);self.assertEqual(x["final_aac_cue_asr"],wrong);self.assertEqual(x["cue"],1);self.assertFalse(out["human_listened"])
        bad=copy.deepcopy(sp);bad['groups'][0]['cues']=[2]
        with self.assertRaises(ValueError):screen(tm,bad,a)
if __name__=="__main__":unittest.main()
