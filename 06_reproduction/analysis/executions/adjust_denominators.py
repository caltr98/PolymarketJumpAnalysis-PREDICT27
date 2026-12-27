"""Recompute the dominant-wallet sensitivity with each simulated population at risk."""
from review import *
source=Path('tests/results/c_shuffled.csv.gz')
out=Path('results/c_by_draw.csv.gz')
def extract(c):
    return sum(cdata(i)[c] for i in range(32))
def totals(x,cc,ss,tt):
    y=np.take(np.take(np.take(x,cc,axis=1),ss,axis=2),tt,axis=3)
    return y.sum(axis=(1,2,3))
def simulated(x):
    t=x[:,0].reshape(-1)
    return np.divide(100.*x[:,1],t,out=np.full(len(x),np.nan),where=t>0)
def measure(r):
    n=int(np.isfinite(r[1:]).sum())
    if not n:return [np.nan]*8+[0]
    v=r[1:];m=np.nanmean(v);lo,hi=np.nanpercentile(v,[2.5,97.5])
    return [m,lo,hi,r[0]-m,r[0]-hi,r[0]-lo,m/r[0] if r[0] else np.nan,(v>=r[0]).sum(),n]
def update(table,k,g):
    r=simulated(g)
    row=table.loc[k]
    assert row.total==g[0,0] and abs(row.observed_pct-r[0])<0.000006
    table.loc[k,metrics]=measure(r)
def group(cell,slot,df,key):
    a,b,c=(maps[j][s] for j,s in enumerate(key))
    x=totals(cell,a,b,c)[:,: ,0,:].sum(axis=1)
    y=totals(slot,a,b,c)[:,2,:]
    return x,y
def what(row,x,y):
    if row.unit=='slots':return y[:,[0,1 if row.closure=='1%' else 2]]
    return x[:,[0,idx[row.kind]+int(row.closure=='exact' and row.kind not in alone)]]
def correct(df,cell,slot):
    for key,part in df[df.population=='without the dominant 0.02 wallet'].groupby(['markets_group','slots','timing']):
        x,y=group(cell,slot,df,key)
        for k,r in part.iterrows():
            j=names.index(r.shuffled_within);z=what(r,x,y)
            update(df,k,z[np.r_[0,1+j*N:1+(j+1)*N]])
idx={'any circular return':1,'two trades':3,'split return':5,'triangle':7,'next equal-size trade of the pair reverses':9,'maker changed by the shuffle':10}
alone={'next equal-size trade of the pair reverses','maker changed by the shuffle'}
metrics='shuffled_pct shuffled_low shuffled_high excess_pp excess_low excess_high shuffled_over_observed shuffles_at_or_above_observed defined_draws'.split()
names=['same slot, side, size and price','same slot, side and size','same slot and side']
maps=[dict(zip(['All markets','5/15-min crypto','Other crypto','Sports and esports','Other, incl. politics','Politics and elections'],cats.values())),
      dict(zip(['all slots','non-jump slots','jump slots','adjacent-slot jumps','jumps after a gap'],slots.values())),
      {'all':range(4),'before scheduled end':[0],'at scheduled end':[1],'after scheduled end':[2]}]
if __name__=='__main__':
    df=pd.read_csv(source);df['defined_draws']=99
    old=df['shuffled_pct'].copy()
    correct(df,extract('cell'),extract('slot'))
    df=df.round(5)
    change=(df.shuffled_pct-old).abs()
    print(len(df),'rows,',int((change>0).sum()),'changed,',change.max(),'pp maximum, valid draws',df.defined_draws.min(),flush=True)
    assert (change[df.population!='without the dominant 0.02 wallet']==0).all()
    df.to_csv(out,index=False)

