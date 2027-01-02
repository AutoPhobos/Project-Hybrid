"""Car to one small JSON file: positions, normals, uv and baked ambient shading, as whole numbers in base64."""
import bpy,json,base64,random
from pathlib import Path
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
HERE=Path(__file__).parent; OUT=HERE.parents[1]/"project_hybrid/web/model/car.json"
bpy.ops.wm.open_mainfile(filepath=str(HERE/"car.blend")); D=bpy.data
allv,allf=[],[]
for o in D.objects:
    b=len(allv); allv+=[o.matrix_world@v.co for v in o.data.vertices]; allf+=[[b+i for i in p.vertices] for p in o.data.polygons]
b=len(allv); allv+=[Vector(p) for p in[(-9,-9,0),(9,-9,0),(9,9,0),(-9,9,0)]]; allf.append([b,b+1,b+2,b+3])
tree=BVHTree.FromPolygons(allv,allf)
random.seed(1); DIRS=[]
while len(DIRS)<40:
    v=Vector([random.uniform(-1,1) for _ in range(3)])
    if .1<v.length<1: DIRS.append(v.normalized())
def shade(p,n):
    hit=tot=0
    for d in DIRS:
        c=d.dot(n)
        if c<0: d=-d; c=-c
        tot+=c; r=tree.ray_cast(p+n*.006,d,1.1)
        if r[0] is not None: hit+=c*(1-r[3]/1.1)**.7
    return max(.0,1-hit/tot)
def part(objs,name):
    groups={}
    for o in objs:
        me=o.data; me.calc_loop_triangles(); uv=me.uv_layers.active; w=o.matrix_world if name=="static" else None
        cn=me.corner_normals; cache={}
        for t in me.loop_triangles:
            m=me.materials[t.material_index].name.split(".")[0]
            if m=="paint" and o.name!="body": m="shell"
            g=groups.setdefault(m,{"k":{},"p":[],"n":[],"u":[],"a":[],"i":[]})
            for l,vi in zip(t.loops,t.vertices):
                co=me.vertices[vi].co; n=Vector(cn[l].vector); u=tuple(uv.data[l].uv) if uv and m=="paint" else (0,0)
                key=(o.name,vi,tuple(round(c*20) for c in n),round(u[0]*4096),round(u[1]*4096)); k=g["k"].get(key)
                if k is None:
                    k=g["k"][key]=len(g["p"]); wp,wn=o.matrix_world@co,(o.matrix_world.to_3x3()@n).normalized()
                    ck=(vi,key[2])
                    if ck not in cache: cache[ck]=shade(wp,wn)
                    g["p"].append(wp if name=="static" else co); g["n"].append(wn if name=="static" else n); g["u"].append(u); g["a"].append(cache[ck])
                g["i"].append(k)
    out={}
    b64=lambda a:base64.b64encode(a.tobytes()).decode()
    for m,g in groups.items():
        p=np.array([tuple(v) for v in g["p"]]); n=np.array([tuple(v) for v in g["n"]])
        q=lambda a:np.stack([a[:,0],a[:,2],-a[:,1]],1)      # y up for the browser
        it=np.array(g["i"],np.uint32); small=len(p)<65536
        out[m]={"p":b64(np.round(q(p)*10000).astype("<i2")),"n":b64(np.round(q(n)*127).astype("i1")),"a":b64(np.round(np.array(g["a"])*255).astype("u1")),"i":b64(it.astype("<u2" if small else "<u4")),"wide":not small}
        if m=="paint": out[m]["u"]=b64(np.round(np.array(g["u"])*65535).astype("<u2"))
    return out
wheels=[o for o in D.objects if o.name in("front_left","rear_left")]
res={"static":part([o for o in D.objects if o.name in("body","trim")],"static")}
for o in wheels: res[o.name.split("_")[0]]=part([o],"wheel")
res["wheels"]=[[o.name.split("_")[0],round(o.location.x,4),round(o.location.z,4),round(-o.location.y,4)] for o in D.objects if o.name.startswith(("front_","rear_"))]
OUT.write_text(json.dumps(res,separators=(",",":"))+"\n",newline="\n")
print("saved",OUT)
