from pathlib import Path
import time,os
import duckdb
import numpy as np
db=duckdb.connect(config={'threads':4,'memory_limit':'8GB','temp_directory':'scratch','preserve_insertion_order':False})
base='../order_execution'
trades='../../00_november/trades_final.parquet'
start=time.time()
def log(*args):
    print(time.asctime(),round(time.time()-start),*args,flush=True)
def stage():
    if Path('scratch/ready').exists():return
    log('partitioning base columns')
    db.execute(f"""COPY (SELECT market,market%32 AS bucket,bl,li,ts,tx,sl,kind,up,q,oh FROM (
    SELECT try_cast(market_id as int) AS market,block_number::uint32 bl,log_index::uint32 li,timestamp::int ts,
    CASE WHEN transaction_hash IS NULL OR transaction_hash='' THEN 0 ELSE hash(lower(transaction_hash)) END tx,
    summary_log::bigint sl,CASE WHEN complement THEN if(maker_direction='BUY',2,3) WHEN complement IS NULL THEN 4 WHEN nonusdc_side='token1' THEN 0 ELSE 1 END::utinyint kind,
    (maker_direction='BUY')=(nonusdc_side='token1') AS up,token_native::bigint q,
    CASE WHEN length(order_hash)=66 THEN hash(lower(order_hash)) ELSE 0 END oh
    FROM '{trades}' WHERE block_number between 86126080 and 98079014) WHERE market IS NOT NULL)
    TO 'scratch/stage' (FORMAT parquet,partition_by(bucket),overwrite_or_ignore,compression zstd)""".replace('uint32','uinteger'))
    Path('scratch/ready').touch()
def metadata():
    db.execute(f"""CREATE TEMP TABLE m AS SELECT market,width,epoch(end_date)::bigint finish,
    CASE WHEN category0='5/15-min crypto' THEN 1 WHEN category0='Crypto (excl. 5/15 min)' THEN 2 WHEN category0='Sports & esports' THEN 3
    WHEN regexp_matches(lower(tags),'(^|[;,|])\\s*(politics|elections)\\s*([;,|]|$)') THEN 5 ELSE 4 END AS cat
    FROM (select market,width,category AS category0 from '{base}/marks/markets.parquet') a
    LEFT JOIN '../../00_november/markets_final.parquet' b ON market=try_cast(b.id AS int)""")
    db.execute(f"""CREATE TEMP TABLE hashes AS SELECT block_number bl,summary_log sl,((block_number::bigint<<32)+summary_log+delta) AS th FROM '{base}/order_audit/match_ids.parquet'""")
    log(db.sql('select cat,count(*),count(distinct market),min(width),max(width) from m group by all').fetchall())
    log(db.sql(f"select category,count(*) from '{base}/marks/markets.parquet' group by 1").fetchall())
def query(i):
    return f"""SELECT f.market,bl,li,ts,(f.slot+1)*width AS ending,finish,cat,kind,up,
     f.maker,f.taker,tx,coalesce(sl,-1) AS summary,oh,coalesce(th,0) takerid,coalesce(q,round(f.shares*1e6))::bigint amount,
     round(f.shares*1e6)::bigint reconstructed,f.price, f.jump_slot,f.circular,f.exact,
     f.slot=ts//width slot_ok, q IS NULL q_missing
     FROM 'scratch/stage/bucket={i}/*.parquet' s
     JOIN '{base}/full/bucket={i}/*.parquet' f ON f.market=s.market AND bl=f.block_number AND li=f.log_index
     JOIN m ON m.market=f.market LEFT JOIN hashes USING(bl,sl)
     ORDER BY f.market,bl,li"""
def emit(rows,out):
    cols=[rows.column(k).to_numpy(zero_copy_only=False) for k in rows.schema.names]
    data=np.rec.fromarrays(cols,formats='i4,u4,u4,i4,i4,i8,u1,u1,u1,u8,u8,u8,i8,u8,u8,i8,i8,f8,u1,u1,u1,u1,u1')
    data.tofile(out)
def save(i):
    path=Path(f'input/{i}.bin')
    if path.exists():return
    with path.with_suffix('.part').open('wb') as out:
        for batch in db.execute(query(i)).fetch_record_batch(250000):emit(batch,out)
    path.with_suffix('.part').rename(path)
    log('ready',i,path.stat().st_size)
if __name__=='__main__':
    stage()
    metadata()
    for i in range(32):save(i)
    log('done')
