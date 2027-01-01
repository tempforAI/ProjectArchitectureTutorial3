"""Draw the V3 no-code architecture films. Vector-like diagrams are native, not stock images.
Usage: python draw.py LESSONS.json --id ch02-05-soa-esb --out rendered
Requires the actual speech.wav and timing.json made by voice.py.
"""
from __future__ import annotations
import argparse,bisect,functools,hashlib,json,math,os,re,subprocess
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
W,H=1280,720
PAPER='#F7F7F4'; INK='#142D43'; MUTED='#4B6478'; LINE='#D5E0E6'; PANEL='#FFFFFF'; LIGHT='#E7EDF2'
TEAL='#007B78'; TURQ='#E1F5F1'; RUST='#A14422'; PEACH='#F5DFCB'; GOLD='#E0B158'; NAVY='#142D43'
ACCENTS=[(TEAL,'#E3F5F3'),('#9A5B15','#FFF2DC'),('#365B9A','#E9F1FE'),('#963F67','#F8E8F0'),('#7456A4','#F0EAF9'),('#95503B','#FCECE4')]
SC=2
@functools.lru_cache(None)
def font(size,bold=False,latin=False):
    if latin:
        p='/usr/share/fonts/truetype/dejavu/DejaVuSansMono'+('-Bold' if bold else '')+'.ttf'
        return ImageFont.truetype(p,size)
    p='/usr/share/fonts/opentype/noto/NotoSansCJK-'+('Bold' if bold else 'Regular')+'.ttc'
    return ImageFont.truetype(p,size,index=SC)
def txt(d,xy,s,size=22,fill=INK,bold=False,anchor='lm',latin=False):
    d.text(xy,s,font=font(size,bold,latin),fill=fill,anchor=anchor,stroke_width=0)
def fit(d,xy,s,size,maxw,fill=INK,bold=False,anchor='lm',floor=12):
    while size>floor and d.textlength(s,font(size,bold))>maxw:size-=1
    assert d.textlength(s,font(size,bold))<=maxw+1,('label overflow',s,maxw)
    txt(d,xy,s,size,fill,bold,anchor);return size
def rounded(d,box,fill,outline=None,r=15,width=1):d.rounded_rectangle(tuple(round(a) for a in box),r,fill=fill,outline=outline,width=width)
def line(d,pts,color=LINE,w=2):d.line(pts,fill=color,width=w,joint='curve')
def arrow(d,a,b,col,w=3):
    line(d,[a,b],col,w);th=math.atan2(b[1]-a[1],b[0]-a[0]);k=9
    u,v=b;d.polygon([(u,v),(u-k*math.cos(th-.58),v-k*math.sin(th-.58)),(u-k*math.cos(th+.58),v-k*math.sin(th+.58))],fill=col)
def dashline(d,a,b,col,width=2,dash=7):
    dx,dy=b[0]-a[0],b[1]-a[1];dist=math.hypot(dx,dy) or 1
    for t in range(0,math.ceil(dist),dash*2):
        f1=min(1,t/dist);f2=min(1,(t+dash)/dist);line(d,[(a[0]+f1*dx,a[1]+f1*dy),(a[0]+f2*dx,a[1]+f2*dy)],col,width)
def icon(d,x,y,key,col,scale=1):
    # Purpose-drawn engineering illustrations; all glyphs use the same stroke.
    def q(a,b):return (x+a*scale,y+b*scale)
    def p(points):return [q(a,b) for a,b in points]
    def path(pts,w=3):line(d,p(pts),col,max(1,round(w*scale)))
    def box(a,b,c,e,fill=None):d.rounded_rectangle([q(a,b),q(c,e)],radius=max(1,round(4*scale)),fill=fill,outline=col,width=max(1,round(3*scale)))
    def oval(a,b,c,e,fill=None):d.ellipse([q(a,b),q(c,e)],fill=fill,outline=col,width=max(1,round(2.5*scale)))
    if re.search('库|存储|存货|余量|货架|账本|数据|余量',key):
        oval(-24,-21,24,-4);path([(-24,-13),(-24,12)]);path([(24,-13),(24,12)])
        for h in [-4,7,14]:d.arc([q(-24,h-10),q(24,h+9)],0,180,fill=col,width=max(1,round(3*scale)))
    elif re.search('转|换|适配|路由|总线|网关|分发|翻译|网线|代理',key):
        path([(-28,0),(-8,0),(7,-15),(26,-15)]);path([(-8,0),(7,15),(26,15)]);path([(19,-21),(26,-15),(19,-9)]);path([(19,9),(26,15),(19,21)]);oval(-31,-3,-25,3,col)
    elif re.search('队列|消息|信封|事件|通知|回信|物流|短信',key):
        box(-24,-16,24,16);path([(-23,-14),(0,3),(23,-14)]);path([(-22,13),(-6,0)]);path([(22,13),(6,0)])
    elif re.search('顾客|用户|员工|团队|店员|组长|人手|买家|前端|乘客|柜台|客服|团长|财务|老板',key):
        oval(-9,-22,9,-4);d.arc([q(-23,0),q(23,30)],180,360,fill=col,width=max(2,round(3*scale)));path([(-23,15),(-23,20),(23,20),(23,15)])
    elif re.search('锁|保护|保险|限制|熔断|风控|互斥|防止',key):
        box(-18,-3,18,21);d.arc([q(-13,-22),q(13,8)],180,360,fill=col,width=max(2,round(3*scale)));path([(-13,-7),(-13,-3)]);path([(13,-7),(13,-3)]);oval(-3,5,3,11,col)
    elif re.search('订单|票|登记|记录|提交|合同|表|协议|报表|格式|请求|清单|账|计划|凭证|回执|日志|草稿',key):
        path([(-17,-23),(10,-23),(19,-14),(19,22),(-17,22),(-17,-23)]);path([(9,-22),(9,-13),(18,-13)]);path([(-10,-6),(10,-6)]);path([(-10,1),(10,1)]);path([(-10,9),(4,9)])
    elif re.search('时间|超时|等待|重试|期限|延时|增长|过程|测量|秒',key):
        oval(-21,-21,21,21);path([(0,-15),(0,0),(12,8)]);oval(-2,-2,2,2,col)
    elif re.search('模块|组件|服务|系统|容器|部署|发布|实例|进程|节点|单体|机器',key):
        for b in [-14,0,14]:
            box(-21,b-6,21,b+5);oval(12,b-2,15,b+1,col);path([(-15,b),(0,b)],2)
    elif re.search('海报|菜谱|详情|商品|草莓|价格|菜篮|番茄|苹果|备菜',key):
        box(-23,-22,23,22)
        path([(-15,10),(-5,-2),(4,7),(14,-9),(20,10)])
        oval(10,-16,17,-9,col)
    elif re.search('网络|连接|链路|设备|流量|请求',key):
        oval(-26,-17,-3,6);oval(7,-7,30,16)
        path([(-5,-5),(5,4),(13,4)])
    elif re.search('决定|选择|方案|验证|证据|测试|指标|账',key):
        path([(-24,-14),(-10,0),(0,-8),(16,10),(26,0)])
        oval(-28,-18,-20,-10,col);oval(22,-4,30,4,col)
    else:
        p1=[(-24,11),(-3,-18),(23,11)];path(p1+[p1[0]],2)
        for a,b in p1:oval(a-5,b-5,a+5,b+5,PANEL)
def wrap(d,text,size,maxw):
    chars=[];word='';out=[];cur=''
    # Keep Latin words intact when they fit, and avoid starting a subtitle line with punctuation.
    for g in re.findall(r'[A-Za-z0-9][A-Za-z0-9.\-_/]*|.',text):
        if cur and d.textlength(cur+g,font(size))>maxw and g not in '，。？！；：、）》”':out.append(cur.strip());cur=g
        else:cur+=g
    if cur.strip():out.append(cur.strip())
    return out
def ident(id):
    m=re.match(r'ch(\d\d)(?:-(\d\d))?',id);return m.group(1)+('.'+m.group(2) if m.group(2) else '')
def colorpair(lesson):return ACCENTS[(int(lesson['id'][2:4])-1)%len(ACCENTS)]
K={'flow':'数据怎么走','compare':'放在一起看','boundary':'谁负责什么','queue':'先后次序','timeline':'一步一步','decision':'怎么取舍','ledger':'看一笔账'}

def coords(kind,n):
    if kind=='ledger':
        return [(94,round(263+(i+.5)*236/n)) for i in range(n)]
    return [(round(58+(i+.5)*1164/n),350) for i in range(n)]
def text_rows(d,s,x,y,size,maxw,maxrows=3,color=INK,bold=False,anchor='mm'):
    rows=wrap(d,s,size,maxw)
    while len(rows)>maxrows and size>14:
        size-=1;rows=wrap(d,s,size,maxw)
    assert len(rows)<=maxrows,('wrapped label overflow',s,maxw)
    for k,r in enumerate(rows):
        fit(d,(x,y+(k-(len(rows)-1)/2)*(size+7)),r,size,maxw,color,bold,anchor)
def route_points(a,b,kind):
    if kind=='ledger':
        x,y=a;u,v=b
        return [(x+47,y),(x+64,y),(x+64,v),(u+47,v)]
    x,y=a;u,v=b
    step=1 if u>x else -1
    return [(x,265),(x,247),(u,247),(u,265)]
def route_arrow(d,points,col,w=4):
    line(d,points,col,w)
    p,q=points[-2:]
    arrow(d,p,q,col,w)
def route_position(points,s):
    lengths=[math.dist(a,b) for a,b in zip(points,points[1:])]
    t=sum(lengths)*s
    for a,b,l in zip(points,points[1:],lengths):
        if t<=l:return (a[0]+(b[0]-a[0])*t/max(l,.01),a[1]+(b[1]-a[1])*t/max(l,.01))
        t-=l
    return points[-1]
def shape(d,kind,items,focus,ac,acbg,transfer=None):
    n=len(items);cent=coords(kind,n)
    # Distinct grammar: records are stacked; alternatives are parallel;
    # only an explicitly described handoff has an arrow.
    if kind=='ledger':
        width=1066;row=min(58,224/n)
        for i,(it,(_,y)) in enumerate(zip(items,cent)):
            active=i==focus;col=ac if active else MUTED
            rounded(d,(155,y-row/2,1221,y+row/2),acbg if active else PANEL,ac if active else LINE,12,3 if active else 1)
            rounded(d,(170,y-16,203,y+16),col,None,7)
            txt(d,(186,y),f'{i+1:02}',15,PANEL,True,'mm',True)
            txt(d,(221,y),it['label'],25,INK,True)
            line(d,[(570,y-row/3),(570,y+row/3)],LINE,2)
            text_rows(d,it['detail'],590,y,22,620,2,col,anchor='lm')
        if transfer and transfer[0]!=transfer[1]:
            route_arrow(d,route_points(cent[transfer[0]],cent[transfer[1]],kind),ac)
        return cent
    colw=1164/n;half=colw/2-12
    if kind=='timeline' and n>1:
        line(d,[(cent[0][0],262),(cent[-1][0],262)],LINE,3)
        for i,(x,_) in enumerate(cent):d.ellipse((x-6,256,x+6,268),fill=ac if i==focus else MUTED)
    elif kind=='queue':
        for x,_ in cent:line(d,[(x-40,263),(x+40,263)],ac if x==cent[focus][0] else LINE,4)
    for i,(it,(x,y)) in enumerate(zip(items,cent)):
        active=i==focus;col=ac if active else MUTED
        # Soft shadow and bold focus silhouette.
        rounded(d,(x-half+3,274,x+half+3,497),LIGHT,None,17)
        rounded(d,(x-half,270,x+half,493),acbg if active else PANEL,ac if active else LINE,17,3 if active else 1)
        if kind=='boundary':
            dashline(d,(x-half+14,317),(x+half-14,317),ac if active else LINE,2,5)
        if kind=='decision':
            txt(d,(x-half+59,297),'判断项',13,ac if active else MUTED)
        if kind=='queue':
            for j in range(3):
                rounded(d,(x-half+60+j*11,290,x-half+68+j*11,304),ac if active and j==0 else LIGHT,LINE,2)
        rounded(d,(x-half+15,284,x-half+52,311),ac if active else MUTED,None,6)
        txt(d,(x-half+33,297),f'{i+1:02}',15,PANEL,True,'mm',True)
        if active:txt(d,(x+half-12,297),'当前',15,ac,True,'rm')
        d.ellipse((x-37,319,x+37,393),fill=PANEL,outline=col,width=2)
        icon(d,x,356,it['label'],col,.85)
        text_rows(d,it['label'],x,416,25,2*half-26,2,INK,True)
        text_rows(d,it['detail'],x,461,19,2*half-26,3,col)
    if transfer and transfer[0]!=transfer[1]:
        route_arrow(d,route_points(cent[transfer[0]],cent[transfer[1]],kind),ac)
    return cent

def evidence_cards(d,scene,focus,ac,pale,transfer):
    items=scene['items'];evidence=scene['evidence'];n=len(items)
    assert len(evidence)==n and 2<=n<=4
    cent=coords('flow',n);half=1164/n/2-12
    for i,(it,rows,(x,y)) in enumerate(zip(items,evidence,cent)):
        assert isinstance(rows,list) and 1<=len(rows)<=5
        col=ac if i==focus else MUTED
        rounded(d,(x-half+3,274,x+half+3,497),LIGHT,None,15)
        rounded(d,(x-half,270,x+half,493),pale if i==focus else PANEL,col if i==focus else LINE,15,3 if i==focus else 1)
        fit(d,(x-half+16,297),it['label'],24,2*half-32,INK,True)
        line(d,[(x-half+15,319),(x+half-15,319)],col,2)
        gap=min(29,90/max(1,len(rows)-1));first_y=383-(len(rows)-1)*gap/2
        for k,row in enumerate(rows):
            assert isinstance(row,str) and row
            fit(d,(x,first_y+gap*k),row,20,2*half-25,INK if i==focus else MUTED,k==0,'mm',floor=12)
        text_rows(d,it['detail'],x,469,17,2*half-27,2,col)
    if transfer and transfer[0]!=transfer[1]:
        route_arrow(d,route_points(cent[transfer[0]],cent[transfer[1]],'flow'),ac)
    return cent

def make_plate(lesson,si,bi,cap):
    scene=lesson['scenes'][si];beat=scene['beats'][bi];ac,pale=colorpair(lesson)
    im=Image.new('RGB',(W,H),PAPER);d=ImageDraw.Draw(im)
    # Quiet navy header with a continuous order-journey progress indicator.
    d.rectangle((0,0,W,86),fill=NAVY)
    rounded(d,(36,22,77,64),ac,None,11)
    line(d,[(44,53),(54,34),(68,53)],PANEL,3);line(d,[(52,43),(60,43)],PANEL,3)
    txt(d,(91,42),'一笔订单 · 架构课',28,PANEL,True)
    txt(d,(W-42,42),'第 '+ident(lesson['id'])+' 讲  /  零代码版',19,'#CEDDE8',False,'rm')
    d.rectangle((0,85,round(W*(si+1)/len(lesson['scenes'])),90),fill=ac)
    txt(d,(42,119),f'{si+1:02} / {len(lesson["scenes"]):02}    '+K[scene['kind']],19,ac,True)
    fit(d,(42,171),scene['title'],42,1196,INK,True,floor=29)
    rounded(d,(31,210,1249,530),PANEL,LINE,21,1)
    txt(d,(55,233),'这一幕',15,MUTED,True)
    txt(d,(1222,233),f'{bi+1} / {len(scene["beats"])}',15,MUTED,False,'rm',True)
    transfer=(beat['from'],beat['to']) if 'from' in beat else None
    cent=evidence_cards(d,scene,beat['focus'],ac,pale,transfer) if scene.get('evidence') else shape(d,scene['kind'],scene['items'],beat['focus'],ac,pale,transfer)
    if beat.get('joint') and scene.get('evidence'):
        first,last=beat['joint'];assert 0<=first<last<len(cent) and transfer is None
        x,y=cent[first];u,v=cent[last]
        line(d,[(x,266),(x,246),(u,246),(u,266)],ac,4)
        rounded(d,((x+u)/2-65,238,(x+u)/2+65,257),PANEL,ac,6,1)
        txt(d,((x+u)/2,247),'同一次提交',13,ac,True,'mm')
    active=scene['items'][beat['focus']]['label']
    fit(d,(49,516),'看这里：'+active,15,480,ac,True)
    if transfer and transfer[0]!=transfer[1]:
        s=scene['items'][transfer[0]]['label'];t=scene['items'][transfer[1]]['label']
        fit(d,(1225,516),s+' → '+t+(' · '+beat.get('payload','') if beat.get('payload') else ''),15,700,ac,True,'rm')
    elif scene['kind'] in ('compare','decision'):
        txt(d,(1225,516),'并列对照 · 不是先后关系',14,MUTED,False,'rm')
    rounded(d,(32,546,1248,673),NAVY,None,16)
    rounded(d,(52,566,57,650),GOLD,None,2)
    size=30;lines=wrap(d,cap,size,1131)
    while len(lines)>2 and size>20:size-=1;lines=wrap(d,cap,size,1131)
    assert len(lines)<=2,('subtitle overflow',cap)
    for i,s in enumerate(lines):txt(d,(78,608+(i-(len(lines)-1)/2)*(size+10)),s,size,'#FEFEFC')
    fit(d,(42,696),lesson['title'],17,930,MUTED);txt(d,(1238,696),'看懂 · 能决定',15,MUTED,False,'rm')
    return im,cent
def dot_at(d,a,b,t,ac,label='',kind='flow',indices=(0,1)):
    if not 0<t<1 or a==b:return
    x,y=route_position(route_points(a,b,kind),t*t*(3-2*t))
    d.ellipse((x-12,y-12,x+12,y+12),fill=PANEL,outline=ac,width=2)
    d.ellipse((x-5,y-5,x+5,y+5),fill=ac)
def render(lesson,out,fps,poster=False):
    out=Path(out);tm=json.loads((out/'timing.json').read_text());rate=tm['sample_rate']; ls=tm['lines'];duration=tm['total_samples']/rate;ac,pale=colorpair(lesson);ends=[a['next_sample'] for a in ls];cache={}
    def plate(idx):
        if idx not in cache:
            c=ls[idx];cache[idx]=make_plate(lesson,c['scene'],c['beat'],c['caption'])
            if len(cache)>4:cache.pop(next(iter(cache)))
        return cache[idx]
    out.mkdir(exist_ok=True,parents=True)
    frames=math.ceil(duration*fps)
    dest=out/(lesson['id']+'.mp4');temp=out/(lesson['id']+'.partial.mp4')
    cmd=['ffmpeg','-v','error','-y','-nostdin','-f','rawvideo','-pixel_format','rgb24','-video_size',f'{W}x{H}','-framerate',str(fps),'-i','pipe:0','-i',str(out/'speech.wav'),'-map','0:v:0','-map','1:a:0','-c:v','libx264','-preset','veryfast','-crf','21','-threads','2','-pix_fmt','yuv420p','-c:a','aac','-b:a','96k','-ar','48000','-af','loudnorm=I=-17:TP=-1.5:LRA=8','-movflags','+faststart','-t',f'{frames/fps:.6f}',str(temp)]
    if poster:
        fi=next((j for j,c in enumerate(ls) if c['scene']==min(1,len(lesson['scenes'])-1)),0);p,_=plate(fi);p.save(out/(lesson['id']+'-poster.png'));return
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as ff:
        try:
            current=-1;prev=None;static=None
            for fr in range(frames):
                sample=int(fr/fps*rate);idx=min(len(ls)-1,bisect.bisect_right(ends,sample));c=ls[idx]
                if idx!=current:
                    prev=static;static,cent=plate(idx);current=idx
                delta=(sample-c['start_sample'])/rate
                frame=Image.blend(prev,static,max(0,min(1,delta/.20))) if prev is not None and delta<.20 else static.copy()
                # Picture can dissolve; words switch on the sampled voice boundary.
                if prev is not None and delta<.20:frame.paste(static.crop((40,548,1240,670)),(40,548))
                d=ImageDraw.Draw(frame)
                if sample>=c['end_sample']:d.rectangle((63,556,1230,663),fill=NAVY)
                if c['transfer'] and (idx==0 or (ls[idx-1]['scene'],ls[idx-1]['beat'])!=(c['scene'],c['beat'])):
                    i,j=c['transfer'];span=(c['end_sample']-c['start_sample'])/rate
                    dot_at(d,cent[i],cent[j],(delta-.21)/max(.6,min(2.4,span-.62)),ac,lesson['scenes'][c['scene']]['beats'][c['beat']].get('payload',''),('flow' if lesson['scenes'][c['scene']].get('evidence') else lesson['scenes'][c['scene']]['kind']),(i,j))
                elif .18<delta<1.4:
                    i=c['focus'];x,y=cent[i];p=(delta-.18)/1.22;rr=9+14*p
                    d.arc((x-rr,y-rr,x+rr,y+rr),250,250+round(110*(1-p)),fill=ac,width=2)
                line(d,[(42,681),(1238,681)],LINE,2);line(d,[(42,681),(42+1196*fr/max(1,frames-1),681)],ac,4)
                ff.stdin.write(frame.tobytes())
        finally:ff.stdin.close()
        if ff.wait():raise RuntimeError('ffmpeg did not finish')
    os.replace(temp,dest);print(f'{dest.name}: {frames} frames; {duration:.3f}s, {dest.stat().st_size} bytes',flush=True)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('lessons',type=Path);ap.add_argument('--id',required=True);ap.add_argument('--out',required=True,type=Path);ap.add_argument('--fps',type=int,default=24);ap.add_argument('--poster',action='store_true');a=ap.parse_args()
    lesson=next(l for l in json.loads(a.lessons.read_text()) if l['id']==a.id)
    render(lesson,a.out,a.fps,a.poster)
