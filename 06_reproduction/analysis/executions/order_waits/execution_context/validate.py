import pandas as pd
import duckdb
orders=pd.read_csv('orders_context.csv').drop(columns=['mid'],errors='ignore')
orders.to_csv('orders_context.csv',index=False)
a=pd.read_csv('evidence_context.csv')
a['n']=a.iloc[:,1:9].sum(axis=1)
assert a.n.sum()==33208281 and a.loc[[1,3],'n'].sum()==2181296 and a.loc[[2,3],'n'].sum()==6703761
assert a.none.sum()==6020573
a['interior']=a.between+a.before_between+a.between_after+a['all']
a['overlap']=a.same+a.distinct_tx-a.interior
assert (a.overlap>=0).all() and (a.overlap<=a[['same','distinct_tx']].min(axis=1)).all()
assert a.interior.sum()==22812342
assert orders.same.sum()<=a.same.sum() and orders.different.sum()<=a.distinct_tx.sum()
print(a[['n','interior','same','distinct_tx','overlap','never_middle']])
print(a.sum().to_dict())
print(orders.sum().to_dict())
print(duckdb.sql("select sum(n),sum(observed),sum(moved),sum(closer),sum(back),sum(external),sum(group_ok),sum(individual_ok) from 'markets_context.csv'").fetchall())
p=pd.read_csv('prices.csv')
x=p.query("sample=='all' and type=='nearest' and window=='1fill'").iloc[0]
for k in ['n','both','move','closer','back']:
 print(k,x[k])
print(p.query("sample in ['all','group','outside','jump','without_jump'] and type=='nearest' and window=='5s'")[['sample','move','closer_pct','back_pct']])
