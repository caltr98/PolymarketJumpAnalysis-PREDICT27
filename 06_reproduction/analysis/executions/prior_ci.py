from prior import *
def selected(x,sizes,dust):
    return np.take(np.take(x,list(sizes),axis=1),list(dust),axis=2).sum((1,2))
def cluster(values):
    counts=values.sum(axis=2)
    n=counts.sum(axis=0)
    p=values[:,:,1].sum(axis=0)/n
    score=(values[:,:,1]-counts*p)/n
    return counts,p,score
def ci(est,supp,influence):
    g=np.count_nonzero(supp)
    half=1.96*np.sqrt(g/(g-1)*np.square(influence).sum())
    return g,est*100,100*(est-half),100*(est+half)
def output(x):
    for name,(sizes,dust) in pops.items():
        w=selected(x,sizes,dust);n,p,u=cluster(w)
        for k in (0,1):yield name,str(k),n[:,k].sum(),w[:,k,1].sum(),*ci(p[k],n[:,k],u[:,k])
        yield name,'difference',n.sum(),w[:,:,1].sum(),*ci(p[1]-p[0],n.sum(1),u[:,1]-u[:,0])
def main():
    x=np.concatenate([np.fromfile(f'prior_ci/{i}.bin',dtype='i8').reshape(-1,4,2,2,2) for i in range(32)])
    df=pd.DataFrame(output(x),columns=['population','prior_two_sided','n','repeat','markets','repeat_pct','low','high'])
    verify(df[df.prior_two_sided!='difference'])
    print(df.head(3).to_string(index=False),len(x),flush=True)
    df.to_csv('results/prior_two_sided_ci.csv',index=False)
if __name__=='__main__':main()

