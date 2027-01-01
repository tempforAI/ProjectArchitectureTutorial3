"""Preflight every spoken caption and board at true 1280x720. No audio or video claim."""
import argparse,json,hashlib
from pathlib import Path
from PIL import Image,ImageDraw
import draw
import voice
import batch_render
def main():
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,required=True);q=p.parse_args()
    lessons,seconds=batch_render.load_course(Path.cwd());assert not q.out.exists();q.out.mkdir()
    summary=[];samples=[];covered=[]
    for l in lessons:
        frames=0;forms=0;chosen=None
        for si,s in enumerate(l["scenes"]):
            if s.get("evidence"):
                forms+=1
                assert len(s["items"])==len(s["evidence"]) and all(isinstance(rows,list) and 1<=len(rows)<=5 for rows in s["evidence"])
            for bi,b in enumerate(s["beats"]):
                for cap,speech in voice.paired(b):
                    assert not cap.startswith(tuple("”’）』」】》")) and cap.strip()
                    try:im,_=draw.make_plate(l,si,bi,cap)
                    except Exception as e:raise ValueError(f"{l['id']} scene{si+1} beat{bi+1}: {e}") from e
                    assert im.size==(1280,720);frames+=1
                    if s.get("evidence") and chosen is None:chosen=im.resize((480,270))
        assert forms>=1 and chosen is not None
        samples.append(chosen);covered.append(l["id"]);summary.append({"id":l["id"],"pre_rendered_captions":frames,"concrete_evidence_scenes":forms})
        print(json.dumps(summary[-1]),flush=True)
    assert len(covered)==len(set(covered))==42
    for i in range(0,len(samples),7):
        group=samples[i:i+7];m=Image.new("RGB",(480*2,270*((len(group)+1)//2)),"#F7F7F4")
        for j,f in enumerate(group):m.paste(f,(480*(j%2),270*(j//2)))
        m.save(q.out/f"layout-{i//7+1:02}.png")
    (q.out/"layout-inventory.json").write_text(json.dumps({"lessons":42,"actual_plates":sum(x["pre_rendered_captions"] for x in summary),"all_have_concrete_evidence":True,"items":summary,"scope":"board/caption layout only, not final media"},indent=2)+"\n")
if __name__=="__main__":main()
