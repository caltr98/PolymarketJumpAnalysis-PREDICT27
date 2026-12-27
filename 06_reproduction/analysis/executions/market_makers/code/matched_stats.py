"""Aggregate a partition. Pair occurrences keep the paper's reused controls."""
import numpy as np
import pandas as pd
from matched_io import connection,dst
sides=['jump','control']
groups=['circular','noncircular']
definitions=['1pct','exact']
sizes=['all','without_002','only_002']
axes=['all','5/15-min crypto','Crypto (excl. 5/15 min)','Sports & esports','Non-sports, non-crypto']
def indicators(f):
    for k in (1,10,100):
        yield 'prior_'+str(k),f.pre.to_numpy()>=k
        yield 'history_'+str(k),f.full_n.to_numpy()>=k
    yield 'prior_neither',(f.pre.to_numpy()<1)&(f.pre_other.to_numpy()<1)
    yield 'history_neither',(f.full_n.to_numpy()<1)&(f.full_other.to_numpy()<1)
def metrics(f,paid):
    yield from indicators(f)
    if paid:
        rebate=f.rebate.to_numpy()
        yield 'rebate',rebate
        for key,x in indicators(f):
            if 'neither' not in key:yield 'rebate_'+key,rebate&x
def combine(m,t):
    return (np.asarray(m,dtype='int64')<<32)+np.asarray(t,dtype='int64')
def links(pairs,df):
    a=combine(pairs.market,pairs.t_close)
    b=combine(pairs.market,pairs.t_control)
    keys=np.unique(np.r_[a,b])
    code=combine(df.market,df.ending)
    codes=np.searchsorted(keys,code)
    assert np.array_equal(keys[codes],code)
    return codes,np.searchsorted(keys,np.c_[a,b]),len(keys)
def matrix(df,with_rebates):
    base=np.array([np.ones(len(df)),df.qty.to_numpy()/1e6,df.usd.to_numpy()])
    return base,dict(metrics(df,with_rebates))
def measures(x,weights,use,k,n):
    idx=k[use]
    return np.stack([np.bincount(idx,weights=w[use]*x[use],minlength=n) for w in weights],axis=1)
def split(df,group,size):
    circ=df.circ.to_numpy()>0 if group=='1pct' else df.exact.to_numpy()>0
    tiny=df.qty.to_numpy()==20000
    use=np.ones(len(df),bool) if size=='all' else (tiny if size=='only_002' else ~tiny)
    return use,circ
def sumcells(g,mask):
    return g[mask].sum(axis=0)
def ratio(a,b):
    return np.divide(a,b,out=np.full_like(a,np.nan,dtype=float),where=b>0)
def cluster(delta,market):
    c=np.bincount(market,minlength=0).astype(float)
    s=np.bincount(market,weights=delta,minlength=len(c))
    return np.array([len(c),len(delta),s.sum(),c@c,s@c,s@s])
def gap_stats(pct,where,markets):
    if not where.any():return np.zeros(6)
    return cluster(pct[where],np.unique(markets[where],return_inverse=True)[1])
def gap_rows(rates,mask,market,cells):
    dif=rates[:,:,0]-rates[:,:,1]
    good=np.isfinite(dif)&mask[:,None]
    present=(cells[0][:,:,:,0]>0).all(axis=2)&mask[:,None]
    tests=[(dif[:,0],good[:,0],present[:,0]),(dif[:,1],good[:,1],present[:,1]),(dif[:,0]-dif[:,1],good.all(1),present.all(1))]
    for name,(delta,ok,seen) in zip(sides+['difference'],tests):
        yield name,[seen.sum(),*gap_stats(delta,ok,market),*np.nansum(rates[ok],axis=0).ravel()]
def pooled(cells,mask):
    return np.concatenate([sumcells(z,mask).reshape(-1) for z in cells])
def side_stats(cells,rates,mask,market):
    any_fill=cells[0][:,:,:,0]>0
    known=cells[1][:,:,:,0]>0
    for i,side in enumerate(sides):
        yield from one_side(side,i,cells,rates,mask,any_fill,known)
def one_side(side,i,cells,rates,mask,present,known):
    for g,name in enumerate(groups):
        block=[v[:,i,g] for v in cells]
        eligible=mask&known[:,i,g]
        counts=[mask.sum(),(mask&present[:,i,g]).sum(),eligible.sum(),np.nansum(rates[eligible,i,g])]
        yield [side,name,*counts,*pooled(block,mask)]
def summarize(key,cells,pairs,pops,gaps):
    rates=ratio(cells[2][:,:,:,0],cells[1][:,:,:,0])*100
    for cat in axes:
        mask=np.ones(len(pairs),bool) if cat=='all' else pairs.category.to_numpy()==cat
        if mask.any():tabulate([*key,cat],cells,rates,mask,pairs.market.to_numpy(),pops,gaps)
def tabulate(key,cells,rates,mask,market,pops,gaps):
    for row in side_stats(cells,rates,mask,market):pops.append([*key,*row])
    for name,row in gap_rows(rates,mask,market,cells):gaps.append([*key,name,mask.sum(),*row])
def view(x,idx,n):
    return x.reshape(2,n,3).transpose(1,0,2)[idx]
def assemble(df,pairs):
    k,idx,n=links(pairs,df)
    assert np.all(k<n)
    return k,idx,n
def parts(f,p,rule,size,with_rebates,results):
    use,circ=split(f,rule,size)
    k,idx,n=assemble(f,p)
    k=k+(~circ)*n
    weights,m=matrix(f,with_rebates)
    accumulate(f,p,rule,size,(k,idx,n),use,weights,m,results)
def accumulate(f,p,rule,size,index,use,weights,m,results):
    k,idx,n=index
    calc=lambda x,valid:view(measures(x,weights,valid,k,2*n),idx,n)
    total=calc(use,use)
    checked=calc(use,use&f.known.to_numpy()) if 'rebate' in m else total
    for name,x in m.items():summarize([rule,size,name],[total,checked if name.startswith('rebate') else total,calc(x,use)],p,*results)
keys=['criterion','size','characteristic','category']
pc=keys+['endpoint','group','pairs','present','known_slots','slot_pct_sum']+[a+'_'+b for a in ('total','known','passing') for b in ('fills','shares','usd')]
columns=[s+'_'+g for s in sides for g in groups]
gc=keys+['contrast','pairs','both_present','markets','used','sum','nn','sn','ss']+columns
def load(db,i,rebates):
    q="false as known,false as rebate"
    src=f"'comparison/rows/{i}.parquet' r"
    if rebates:q,src='a.wallet is not null as known,b.wallet is not null as rebate',src+' left join asked a using(wallet,day) left join paid b using(wallet,day,market)'
    return db.sql(f"select r.*,{q} from {src}").df()
def partition(db,i,rebates,folder):
    p=db.sql(f"select * from 'comparison/pairs.parquet' where market%32={i}").df()
    f=load(db,i,rebates)
    results=([],[])
    assert (f.rebate<=f.known).all() and set(p.category)<=set(axes)
    for rule in definitions:
        for size in sizes:parts(f,p,rule,size,rebates,results)
    store(i,results,folder)
def store(i,results,folder):
    for name,rows,labels in zip(['pop','gap'],results,[pc,gc]):
        pd.DataFrame(rows,columns=labels).to_csv(folder/f'{name}_{i}.csv',index=False)
    print(i,flush=True)

