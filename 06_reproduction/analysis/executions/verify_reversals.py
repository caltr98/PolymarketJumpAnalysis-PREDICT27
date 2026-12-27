"""Independent check of every reversal and every B window in all 300 validation markets."""
import sys,collections
sys.path.insert(0,'tests')
import numpy as np,pandas as pd
from recount_types import FILL
prices=(0,10000,20000,50000,100000,200000,1000000)
windows=(5,10,25,50)
def comparisons(f,i,j):
    eligible=(f.up==f.up[j])&(f.t!=f.t[j])
    idx=np.where(eligible)[0]
    gap=abs(np.rint(f.price[idx]*1e6)-np.rint(f.price[j]*1e6))
    return [idx[(idx<j)&(gap<=p)][-50:] for p in prices],[idx[(f.end[idx]==f.end[j])&(gap<=p)] for p in prices]
def reference(f,i,j):
    earlier,slot=comparisons(f,i,j)
    ss=[v[-w:] for w in windows for v in earlier]+slot
    same=[(f.m[x]==f.m[i]) for x in ss]
    count=[z.mean() if z.size else -1 for z in same]
    vol=[f.q[x[z]].sum()/f.q[x].sum() if z.size else -1 for z,x in zip(same,ss)]
    return count+vol+[count[k] if len(ss[k])==windows[k//7] else -1 for k in range(28)]
def enumerate_pairs(f):
    last={}
    for j,key in enumerate(zip(f.t,f.q)):
        i=last.get(key)
        if i is not None and f.up[i]!=f.up[j]:yield i,j
        last[key]=j
def check(f,r):
    assert set(enumerate_pairs(f))=={(int(row[1]),int(row[2])) for row in r}
    for v in r:
        i,j=int(v[1]),int(v[2])
        assert v[3]==(f.m[i]==f.m[j])
        yield np.max(abs(v[4:]-reference(f,i,j)))
def batches():
    x=np.fromfile('tests/sample.bin',FILL);rows=pd.read_csv('tests/ab/sample_sample.csv',header=None).to_numpy()
    for market in np.unique(x['market']):
        f=np.rec.array(x[x['market']==market]);r=rows[rows[:,0]==market]
        yield [market,len(f),len(r),max(check(f,r),default=0)]
if __name__=='__main__':
    df=pd.DataFrame(batches(),columns=['market','fills','reversals','largest_error'])
    print(df.fills.sum(),df.reversals.sum(),df.largest_error.max())
    assert len(df)==300 and df.reversals.sum()==13187 and df.largest_error.max()<=0.00000051
    df.to_csv('results/recount_300.csv',index=False)

