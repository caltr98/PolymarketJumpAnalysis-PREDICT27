"""Read the extracted decoded partitions in block order."""
from prepare import *
db.execute("set threads=4;set memory_limit='8GB';set enable_progress_bar=false")
Path('native').mkdir(exist_ok=True)
def write(sql,path,formats):
    with path.with_suffix('.part').open('wb') as out:
        for batch in db.execute(sql).to_arrow_reader(500000):
            np.rec.fromarrays([x.to_numpy(zero_copy_only=False) for x in batch.columns],formats=formats).tofile(out)
    path.with_suffix('.part').rename(path)
def rawsql(lo,hi):
    return f"""WITH ordered AS (SELECT bl,li,sm,buy,qty,asset,bad,first_value(if(sm,struct_pack(
    sl:=li,b:=buy,token:=asset),NULL) ignore nulls) OVER (partition by bl,contract order by li
    rows between current row and unbounded following) s FROM 'decoded/*.parquet' WHERE bl between {lo} and {hi})
    SELECT bl,li,qty,buy,CASE WHEN bad OR s.sl IS NULL OR ((s.b=buy)<>(s.token<>asset)) THEN 2
    ELSE (s.b=buy)::int END comp,coalesce(s.sl,0) FROM ordered WHERE NOT sm ORDER BY bl,li"""
def tx():
    path=Path('native/tx.bin')
    if not path.exists():write(f"select block_number,log_index-1,tx60 from '{base}/in/matches.parquet' order by 1,2",path,'u4,u4,u8')
def one(lo):
    path=Path(f'native/records{lo}.bin')
    if path.exists():return
    write(rawsql(lo,min(lo+249999,98079014)),path,'u4,u4,i8,u1,u1,u4')
    log('completed',lo,path.stat().st_size//22)
def checks():
    log(db.sql("select contract,sm,count(*),count_if(bad),min(qty) from 'decoded/*.parquet' group by all").fetchall())
    log(db.sql(f"select count(*),count(distinct tx60) from '{base}/in/matches.parquet'").fetchall())
    log(db.sql("select sum(n) from (select count(*) n from 'decoded/*.parquet' where not sm)").fetchone())
if __name__=='__main__':
    tx()
    for lo in range(86126080,98079015,250000):
        one(lo)
    checks()
    log('done')
