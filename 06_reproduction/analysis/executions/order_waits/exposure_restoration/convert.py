import numpy as np
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq
scratch=Path.home()/'AppData/Local/Temp/poly_restoration'
fields='market opening closing elapsed flags category pattern changes shares individual residual orderq external middle independent volume midusd outsideusd priorusd laterusd extprior extlater dp dlast distance gap o1 o2 o3 o4 o5 o6'.split()
dtype=np.dtype(list(zip(fields,['i4']*8+['i8']*7+['f8']*7+['i4']*10)))
def convert(f):
    out=pq.ParquetWriter(scratch/'returns.parquet',pa.Table.from_pydict({k:np.array([],dtype=t[0]) for k,t in dtype.fields.items()}).schema,compression="zstd")
    while (batch:=np.fromfile(f,dtype=dtype,count=500000)).size:
        out.write_table(pa.Table.from_pydict({k:batch[k] for k in fields}))
    out.close()

if __name__=='__main__':
    source=scratch/'cycles.bin'
    assert source.stat().st_size%dtype.itemsize==0
    with open(source,'rb') as f: convert(f)
    print(pq.ParquetFile(scratch/'returns.parquet').metadata.num_rows)
