"""Run from the existing market maker folder, preserving the original 32 groups."""
from pathlib import Path
import os,subprocess,time
import duckdb
import numpy as np
import pyarrow as pa
dst=Path('comparison')
pairs='../../03_circular_trading/pairs/part_*.parquet'
waits='../order_execution'
dtypes='i4 i4 i4 u8 u8 u4 u4 i8 f8 u1 u1 i4 i4 i4 i4'.split()
labels='market ending day wallet other bl li qty usd circ exact pre full_n pre_other full_other'.split()
dtype=np.dtype(list(zip(labels,dtypes)))
def connection():
    db=duckdb.connect(config={'threads':4,'memory_limit':'32GB','preserve_insertion_order':False,'temp_directory':'comparison/temp'})
    db.execute('set enable_progress_bar=false')
    return db
def folders():
    for name in ('endpoints','rows','partial','rebates','tables','qa'):
        (dst/name).mkdir(parents=True,exist_ok=True)
def write(db,sql,file):
    path=dst/file
    db.execute(f"copy ({sql}) to '{path}.part' (format parquet,compression zstd)")
    Path(str(path)+'.part').replace(path)
def selected(db):
    db.execute(f"""create temp table original as select market,jump_id,t_close,t_control,width,category from '{pairs}' where t_control>0""")
    db.execute("""create temp table matched as select * from original where t_close>1777374000 and t_control>1777374000
    and greatest(t_close,t_control)<=epoch(timestamp '2026-11-28 00:00:00')""")
    write(db,"select * from matched",'pairs.parquet')
    db.execute("create temp table slots as select market,t_close ending,true jump from matched union select market,t_control,false from matched")
def check(db):
    assert db.sql("select count(*)=2598036 and count(distinct (market,t_close))=count(*) from original").fetchone()[0]
    assert db.sql("select count(distinct (market,ending))=count(*) from slots").fetchone()[0]
    db.sql("""select (select count(*) from original) original_pairs,count(*) eligible, count(distinct market) markets,
        count(distinct (market,t_control)) distinct_controls,count(*)-count(distinct (market,t_control)) reused_controls
        from matched""").df().to_csv(dst/'tables/pairs.csv',index=False)
def endpoints(db):
    for i in range(32):
        key=db.sql(f"select market,ending from slots where market%32={i} order by market,ending").fetchnumpy()
        np.stack([key['market'],key['ending']],axis=1).astype('i4').tofile(dst/f'endpoints/{i}.bin')
def read_batch(i):
    path=dst/f'{i}.bin'
    if not path.exists():subprocess.run(['comparison/scan',str(i)],check=True)
    assert path.stat().st_size%dtype.itemsize==0
    arr=np.fromfile(path,dtype)
    return pa.table({name:arr[name].copy() for name in labels})
def check_batch(db,i):
    test=db.sql(f"""select count(*) n,count(distinct (bl,li)) uniq,count_if(pre>full_n or pre_other>full_other or qty<=0 or exact>circ or usd<0) invalid,
         sum(circ) flags,sum(exact) exact_flags from 'comparison/rows/{i}.parquet'""").fetchone()
    assert test[0]==test[1] and test[2]==0
    print(i,time.asctime(),test,flush=True)
def save(db,i):
    if (dst/f'rows/{i}.parquet').exists():return
    db.register('batch',read_batch(i))
    write(db,'select * from batch',f'rows/{i}.parquet')
    db.unregister('batch')
    check_batch(db,i)
def requests(db):
    db.execute("""create temp table jobs as select wallet,day,count(*) executions from 'comparison/rows/*.parquet' group by 1,2""")
    write(db,"select j.*,a.address from jobs j left join 'addresses.parquet' a using(wallet)",'maker_days.parquet')
    print(db.sql("""select count(*) potential_days,count(distinct (wallet,day)),count_if(address is null) unknown_address,
           sum(executions) fills from 'comparison/maker_days.parquet'""").fetchall(),flush=True)
    assert db.sql("select count(*)=count(distinct (wallet,day)) from 'comparison/maker_days.parquet'").fetchone()[0]
if __name__=='__main__':
    folders()
    d=connection()
    selected(d)
    check(d)
    endpoints(d)
    for i in range(32):save(d,i)
    requests(d)
    print('matched histories complete',flush=True)

