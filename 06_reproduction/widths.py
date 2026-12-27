"""Reconstruct three sets of slots and score all changes above the lowest cutoff."""
import ctypes as ct
from pathlib import Path
import subprocess
import numpy as np
import pyarrow as pa
from prepare import connection

root = Path("02_processed_data")
slots = root / "width_slots"
jumps = Path("04_additional_analyses/width_sensitivity")
scratch = Path("work_widths")
for path in (slots,jumps,scratch):
    path.mkdir(exist_ok=True,parents=True)
lib = scratch / "slots.so"
subprocess.run(["g++","-O3","-std=c++17","-shared","-fPIC","06_reproduction/slots.cpp","-o",str(lib)],check=True)
cpp = ct.CDLL(str(lib.resolve()))
cpp.begin_file.argtypes = [ct.c_char_p]
cpp.add_batch.argtypes = [ct.c_int64]+[ct.c_void_p]*12
cpp.end_file.argtypes = []
for func in (cpp.begin_file,cpp.add_batch,cpp.end_file):
    func.restype = ct.c_bool
record = np.dtype([(name,"i8") for name in "market duration outcome width t_close trades wallets".split()] +
                  [(name,"f8") for name in "price buy1 buy2".split()])
db = connection()
db.execute("SET preserve_insertion_order=true")

def make_slots(bucket, target):
    raw = scratch / "slots.bin"
    source = root / "pricing_observations" / f"bucket={bucket}" / "*.parquet"
    # All rows in the archived projection must have a known taker. Do not lose
    # a purchase from the entry panel by imposing a new taker restriction.
    if db.sql(f"SELECT count(*) FROM '{source}' WHERE NOT pricing").fetchone()[0]:
        raise ValueError("Non-pricing rows require separate buyer matching")
    reader = db.execute(f"""SELECT market, duration::BIGINT, outcome::BIGINT, ts,
        block::BIGINT,log::BIGINT,row_id,wallet,first_token::BIGINT,entry_ok::BIGINT,
        price::DOUBLE,usd::DOUBLE FROM '{source}' ORDER BY market, ts, row_id""").to_arrow_reader(131072)
    if not cpp.begin_file(bytes(raw)):
        raise OSError("Cannot start slot file")
    for batch in reader:
        if any(c.null_count or c.type.bit_width!=64 for c in batch.columns):
            raise ValueError("Unexpected projection schema")
        if not cpp.add_batch(len(batch),*[c.buffers()[1].address+8*c.offset for c in batch.columns]):
            raise OSError("Cannot write slots")
    if not cpp.end_file():
        raise OSError("Cannot close slots")
    values = np.memmap(raw,mode="r",dtype=record)
    frame = pa.table({k:values[k] for k in record.names})
    db.register("slot_data",frame)
    db.execute(f"""COPY (SELECT market,duration::TINYINT AS duration,outcome::TINYINT AS outcome,
        width::INTEGER AS width,t_close,trades,wallets,price,
        CASE WHEN isfinite(buy1) THEN buy1 END AS buy1,CASE WHEN isfinite(buy2) THEN buy2 END AS buy2
        FROM slot_data) TO '{target}.tmp' (FORMAT PARQUET,COMPRESSION ZSTD)""")
    db.unregister("slot_data")
    Path(str(target)+".tmp").replace(target)
    raw.unlink()

def score(source,target):
    db.execute(f"""COPY (
      WITH series AS (
        SELECT *, lag(t_close) OVER s AS t_pre, lag(price) OVER s AS y_pre,
            first_value(buy1 IGNORE NULLS) OVER future AS entry1,
            first_value(buy2 IGNORE NULLS) OVER future AS entry2,
            lead(buy1) OVER s AS next1, lead(buy2) OVER s AS next2,
            lead(t_close) OVER s AS next_close
        FROM '{source}'
        WINDOW s AS (PARTITION BY market,width ORDER BY t_close),
            future AS (PARTITION BY market,width ORDER BY t_close ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING)
      ), moves AS (
        SELECT market,duration,outcome,width,t_close,t_pre,trades,wallets,y_pre,price AS p_close,
            abs(price-y_pre) AS magnitude, t_close-t_pre=width AS adjacent,
            (price-outcome)^2-(y_pre-outcome)^2 AS delta,
            IF(price>y_pre,outcome,1-outcome) AS payout,
            IF(price>y_pre,entry1,entry2) AS first_price,
            IF(next_close=t_close+width,IF(price>y_pre,next1,next2),NULL) AS next_price
        FROM series WHERE abs(price-y_pre)>=CASE duration WHEN 0 THEN 0.12 WHEN 5 THEN 0.11 ELSE 0.14 END-1e-6
      )
      SELECT *,100*(payout-first_price) AS gain,100*(payout-next_price) AS next_gain FROM moves
    ) TO '{target}.tmp' (FORMAT PARQUET,COMPRESSION ZSTD)""")
    Path(str(target)+".tmp").replace(target)

for i in range(64):
    part = f"part_{i:02}.parquet"
    if not (slots/part).exists():
        make_slots(i,slots/part)
    if not (jumps/part).exists():
        score(slots/part,jumps/part)
    print("Completed",part,flush=True)
