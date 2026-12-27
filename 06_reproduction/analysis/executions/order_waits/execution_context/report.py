import numpy as np, pandas as pd, duckdb
raw=np.fromfile('stats_context.bin',dtype='float64')
prices=raw[:28800].reshape(40,12,2,30)
sides=raw[28800:].reshape(40,12,2,13)
w='1s 2s 5s 10s 30s 60s 1fill 5fills 10fills 25fills 50fills adjacent'.split()
cols='n pre post both move closer tie back stay priorGap afterGap dist signedPre signedAfter signedDist'.split()+[f'{s}{t}' for s in ['threshold','within','toward'] for t in (1,2,5,10,20)]
vol='n seen fills usd shares wallets seconds block tx direction equal better compatible'.split()
groups={'opening':[0],'middle':[1],'closing':[2],'all_legs':[0,1,2],'matched_controls':[36],'matched_jumps':[37],'individual_exact':[38],'group_exact':[39],'all':list(range(4,36))}
for j,label in enumerate(['never','individual','group','outside','jump']):
    groups[label]=[k for k in groups['all'] if (k-4)&(1<<j)]
    groups['without_'+label]=sorted(set(groups['all'])-set(groups[label]))
for k in groups['all']:
    if prices[k,0,0,0]:groups['cell_'+format(k-4,'05b')]=[k]
def table(arr,fields,variants):
    data=np.array([arr[g].sum(axis=0) for g in groups.values()])
    index=pd.MultiIndex.from_product([list(groups),w,variants],names=['sample','window','type'])
    return pd.DataFrame(data.reshape(-1,len(fields)),columns=fields,index=index)
p=table(prices,cols,['nearest','vwap'])
v=table(sides,vol,['before','after'])
assert (p['back']<=p.closer).all() and (p.closer<=p.move).all() and (p.move<=p.both).all()
assert (v.compatible<=v.direction).all() and (v.direction<=v.seen).all()
for col in ['closer','back','stay','tie']:p[col+'_pct']=100*p[col]/p.move
for col in cols[9:15]:p[col+'_pp']=p[col]/p.both/10000
p.to_csv('prices.csv');v.to_csv('activity.csv')
db=duckdb.connect()
for unit in ['markets','pairs']:
    print(unit,db.sql(f"select count(*),sum(n),sum(moved),sum(closer),sum(back),count_if(moved>0),avg(closer/nullif(moved,0)),avg(back/nullif(moved,0)) from '{unit}_context.csv'").fetchall())
db.sql("""copy (with a as (select *,sum(moved) over()-moved den,sum(closer) over()-closer num,sum(back) over()-back exact_n from 'markets_context.csv') select market,n,moved,num/den closer_without,exact_n/den back_without from a order by n desc) to 'leave_one_out.csv' (header)""")
print(db.sql("select min(closer_without),max(closer_without),min(back_without),max(back_without) from 'leave_one_out.csv'").fetchall())
print(p.xs(('1fill','nearest'),level=(1,2)).iloc[:19][['n','both','move','closer','back','closer_pct','back_pct','stay_pct']].round(3).to_string())
