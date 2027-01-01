"""An original GT track car, modelled from numbers. x forward, y left, z up, metres at full size."""
import bpy, bmesh, math
from pathlib import Path
bpy.ops.wm.read_factory_settings(use_empty=True)
C=bpy.context; D=bpy.data

def mat(name,color,rough=.5,metal=0,coat=0,emit=None,strength=0):
    m=D.materials.new(name); m.use_nodes=True; b=m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value=(*color,1); b.inputs["Roughness"].default_value=rough; b.inputs["Metallic"].default_value=metal
    b.inputs["Coat Weight"].default_value=coat; b.inputs["Coat Roughness"].default_value=.04
    if emit: b.inputs["Emission Color"].default_value=(*emit,1); b.inputs["Emission Strength"].default_value=strength
    return m
M={"paint":mat("paint",(.9,.55,.01),.35,0,1),"dark":mat("dark",(.012,.012,.014),.75),"carbon":mat("carbon",(.02,.02,.023),.38,0,.5),
   "glass":mat("glass",(.008,.01,.012),.06,0,1),"rubber":mat("rubber",(.018,.018,.019),.82),"rim":mat("rim",(.09,.092,.1),.3,.9),
   "disc":mat("disc",(.35,.35,.36),.35,1),"caliper":mat("caliper",(.7,.03,.02),.35,0,.6),
   "lamp":mat("lamp",(1,1,1),.2,0,0,(1,.97,.9),6),"tail":mat("tail",(.5,.01,.01),.25,0,.6,(1,.02,.015),2.5),"metal":mat("metal",(.55,.55,.57),.25,1)}

def obj(name,verts,faces,material,smooth=True):
    me=D.meshes.new(name); me.from_pydata(verts,[],faces); me.validate()
    o=D.objects.new(name,me); C.collection.objects.link(o); me.materials.append(M[material])
    if smooth: me.polygons.foreach_set("use_smooth",[True]*len(me.polygons))
    bm=bmesh.new(); bm.from_mesh(me); bmesh.ops.recalc_face_normals(bm,faces=bm.faces); bm.to_mesh(me); bm.free()
    return o
def active(o):
    bpy.ops.object.select_all(action="DESELECT"); o.select_set(True); C.view_layer.objects.active=o
def apply(o,kind,**kw):
    active(o); m=o.modifiers.new("m",kind)
    for k,v in kw.items(): setattr(m,k,v)
    bpy.ops.object.modifier_apply(modifier="m")
def prism(name,outline,axis,a,b,material,bevel=0,seg=3):
    """outline: 2D points, pushed along axis from a to b."""
    at={"x":lambda p,d:(d,p[0],p[1]),"y":lambda p,d:(p[0],d,p[1]),"z":lambda p,d:(p[0],p[1],d)}[axis]
    n=len(outline); v=[at(p,a) for p in outline]+[at(p,b) for p in outline]
    f=[tuple(range(n)),tuple(range(2*n-1,n-1,-1))]+[(i,(i+1)%n,n+(i+1)%n,n+i) for i in range(n)]
    o=obj(name,v,f,material,False)
    if bevel: apply(o,"BEVEL",width=bevel,segments=seg,limit_method="ANGLE",angle_limit=.5)
    return o
def cyl(name,r,y0,y1,x,z,material,n=96):
    return prism(name,[(x+r*math.cos(i*2*math.pi/n),z+r*math.sin(i*2*math.pi/n)) for i in range(n)],"y",y0,y1,material)
def mirrored(pts): return [(x,-y,*r) for x,y,*r in pts][::-1]

# --- body: a cage of sections, smoothed
#  x     w    zs   zw   zf   yf   yb   zb   yr   zr    zc    bow
S=[(-2.27,.80,.42,.58,.76,.66,.58,.80,.40,.815,.82,-.13),
   (-2.18,.89,.30,.56,.83,.71,.61,.87,.42,.895,.905,-.10),
   (-1.90,.95,.20,.55,.885,.755,.62,.875,.43,.905,.915,-.04),
   (-1.55,.975,.17,.53,.925,.79,.63,.91,.45,.985,1.005,0),
   (-1.22,.985,.15,.51,.94,.80,.645,.945,.48,1.075,1.10,0),
   (-.85,.965,.12,.49,.905,.79,.665,.94,.51,1.17,1.20,0),
   (-.45,.915,.11,.48,.85,.775,.69,.905,.53,1.235,1.265,0),
   (-.05,.895,.11,.48,.825,.77,.70,.885,.535,1.25,1.285,.03),
   (.32,.89,.11,.48,.815,.77,.70,.87,.525,1.20,1.245,.09),
   (.62,.895,.11,.48,.82,.77,.70,.855,.52,1.045,1.085,.12),
   (.93,.91,.11,.48,.835,.77,.69,.835,.52,.875,.895,.13),
   (1.05,.92,.12,.48,.85,.77,.64,.815,.46,.83,.845,.10),
   (1.25,.94,.13,.48,.865,.77,.60,.785,.41,.79,.80,.04),
   (1.60,.93,.14,.46,.80,.75,.58,.695,.39,.69,.70,.06),
   (1.92,.90,.14,.42,.665,.70,.54,.585,.36,.575,.58,.12),
   (2.13,.84,.14,.37,.52,.64,.49,.485,.33,.475,.475,.20),
   (2.25,.76,.17,.31,.41,.58,.45,.40,.30,.395,.395,.26)]
rows=[]
for x,w,zs,zw,zf,yf,yb,zb,yr,zr,zc,bow in S:
    half=[(w*.55,zs-.0),(w*.93,zs),(w*.985,zs+.09),(w,zw),(w*.985,zw+(zf-zw)*.55),(yf+(w-yf)*.62,zf-.035),(yf,zf),(yb,zb),
          ((yb+yr)/2+.03,(zb+zr)/2+.01),(yr,zr),(yr*.5,(zr+zc*2)/3),]
    pts=[(0,zs)]+half+[(0,zc)]+[(-y,z) for y,z in half[::-1]]
    rows.append([(x-bow*(y/.9)**2,y,z) for y,z in pts])
n=len(rows[0]); verts=[p for r in rows for p in r]; faces=[]
for i in range(len(rows)-1):
    for j in range(n): faces.append((i*n+j,i*n+(j+1)%n,(i+1)*n+(j+1)%n,(i+1)*n+j))
def cap(i):   # quads between the left and the right half
    h=n//2; b=i*n
    return [(b+0,b+1,b+n-1)]+[(b+k,b+k+1,b+n-k-1,b+n-k) for k in range(1,h-1)]+[(b+h-1,b+h,b+h+1)]
faces+=cap(0)+cap(len(rows)-1)
body=obj("body",verts,faces,"paint")
# creases: the sill and the edge of the tail
bm=bmesh.new(); bm.from_mesh(body.data); cl=bm.edges.layers.float.new("crease_edge") if "crease_edge" not in bm.edges.layers.float else bm.edges.layers.float["crease_edge"]
bm.verts.ensure_lookup_table()
for e in bm.edges:
    a,b=sorted(v.index for v in e.verts); ra,ca,rb,cb=a//n,a%n,b//n,b%n
    if ca==cb and ca in(2,n-2): e[cl]=.8
    if ra==rb==1 and 3<=min(ca,cb) and max(ca,cb)<=n-3: e[cl]=.55
    if ca==cb and ca in(10,n-10) and 5<=ra<=10: e[cl]=.55
    if ca==cb and ca in(7,n-7) and 3<=ra<=14: e[cl]=.3
bm.to_mesh(body.data); bm.free()
apply(body,"SUBSURF",levels=3,render_levels=3)

# --- openings cut into the body
def cut(tool):
    active(body); m=body.modifiers.new("b","BOOLEAN"); m.operation="DIFFERENCE"; m.object=tool; m.solver="EXACT"; m.material_mode="TRANSFER"
    bpy.ops.object.modifier_apply(modifier="b"); D.objects.remove(tool)
WHEELS=[(1.23,.655,.925,.335,.245),(-1.23,.64,.965,.35,.30)]   # x, inner y, outer y, radius, half tread unused
for x,yi,yo,r,_ in WHEELS:
    for s in(1,-1):
        cut(cyl("arch",r+.035,s*(yi-.10),s*1.3,x,r+.005,"dark"))
def box(x0,x1,y0,y1,z0,z1,bevel=.03,material="dark"):
    return prism("tool",[(x0,y0),(x1,y0),(x1,y1),(x0,y1)],"z",z0,z1,material,bevel)
# nose: one wide mouth and two outer ducts
cut(prism("t",[(-.50,.20),(.50,.20),(.44,.335),(-.44,.335)],"x",1.85,2.6,"dark",.03))
for s in(1,-1):
    cut(prism("t",[(s*.57,.20),(s*.80,.22),(s*.79,.40),(s*.60,.335)][::s],"x",1.72,2.6,"dark",.025))
# hood: one broad outlet
cut(prism("t",[(1.52,-.36),(1.52,.36),(1.36,.42),(1.30,.30),(1.30,-.30),(1.36,-.42)],"z",.70,1.2,"dark",.02))
# louvres over the front wheels
for s in(1,-1):
    for k in range(4):
        x=1.075+k*.085; cut(prism("t",[(x,s*.69),(x+.05,s*.69),(x+.04,s*.83),(x-.01,s*.83)][::s],"z",.80,1.0,"dark",.006,2))
    # ducts in front of the rear wheels, and behind the front wheels
    cut(prism("t",[(-.50,.56),(-.68,.80),(-.79,.80),(-.72,.52)][::-1],"y",s*.86,s*1.2,"dark",.02))
    cut(prism("t",[(.80,.20),(.70,.20),(.74,.60),(.80,.62)],"y",s*.84,s*1.2,"dark",.015))
# rear: diffuser and mesh panel
cut(prism("t",[(-.62,.10),(.62,.10),(.56,.43),(-.56,.43)],"x",-2.6,-1.95,"dark",.03))
for s in(1,-1): cut(prism("t",[(s*.60,.50),(s*.80,.52),(s*.79,.60),(s*.58,.585)][::s],"x",-2.6,-2.08,"dark",.015))
# slats in the engine lid
for k in range(5):
    x=-1.43-k*.085; cut(prism("t",[(x,-.33),(x+.045,-.33),(x+.045,.33),(x,.33)],"z",.86,1.3,"dark",.006,2))

# --- pieces that sit on the body
def add(o,smooth=40):
    active(o); bpy.ops.object.shade_smooth_by_angle(angle=math.radians(smooth)); return o
parts=[]
P=lambda *a,**k: parts.append(add(prism(*a,**k)))
# splitter, skirts, diffuser
outline=[(1.70,.90),(1.95,.865),(2.12,.76),(2.24,.55),(2.315,.28),(2.335,0)]
P("splitter",[(1.62,.90)]+outline+mirrored(outline)+[(1.62,-.90)],"z",.105,.132,"carbon",.008,2)
for s in(1,-1):
    P("skirt",[(.84,s*.78),(.84,s*.89),(.30,s*.885),(-.45,s*.915),(-.82,s*.97),(-.82,s*.78)][::s],"z",.10,.135,"carbon",.01,2)
    P("canard",[(1.78,s*.86),(2.00,s*.80),(1.94,s*.90),(1.76,s*.955)][::s],"z",.315,.327,"carbon",.004,1)
    P("rearfin",[(-2.0,.13),(-2.30,.17),(-2.30,.33),(-2.05,.36)],"y",s*.60,s*.615,"carbon",.003,1)
for y in(-.42,-.25,-.085,.085,.25,.42): P("fin",[(-1.95,.13),(-2.33,.16),(-2.30,.31),(-2.0,.36)],"y",y-.006,y+.006,"carbon",.002,1)
P("floor",[(-1.9,-.66),(-2.30,-.62),(-2.30,.62),(-1.9,.66)],"z",.125,.145,"carbon",.006,1)
# exhausts
for s in(1,-1):
    o=cyl("pipe",.047,-.0,.16,0,0,"metal",48); o.rotation_euler=(0,0,math.pi/2); o.location=(-2.20,s*.10,.40); active(o); bpy.ops.object.transform_apply(); parts.append(add(o))
    o=cyl("bore",.039,-.0,.163,0,0,"dark",48); o.rotation_euler=(0,0,math.pi/2); o.location=(-2.20,s*.10,.40); active(o); bpy.ops.object.transform_apply(); parts.append(add(o))
# wing: a real aerofoil on two swan necks
def aerofoil(chord,thick,camber,n=26):
    up,lo=[],[]
    for i in range(n+1):
        t=(1-math.cos(math.pi*i/n))/2; y=5*thick*(.2969*t**.5-.126*t-.3516*t*t+.2843*t**3-.1036*t**4); c=-camber*4*t*(1-t)
        up.append((-t*chord,(c+y)*chord)); lo.append((-t*chord,(c-y)*chord))
    return up+lo[-2:0:-1]
def wing(x,z,chord,half,angle,name):
    a=math.radians(angle); pts=[(x+px*math.cos(a)+pz*math.sin(a),z-px*math.sin(a)+pz*math.cos(a)) for px,pz in aerofoil(chord,.10,.06)]
    parts.append(add(prism(name,pts,"y",-half,half,"carbon"),35))
wing(-1.86,1.315,.33,.90,8,"wing"); wing(-2.175,1.385,.13,.90,24,"flap")
for s in(1,-1):
    P("endplate",[(-1.80,1.20),(-1.83,1.37),(-2.02,1.44),(-2.33,1.47),(-2.34,1.30),(-2.22,1.20)],"y",s*.90,s*.914,"carbon",.005,2)
    neck=[(-1.62,.94),(-1.70,1.18),(-1.80,1.345),(-1.93,1.385),(-2.03,1.365),(-2.03,1.335),(-1.94,1.345),(-1.845,1.31),(-1.775,1.17),(-1.76,.90)]
    P("neck",neck,"y",s*.37,s*.388,"carbon",.006,2)
    # mirror
    o=prism("mirror",[(.63,s*.85),(.55,s*.85),(.56,s*1.00),(.66,s*.99)][::s],"z",.93,1.045,"paint",.028,4); parts.append(add(o,60))
    P("mirrorglass",[(.548,s*.865),(.555,s*.865),(.562,s*.985),(.552,s*.985)][::s],"z",.945,1.03,"glass",.002,1)
    P("mirrorarm",[(.62,s*.72),(.58,s*.72),(.59,s*.88),(.62,s*.88)][::s],"z",.935,.955,"carbon",.005,2)
# roof scoop, aerial, tow hooks, wiper
P("aerial",[(-.62,-.004),(-.66,-.004),(-.66,.004),(-.62,.004)],"z",1.2,1.36,"dark",.002,1)
P("hook",[(2.20,.485),(2.29,.485),(2.29,.50),(2.20,.50)],"z",.34,.40,"caliper",.005,2)

# --- wheel, made once per axle
def wheel(r,width,name):
    made=[]; seg=72
    def ring(profile,material,nm,segs=seg):
        k=len(profile); v=[(p[0]*math.cos(a),p[1],p[0]*math.sin(a)) for i in range(segs) for a in[2*math.pi*i/segs] for p in profile]
        made.append(add(obj(nm,v,[(i*k+j,i*k+j+1,((i+1)%segs)*k+j+1,((i+1)%segs)*k+j) for i in range(segs) for j in range(k-1)],material),35))
    h=width/2; R=r*.735
    ring([(R,-h*.92),(R+.012,-h),(r-.03,-h*.98),(r-.006,-h*.86),(r,-h*.7),(r,-h*.30),(r-.007,-h*.285),(r-.007,-h*.235),(r,-h*.22),(r,h*.22),(r-.007,h*.235),(r-.007,h*.285),(r,h*.30),(r,h*.7),(r-.006,h*.86),(r-.03,h*.98),(r-.055,h*1.0),(r-.06,h*1.012),(R+.016,h*1.0),(R,h*.93)],"rubber","tyre")
    ring([(R+.002,h*.90),(R+.006,h*.985),(R-.008,h*.99),(R-.016,h*.90),(R-.028,h*.5),(R-.03,-h*.9)],"rim","barrel")
    ring([(.03,h*.02),(R*.80,h*.02),(R*.80,-h*.1),(.03,-h*.1)],"disc","disc")
    ring([(0.0001,h*.66),(.026,h*.66),(.034,h*.62),(.034,h*.3)],"caliper","nut",48)
    ring([(.034,h*.52),(.062,h*.50),(.070,h*.44),(.070,h*.1)],"rim","hub",64)
    for i in range(10):   # ten spokes, in pairs
        a0=2*math.pi*(i//2)/5+(.17 if i%2 else -.17)
        v=[]
        for d,w,y,t in[(.055,.020,.50,.16),(R*.45,.0135,.60,.15),(R*.80,.0115,.74,.14),(R-.004,.0165,.88,.16)]:
            a=a0+(.055 if i%2 else -.055)*(d/R)
            for sx,sy in[(-1,0),(-.55,1),(.55,1),(1,0),(1,-1),(-1,-1)]:
                ww=w*sx; yy=(y+(.0 if sy==1 else -.05 if sy==0 else -.28))*h
                v.append((d*math.cos(a)-ww*math.sin(a),yy,d*math.sin(a)+ww*math.cos(a)))
        made.append(add(obj("spoke",v,[(6*i+k,6*i+(k+1)%6,6*i+6+(k+1)%6,6*i+6+k) for i in range(3) for k in range(6)]+[(0,1,2,3,4,5),(18,19,20,21,22,23)],"rim"),30))
    active(made[0]); [m.select_set(True) for m in made]; bpy.ops.object.join(); o=made[0]; o.name=name; o.data.name=name; return o
wf,wr=wheel(.335,.27,"wheel_front"),wheel(.35,.325,"wheel_rear")

def caliper(x,r,y,s):
    pts=[(x+r*math.cos(a),r/ r*0+.34+r*math.sin(a)) for a in[math.radians(q) for q in range(125,236,11)]]+[(x+(r-.065)*math.cos(a),.34+(r-.065)*math.sin(a)) for a in[math.radians(q) for q in range(235,124,-11)]]
    P("caliper",pts,"y",s*(y-.03),s*(y+.035),"caliper",.008,2)
for s in(1,-1): caliper(1.23,.232,.80,s); caliper(-1.23,.238,.81,s)
active(parts[0]); [p.select_set(True) for p in parts]; bpy.ops.object.join(); trim=parts[0]; trim.name="trim"
active(body); bpy.ops.object.shade_smooth_by_angle(angle=math.radians(38))

for base,x,yo,r,width in[(wf,1.23,.925,.335,.27),(wr,-1.23,.97,.35,.325)]:
    for s in(1,-1):
        o=base if s==1 else base.copy()
        if s==-1: C.collection.objects.link(o)
        o.location=(x,s*(yo-width/2),r); o.rotation_euler=(0,0,0 if s==1 else math.pi)
        o.name=f"{'front' if x>0 else 'rear'}_{'left' if s==1 else 'right'}"
# --- where every face of the body finds its paint: five views side by side in one picture
W,H,PX=2048,2560,431
VIEW={"left":(0,0),"right":(0,604),"top":(0,1208),"front":(0,2078),"rear":(1000,2078)}   # upper left corner in pixels
def uv(view,x,y,z):
    ox,oy=VIEW[view]; a,b={"left":(2.37-x,1.4-z),"right":(x+2.38,1.4-z),"top":(x+2.38,1.0-y),"front":(y+1.0,1.1-z),"rear":(1.0-y,1.1-z)}[view]
    return (ox+a*PX)/W,1-(oy+b*PX)/H
layer=body.data.uv_layers.new(name="UVMap")
for p in body.data.polygons:
    nx,ny,nz=p.normal; cx=p.center.x
    cabin=p.center.z>.90 and abs(p.center.y)<.72 and -1.15<cx<.80 and abs(ny)>.34
    v=("left" if ny>0 else "right") if cabin else "left" if ny>.66 else "right" if ny<-.66 else "front" if nx>.72 and cx>1.9 else "rear" if nx<-.72 and cx<-1.9 else "top"
    for l in p.loop_indices: layer.data[l].uv=uv(v,*body.data.vertices[body.data.loops[l].vertex_index].co)
print("faces",sum(len(o.data.polygons) for o in D.objects))
bpy.ops.wm.save_as_mainfile(filepath=str(Path(__file__).with_name("car.blend")))
