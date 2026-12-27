import duckdb
from pathlib import Path
scratch=Path.home()/'AppData/Local/Temp/poly_restoration'
scratch.mkdir(exist_ok=True)
db=duckdb.connect(config={'threads':4,'memory_limit':'5GB','temp_directory':str(scratch),'preserve_insertion_order':False})
def build(name,sql):
    if Path(name+'.parquet').exists():return
    print(name,db.execute(f"COPY ({sql}) TO '{name}.parquet' (FORMAT PARQUET,COMPRESSION ZSTD)").fetchall(),flush=True)

build('events',"""SELECT block_number::UINTEGER bl,log_index::UINTEGER li,market::INTEGER m,ts::BIGINT ts,
hash(lower(maker)) a,hash(lower(taker)) b,hash(lower(order_hash)) h,token_native::BIGINT q,usdc_native::BIGINT dollar,
price p,usd_amount usd,nonusdc_side='token1' yes_token,maker_direction='BUY' buy
FROM '../../../extension/fills_extension.parquet' WHERE block_number>=94968833""")
build('summaries',"""SELECT r.block_number bl, r.summary_log sl,hash(lower(taker_hash)) k
FROM '../match_raw.parquet' r""")
build('sides',"""SELECT block_number::UINTEGER bl,log_index::UINTEGER li,summary_log::UINTEGER sl,complement comp FROM '../../../extension/sides.parquet' WHERE NOT is_summary AND block_number>=94968833""")
build('signed',"""SELECT * FROM 'events.parquet' JOIN 'sides.parquet' USING(bl,li) JOIN 'summaries.parquet' USING(bl,sl)""")
build('members',"""SELECT market::INTEGER m,block_number::UINTEGER bl,log_index::UINTEGER li,unrestricted_exact_flag ex,width FROM '../../../circular/report_in/gpu/all_members/*.parquet' WHERE unrestricted_inclusive_flag AND block_number>=94968833""")
build('roi',"""SELECT s.*,ex IS NOT NULL AS circ,coalesce(ex,false) AS exact_flag FROM 'signed.parquet' s LEFT JOIN 'members.parquet' USING(m,bl,li)
SEMI JOIN (SELECT DISTINCT m FROM 'members.parquet') USING(m) ORDER BY m,bl,li""")
