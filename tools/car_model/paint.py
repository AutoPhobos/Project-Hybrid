"""The printed picture of the body: glass, gaps, lights and number fields. Where it is see-through, the browser paints the colour."""
from pathlib import Path
from PIL import Image,ImageDraw
OUT=Path(__file__).parents[2]/"project_hybrid/web/model"
K=2; W,H,PX=2048*K,2560*K,431*K
VIEW={"left":(0,0),"right":(0,604),"top":(0,1208),"front":(0,2078),"rear":(1000,2078)}
def make():
    im=Image.new("RGBA",(W,H),(0,0,0,0)); d=ImageDraw.Draw(im); em=Image.new("RGB",(W,H),0); e=ImageDraw.Draw(em); ro=Image.new("L",(W,H),105); r=ImageDraw.Draw(ro)
    def at(v,a,b):
        ox,oy=VIEW[v]; u,w={"left":(2.37-a,1.4-b),"right":(a+2.38,1.4-b),"top":(a+2.38,1.0-b),"front":(a+1.0,1.1-b),"rear":(1.0-a,1.1-b)}[v]
        return ox*K+u*PX,oy*K+w*PX
    def smooth(p,n=3,closed=True):
        for _ in range(n):
            q=[]; m=len(p)
            for i in range(m if closed else m-1):
                a,b=p[i],p[(i+1)%m]; q+=[(a[0]*.78+b[0]*.22,a[1]*.78+b[1]*.22),(a[0]*.22+b[0]*.78,a[1]*.22+b[1]*.78)]
            p=q if closed else [p[0]]+q+[p[-1]]
        return p
    def fill(v,p,c,rough=None,n=2,t=None):
        q=[at(v,*x) for x in (smooth(p,n) if n else p)]; (t or d).polygon(q,fill=c)
        if rough is not None: r.polygon(q,fill=rough)
    def line(v,p,c=(14,14,15),w=3.2,n=2,closed=False): d.line([at(v,*x) for x in (smooth(p,n,closed) if n else p)]+([at(v,*smooth(p,n,True)[0])] if closed else []),fill=c,width=round(w*K),joint="curve")
    glass,black,gap=(9,11,13),(16,16,18),(12,12,13)
    for v in("left","right"):
        fill(v,[(1.0,.845),(.60,.885),(-.20,.905),(-.80,.985),(-1.06,1.075),(-.86,1.125),(-.45,1.185),(.0,1.215),(.30,1.185),(.62,1.05)],black,60,2)
        fill(v,[(.72,.91),(.50,.92),(.04,.932),(.04,1.185),(.28,1.155),(.52,1.06)],glass,20,1)
        fill(v,[(-.02,.934),(-.42,.962),(-.52,1.14),(-.28,1.172),(-.02,1.185)],glass,20,1)
        line(v,[(.66,.86),(.685,.60),(.66,.27),(.58,.21),(-.30,.21),(-.40,.30),(-.43,.55),(-.44,.80),(-.50,.935)],gap,3,2)
        d.rounded_rectangle([*(min(at(v,-.30,.80)[0],at(v,-.14,.80)[0]),at(v,0,.80)[1]),*(max(at(v,-.30,.80)[0],at(v,-.14,.80)[0]),at(v,0,.765)[1])],radius=8*K,fill=gap)
        fill(v,[(2.5,.0),(2.5,.165),(.9,.165),(-.9,.185),(-2.5,.235),(-2.5,0)],black,120,0)
        cx,cy=at(v,.16,.52); R=.165*PX
        d.ellipse([cx-R,cy-R,cx+R,cy+R],fill=(238,239,240),outline=(120,122,126),width=3*K)
        # the ends of the lamps come round the corner
        fill(v,[(1.90,.60),(1.58,.745),(1.50,.79),(1.56,.80),(1.80,.74)],glass,20,1)
        fill(v,[(-2.06,.655),(-2.4,.655),(-2.4,.725),(-2.10,.725)],glass,25,0); fill(v,[(-2.09,.675),(-2.4,.675),(-2.4,.705),(-2.12,.705)],(150,8,10),40,0); fill(v,[(-2.09,.675),(-2.4,.675),(-2.4,.705),(-2.12,.705)],(255,20,14),None,0,e)
    t="top"
    ws=[(.99,0),(.985,.30),(.95,.50),(.86,.70),(.80,.76),(.55,.76),(.30,.64),(.22,.50),(.275,.25),(.285,0)]
    fill(t,ws+[(x,-y) for x,y in ws[::-1]],black,60,1)
    wg=[(.945,0),(.94,.30),(.90,.50),(.80,.615),(.36,.475),(.31,.25),(.32,0)]
    fill(t,wg+[(x,-y) for x,y in wg[::-1]],glass,20,1)
    rw=[(-.72,0),(-.73,.28),(-.78,.415),(-1.30,.37),(-1.36,.25),(-1.37,0)]
    fill(t,rw+[(x,-y) for x,y in rw[::-1]],black,60,1); q=[(-1.045+(x+1.045)*.9,y*.9) for x,y in rw]; fill(t,q+[(x,-y) for x,y in q[::-1]],glass,20,1)
    for s in(1,-1):
        fill(t,[(.90,s*.60),(.86,s*.715),(.50,s*.712),(-.20,s*.702),(-.60,s*.675),(-.95,s*.60),(-1.08,s*.50),(-.80,s*.50),(0,s*.55),(.40,s*.50)],black,60,1)
        line(t,[(1.03,-s*.02),(1.03,s*.40),(1.0,s*.60),(1.10,s*.635),(1.50,s*.60),(1.86,s*.52),(2.02,s*.38),(2.05,-s*.02)],gap,3,2)
        line(t,[(-1.39,-s*.02),(-1.39,s*.42),(-1.44,s*.50),(-1.95,s*.52),(-2.03,s*.44),(-2.04,-s*.02)],gap,3,2)
        fill(t,[(1.98,s*.545),(1.82,s*.80),(1.62,s*.885),(1.50,s*.84),(1.60,s*.74),(1.84,s*.56)],glass,20,1)
        for k in(0,1):   # two light blades in every lamp
            o=k*.062; b=[(1.925-o,s*(.595+o*.35)),(1.795-o,s*(.765+o*.2)),(1.64-o*.4,s*.85),(1.63-o*.4,s*.835),(1.775-o,s*(.75+o*.2)),(1.90-o,s*(.585+o*.35))]
            fill(t,b,(250,250,250),30,0); fill(t,b,(255,250,238),None,0,e)
        d.ellipse([at(t,-.98,s*.835)[0]-26*K,at(t,0,s*.80)[1]-26*K,at(t,-.98,0)[0]+26*K,at(t,0,s*.80)[1]+26*K],outline=gap,width=3*K) if s==1 else None
        for x in(1.72,): d.ellipse([at(t,x,s*.43)[0]-7*K,at(t,x,s*.43)[1]-7*K,at(t,x,s*.43)[0]+7*K,at(t,x,s*.43)[1]+7*K],fill=(120,122,126))
    # number field on the roof
    cx,cy=at(t,-.22,0); R=.27*PX; d.ellipse([cx-R,cy-R,cx+R,cy+R],fill=(238,239,240),outline=(120,122,126),width=3*K)
    fill("rear",[(-1,.655),(1,.655),(1,.725),(-1,.725)],glass,25,0)
    fill("rear",[(-1,.675),(1,.675),(1,.705),(-1,.705)],(150,8,10),40,0); fill("rear",[(-1,.675),(1,.675),(1,.705),(-1,.705)],(255,20,14),None,0,e)
    fill("rear",[(-1,0),(1,0),(1,.20),(-1,.20)],black,120,0); fill("front",[(-1,0),(1,0),(1,.165),(-1,.165)],black,120,0)
    line("rear",[(-.95,.60),(-.62,.47),(.62,.47),(.95,.60)],gap,3,0)
    im.resize((W//K,H//K),Image.LANCZOS).save(OUT/"paint.webp",quality=88)
    small=(W//K//2,H//K//2); em.resize(small,Image.LANCZOS).save(OUT/"glow.webp",quality=80)
    g=ro.resize(small,Image.LANCZOS); Image.merge("RGB",(g,g,Image.new("L",g.size,0))).save(OUT/"rough.webp",quality=85)
make()
