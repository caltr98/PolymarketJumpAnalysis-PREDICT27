"""Independent directed motif enumeration for all 300 markets and all four saved versions."""
from collections import defaultdict,Counter
from itertools import combinations,product
import numpy as np,pandas as pd
def sides(x):
    return (x.taker,x.maker) if x.up else (x.maker,x.taker)
def ordered(v):
    timeline=sorted(v,key=lambda x:x.i)
    kinds=tuple(a.kind for a in timeline)
    if kinds not in [(0,0,0),(1,1,1),(2,0,3),(2,1,3)]:return False
    return walk(timeline)
def walk(timeline):
    net=Counter();neg=set()
    for x in timeline:
        for key,d in movements(x):
            net[key]+=d
            if net[key]<0:neg.add(key)
    return not any(net.values()) and len(neg)<=1
def movements(x):
    a,b=sides(x)
    return [(((a,0),-1),((b,0),1)),(((a,1),1),((b,1),-1)),
            (((a,1),1),((b,0),1)),(((a,0),-1),((b,1),-1))][x.kind]
def pairs(u,v,add):
    for a,b in product(u,v):
        if 200*abs(a.q-b.q)<=a.q+b.q:add((a,b),a.q==b.q)
def triple(a,b,c):
    if a.q+b.q==c.q:return True
    if 300*abs(a.q+b.q-c.q)>a.q+b.q+c.q:return False
    return 200*abs(a.q-c.q)>a.q+c.q and 200*abs(b.q-c.q)>b.q+c.q
def split(u,v,add):
    if not v:return
    for a,b in combinations(u,2):
        for c in v:
            if triple(a,b,c):add((a,b,c),a.q+b.q==c.q)
def tri(a,b,c,add):
    p,q,r=a.q,b.q,c.q
    if 300*(max(p,q,r)-min(p,q,r))<=p+q+r and ordered([a,b,c]):add((a,b,c),p==q==r)
def graph(v):
    edges=defaultdict(list);out=defaultdict(set)
    for x in v:
        a,b=sides(x);assert a!=b
        edges[a,b].append(x);out[a].add(b)
    return edges,out
def calculate(v,add):
    edges,out=graph(v)
    for (a,b),u in edges.items():
        w=edges.get((b,a),[]);pairs(u,w,add);split(u,w,add)
        for c in out[b]:
            if a<min(b,c) and (c,a) in edges:
                for x,y,z in product(u,edges[b,c],edges[c,a]):tri(x,y,z,add)
def valid(v):
    near=set();exact=set()
    def add(rows,is_exact):
        near.update(x.i for x in rows)
        if is_exact:exact.update(x.i for x in rows)
    calculate(v,add)
    return len(near^{x.i for x in v if x.mark&127}),len(exact^{x.i for x in v if x.mark&85})
def check(v):
    f=list(v.itertuples(index=False))
    return len(f),*valid(f)
if __name__=='__main__':
    a=pd.read_csv("tests/dump.csv")
    df=pd.DataFrame([[m,r,*check(v)] for (m,r),v in a.groupby(['market','rule'])],columns=['market','rule','fills','different_near','different_exact'])
    print(df.groupby('rule').sum().to_string(),flush=True)
    assert len(df)==1200 and not df.different_near.sum() and not df.different_exact.sum()
    df.to_csv('results/detector_300.csv',index=False)

