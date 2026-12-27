import numpy as np
from pathlib import Path
import pyarrow.parquet as pq
import duckdb
scratch=Path.home()/'AppData/Local/Temp/poly_restoration'
db=duckdb.connect(config={'threads':3,'memory_limit':'3GB','temp_directory':str(scratch/'pack')})
def write_batches(batches,cols,types,path):
    with open(path,'wb') as out:
        for batch in batches:
            vals=[(batch.column(name).fill_null(False) if name=="comp" else batch.column(name)).to_numpy(zero_copy_only=False) for name in cols.split()]
            np.rec.fromarrays(vals,formats=types).tofile(out)
def stream(sql):
    return db.execute(sql).to_arrow_reader(250000)
def pack_frame():
    sql="""SELECT s.market,t_close,coalesce(t_pre,0) prior_end, s.width,
    CASE f.category WHEN '5/15-min crypto' THEN 1 WHEN 'Crypto (excl. 5/15 min)' THEN 2 WHEN 'Sports & esports' THEN 3 ELSE 4 END cat,
    is_jump::int jump,paired,price,coalesce(pre_price,-1) pre,usd
    FROM 'slots/*.parquet' s JOIN '../../../circular/report_in/frame_meta.parquet' f USING(market)
    WHERE t_close>=1791158401 OR market IN (SELECT DISTINCT m FROM 'members.parquet') ORDER BY s.market,t_close"""
    write_batches(stream(sql),'market t_close prior_end width cat jump paired price pre usd','i4,i4,i4,i4,i4,i4,i4,f8,f8,f8',scratch/'frame.bin')
def pack_events():
    names='m bl li ts sl a b h k q p usd buy yes_token comp circ exact_flag'
    batches=pq.ParquetFile('roi.parquet').iter_batches(250000,columns=names.split())
    write_batches(batches,names,'i4,i4,i4,i4,i4,u8,u8,u8,u8,i8,f8,f8,u1,u1,u1,u1,u1',scratch/'fills.bin')
def pack_extra():
    sql="""SELECT block_number,log_index, unnest([CASE WHEN outside_all THEN 1 ELSE 0 END,CASE WHEN outside_exact THEN 2 ELSE 0 END]) AS r FROM '../timing/time_*.parquet' WHERE block_number>=94968833"""
    write_batches(stream(sql),'block_number log_index r','i4,i4,i4',scratch/'extra.bin')
if __name__=='__main__':
    import sys
    for cmd in sys.argv[1:]:
        globals()['pack_'+cmd]()
        print(cmd,'done',flush=True)

