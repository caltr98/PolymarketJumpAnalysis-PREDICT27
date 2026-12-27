"""Reconcile draws against C, pair the jump and non-jump rates and apply C to A."""
from pathlib import Path
import numpy as np,pandas as pd,sys
N=99
C=np.dtype([("cell","i8",(5,3,4,4,2,11)),("slot","i8",(5,3,4,5,3)),("markets","i8",5),("share","f8",(5,2))])
B=np.dtype([('n','i8'),('multi','i8'),('mobile','i8'),('kept','i8'),('moved','i8',99),('spec','i8',(5,3,4,2,3,103))])
rules=['slot, side, quantity and price','slot, side and quantity','slot and side']
cats={'all':range(5),'short crypto':[0],'other crypto':[1],'sports':[2],'other':[3,4],'politics and elections':[4]}
pops={'all':(range(4),range(2)),'exclude 0.02':([1,2,3],range(2)),'exclude dominant wallet':(range(4),[0]),'5 shares':([1],range(2)),'10 shares':([2],range(2)),'0.02 shares':([0],range(2))}
slots={'all':[0,1,2],'nonjump':[0],'jump':[1,2],'adjacent':[1],'gap':[2]}
def cdata(i):
    c=np.fromfile(f'tests/c/{i}.bin',C)
    assert len(c)==298
    return c
def bdata(i,c):
    b=np.fromfile(f'bridge_full/{i}.bin',B).reshape(7,3)
    moved=c['cell'][1:,...,10].sum(axis=(1,2,3,4,5)).reshape(3,N)
    assert np.array_equal(b['moved'].sum(axis=0),moved),i
    assert b['kept'].sum()==0
    return b
def read(n):
    ci=[cdata(i) for i in range(n)]
    bi=[bdata(i,c) for i,c in enumerate(ci)]
    return {k:sum(z[k].sum(axis=0) for z in bi) for k in B.names},{k:sum(z[k] for z in ci) for k in C.names}
def avg(x):
    return [x.mean(),*np.percentile(x,[2.5,97.5])]
def access(b):
    def row(i):
        n=b['n'][i]
        return [rules[i],n,b['multi'][i],b['mobile'][i],b['multi'][i]-b['mobile'][i],100*b['mobile'][i]/n,*avg(100*b['moved'][i]/n)]
    return pd.DataFrame([row(i) for i in range(3)],columns=['rule','n','multiple_makers','can_change','blocked_by_self_match','can_change_pct','changed_pct','low','high'])
def measure(key,w):
    n,o,both,pre=w[:4]
    if n==0:return
    sim=w[4:]*100/n
    obs=100*o/n
    yield [*key,n,o,obs,*avg(sim),obs-sim.mean(),obs/sim.mean() if sim.mean() else None,both,pre,both*100/o if o else None,pre*100/o if o else None]
def collapse(x,groups):
    for ids in groups:x=np.take(x,list(ids),axis=0).sum(axis=0)
    return x
def panels(b):
    for i,rule in enumerate(rules):
        for k,cc in cats.items():
            for sl,ss in slots.items():
                for p,(zz,dd) in pops.items():
                    yield [rule,k,sl,p],collapse(b['spec'][i],[cc,ss,zz,dd])
def rates(b):
    for key,x in panels(b):
        for name,v in [('all',x.sum(0)),('fixed',x[0]),('one',x[1]),('both',x[2]),('either',x[1:].sum(0))]:
            if name=='fixed':assert np.all(v[4:]==v[1])
            yield from measure(key+[name],v)
def bridge(b):
    labels='rule category closing_slot population movable_legs n repeated observed_pct shuffled_pct low high excess_pp ratio two_sided before two_sided_pct before_pct'
    return pd.DataFrame(rates(b),columns=labels.split())
def gap(key,x):
    r0=x[:,0,1]/x[:,0,0]*100
    r1=x[:,1:,1].sum(axis=1)/x[:,1:,0].sum(axis=1)*100
    v=r1-r0
    for i,rule in enumerate(rules):
        s=slice(1+i*N,1+(i+1)*N)
        yield [*key,rule,*x[0,0,:],*x[0,1:,:].sum(0),r0[0],r1[0],v[0],r0[s].mean(),r1[s].mean(),*avg(v[s]),v[0]-v[s].mean(),v[s].mean()/v[0]]
def gaps(c):
    for category,cc in cats.items():
        a=np.take(c['slot'],list(cc),axis=1).sum(axis=(1,3))
        for p,pop in enumerate(list(pops)[:5]):
            for h,name in [(1,'1%'),(2,'exact')]:yield from gap([category,pop,name],np.take(a[:,:,p,:],[0,h],axis=2))
def gaptable(c):
    labels='category population closure rule nonjump_n nonjump_marked jump_n jump_marked nonjump_pct jump_pct gap_pp shuffled_nonjump_pct shuffled_jump_pct shuffled_gap_pp low high gap_change_pp share_of_gap'
    return pd.DataFrame(gaps(c),columns=labels.split())
def acheck(n,df):
    a=sum(np.fromfile(f'tests/ab/{i}.a.bin').reshape(5,5,22,15,15) for i in range(n))
    keep=df.query("category=='all' and closing_slot=='all' and movable_legs=='all' and population=='all'")
    assert (keep.n==a[:,0,0,0,1].sum()).all() and (keep.repeated==a[:,0,0,0,2].sum()).all()
def report(n):
    b,c=read(n)
    tables={'maker_reversals':bridge(b),'paired_gaps':gaptable(c),'mobility':access(b)}
    acheck(n,tables['maker_reversals'])
    for k,t in tables.items():t.round(8).to_csv(('results/' if n==32 else 'scratch/')+k+'.csv',index=False)
    print(n,'partitions reconciled',flush=True)
if __name__=='__main__':report(int(sys.argv[1]))

