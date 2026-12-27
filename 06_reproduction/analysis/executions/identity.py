"""Independent token and market validation using the raw filled asset, block and log."""
from pathlib import Path
import duckdb
import time
d=duckdb.connect(config={"threads":4, "memory_limit":"8GB", "temp_directory":"scratch"})
def query(sql):
    print(time.asctime(),flush=True)
    d.execute(sql)
def meta():
    query("""create temp table markets as select try_cast(id as integer) market,hash(token1) t1,hash(token2) t2
             from '../../00_november/markets_final.parquet'""")
    query("""create temp table raw as select bl,li,buy,asset from 'decoded/*.parquet' where not sm""")
def test():
    query("""copy (with r as (select f.*,buy,asset,t1,t2 from 'role/joined/*.parquet' f
    join raw using(bl,li) left join markets using(market)) select market,bl,li,thash,oh,asset,t1,t2,buy,up,
      if(asset=t1 or asset=t2,'direction','market') issue from r
      where (asset not in (t1,t2)) or ((asset=t1)<> (buy=up::boolean)) or t1 is null) to 'role/flagged.parquet' (format parquet)""")
def pre():
    query("""copy (with x as (select s.bl,s.li,s.market,s.up,asset,buy,t1,t2 from 'scratch/stage/bucket=*/*.parquet' s
         join raw using(bl,li) join (select market from '../order_execution/marks/markets.parquet') m using(market)
         left join markets using(market) where s.bl<94968833 and s.ts>=1777374000)
         select count(*) n,count_if(asset not in(t1,t2)) invalid_market,count_if(asset in (t1,t2) and (asset=t1)<>(buy=up)) bad_direction
         from x) to 'results/pre_hash_quality.csv' (header)""")
def summary():
    query("""copy (select issue,count(*) fills,count(distinct thash) taker_orders,count(distinct oh) maker_orders,
          count(distinct market) markets,min(bl) first_block,max(bl) last_block from 'role/flagged.parquet'
          group by 1) to 'results/hash_quality.csv' (header)""")
def main():
    meta()
    test()
    summary()
    pre()
if __name__=='__main__':main();print('done')

