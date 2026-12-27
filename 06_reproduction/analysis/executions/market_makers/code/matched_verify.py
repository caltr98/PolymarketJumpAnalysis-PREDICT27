"""Verify the comparison against the archived paper slots and independent SQL classifications."""
from matched_io import dst,connection,waits
import pandas as pd

counts="""select count(*) records, count_if(market%32<>{i}) wrong_bucket,
count_if(pre>full_n or pre_other>full_other or qty<=0 or usd<0 or usd>qty/1e6) invalid,
count_if(qty=20000) tiny,sum(circ) circular,sum(exact) exact from r"""
prior="""select count(*) joined,
count_if(e.maker<>wallet or e.taker<>other or e.exact<>r.exact or e.ts//86400<>r.day) disagreement,
count_if(pre<>least(e.m_pre.up_wallets,e.m_pre.down_wallets) or pre_other<>least(e.t_pre.up_wallets,e.t_pre.down_wallets)) prior_diff,
count_if(full_n<>least(e.m.up_wallets,e.m.down_wallets) or full_other<>least(e.t.up_wallets,e.t.down_wallets)) full_diff,
count_if((qty=20000)<>(e.shares=0.02)) size_class_changes,
count_if(round(qty/1e6,6)<>round(e.shares,6)) size_changes
from r join 'execution_rows/{i}.parquet' e on e.market=r.market and e.ord=r.bl::bigint*1000000+r.li where r.circ"""
source="""select count(*) paper_rows,count_if(r.bl is null) missing,
count_if(f.maker<>r.wallet or f.taker<>r.other or f.circular<>r.circ or f.exact<>r.exact or f.jump_slot<>s.isjump) labels,
count_if(round(f.price,6)<>round(r.usd*1e6/r.qty,6)) price_diff
from '{waits}/full/bucket={i}/*.parquet' f
join slots s on s.market=f.market and s.ending=(f.slot+1)*s.width
left join r on r.market=f.market and r.bl=f.block_number and r.li=f.log_index"""

def check(db,i):
    db.execute(f"create or replace temp view r as from 'comparison/rows/{i}.parquet'")
    cols=[db.sql(sql.format(i=i,waits=waits)).df() for sql in [counts,prior,source]]
    row=pd.concat(cols,axis=1)
    row.insert(0,'bucket',i)
    print(row.to_string(index=False),flush=True)
    return row

def main(db):
    db.execute("""create temp table slots as select market,t_close ending,width,true isjump from 'comparison/pairs.parquet'
        union select market,t_control,width,false from 'comparison/pairs.parquet'""")
    full=pd.concat([check(db,i) for i in range(32)])
    full.to_csv(dst/'qa/reconciliation.csv',index=False)
    print(full.sum().to_string(),flush=True)
    assert (full.records==full.paper_rows).all() and (full.joined==full.circular).all()
    assert not full['wrong_bucket invalid disagreement prior_diff full_diff missing labels'.split()].to_numpy().any()

if __name__=='__main__':main(connection())
