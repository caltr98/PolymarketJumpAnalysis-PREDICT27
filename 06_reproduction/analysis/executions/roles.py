"""Taker-order overlap with and without fills later or earlier as resting order."""
from pathlib import Path
import duckdb
import time
d=duckdb.connect(config={"threads":4, "memory_limit":"8GB", "temp_directory":"scratch"})
import pandas as pd
def out(sql,filename):
    r=d.sql(sql).df()
    print(filename,r.to_string(index=False),flush=True)
    r.to_csv('results/'+filename+'.csv',index=False)
def distribute():
    if Path('role/segments.ok').exists():return
    d.execute("""copy (select market,bl,li,m,t,up,q,oh,thash,market%32 bucket from 'role/joined/*.parquet') to 'role/segments'
        (format parquet,partition_by(bucket),compression zstd,overwrite_or_ignore)""")
    Path('role/segments.ok').touch()
def read(i):
    d.execute(f"create or replace temp table x as select *,((bl::bigint<<32)+li) seq from 'role/segments/bucket={i}/*.parquet'")
    d.execute("create or replace temp table taking as select market,t wallet,m other, thash id, seq,q,not up gain,true takes from x")
    d.execute("""create or replace temp table resting as select market,m wallet,t other,oh id,seq,q,up::bool gain,false takes from x
                 semi join taking on x.oh=taking.id and x.market=taking.market and x.m=taking.wallet""")
def orders(extra):
    d.execute(f"""create or replace temp table orders as select market,wallet,id,sum(q)::bigint qty,arg_min(gain,seq) gain,
        min(gain)=max(gain) consistent,min(seq) a,max(seq) b,bool_or(not takes) also_resting,
        list(distinct other) providers from (select * from taking {extra}) group by 1,2,3""")
    return d.sql("select count(*),sum(also_resting),sum(not consistent),sum(len(providers)>1) from orders").fetchone()
def pairs():
    return d.sql("""with o as (select *,lag(consistent) over w valid0,lag(gain) over w up0,lag(b) over w end0, lag(also_resting) over w rested0,
      lag(providers) over w prv from orders window w as(partition by market,wallet,qty order by a)),
      r as (select *,len(providers)=1 and len(prv)=1 single, list_has_any(providers,prv) shared from o where gain<>up0)
      select count(*),count_if(shared), count_if(single and shared),count_if(single and not shared),count_if(not single),
      count_if(also_resting or rested0),count_if(end0>=a), count_if(not valid0 or not consistent),count_if(end0<a and valid0 and consistent),count_if(end0<a and valid0 and consistent and shared) from r""").fetchone()
def segment(i):
    target=Path(f'role/directions_{i}.csv')
    if target.exists():return
    read(i)
    rows=[[label,*orders(extra),*pairs()] for label,extra in [('taker fills',''),('both roles','union all select * from resting')]]
    pd.DataFrame(rows,columns=labels.split()).to_csv(target,index=False)
def totals():
    z=pd.concat([pd.read_csv(f'role/directions_{i}.csv') for i in range(32)]).groupby('scope').sum()
    assert z.loc['taker fills','reversals']==3627219
    z['nonoverlap_consistent_pct']=100*z.unambiguous_shared/z.unambiguous_pairs
    z['shared_pct']=100*z.shared/z.reversals
    print(z.to_string(),flush=True)
    z.to_csv('results/role_overlap.csv')
labels='scope orders switch_role conflicts several reversals shared same_single different_single several_pair pair_switch chronological_overlap conflicting_pairs unambiguous_pairs unambiguous_shared'
if __name__=='__main__':
    assert Path('results/hash_verification.csv').is_file()
    distribute()
    for i in range(32):segment(i);print(i,time.asctime(),flush=True)
    totals()




