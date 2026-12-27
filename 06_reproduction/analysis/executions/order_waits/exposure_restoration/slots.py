from pathlib import Path
import duckdb
db=duckdb.connect(config={'threads':2,'memory_limit':'2GB'})
base='../../../circular/'
Path('slots').mkdir(exist_ok=True)
for i in range(512):
    tag=f'{i:03}'
    out=f'slots/{tag}.parquet'
    if Path(out).exists(): continue
    f=base+'delivery/circ/frame/part_'+tag+'.parquet'
    s=base+'report_in/gpu/all_slots/*_'+tag+'.parquet'
    p=base+'report_in/pairs/jump_'+tag+'.parquet'
    db.execute(f"""COPY (WITH x AS (
      SELECT market,t_close,is_jump,price,pre_price,t_pre,f.width,f.usd,f.pricing_rows,
      coalesce(unrestricted_inclusive_flag,false) inc, coalesce(unrestricted_exact_flag,false) ex,
      coalesce(unrestricted_inclusive_usd,0) ci, coalesce(unrestricted_exact_usd,0) ce
      FROM '{f}' f LEFT JOIN '{s}' USING(market,t_close)
    ), controls AS (SELECT market,t_control AS t_close,count(*) AS weight FROM '{p}' WHERE match_status='matched' GROUP BY 1,2),
    treated AS (SELECT market,t_close,1 AS wt FROM '{p}' WHERE match_status='matched')
    SELECT x.*,coalesce(weight,0)+coalesce(wt,0) AS paired
    FROM x LEFT JOIN controls USING(market,t_close) LEFT JOIN treated USING(market,t_close)
    ) TO '{out}' (FORMAT PARQUET,COMPRESSION ZSTD)""")
    if i%64==0:print(tag,flush=True)
print(db.sql("select count(*),sum(is_jump::int),sum(paired),sum(inc::int) from 'slots/*.parquet'").fetchall())
