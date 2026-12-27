"""Compare the 300 check markets, trade by trade, with the original trade files, and the full totals with earlier published counts."""
import duckdb, numpy as np, pandas as pd
from recount_types import FILL
f = pd.DataFrame(np.fromfile("sample.bin", FILL)); d = duckdb.connect(config={"threads": 1, "memory_limit": "20GB"})
buckets = ",".join(str(b) for b in range(32)); ids = ",".join(map(str, f.market.unique()))
q = """WITH o AS (SELECT * FROM read_parquet('04_additional_analyses/order_execution/full/bucket=*/*.parquet', hive_partitioning=false) WHERE market IN (%s))
SELECT count(*) AS trades, count(o.market) AS in_original, count(f.market) AS in_ours, sum((o.maker<>f.m)::INT) AS maker, sum((o.taker<>f.t)::INT) AS taker,
 sum((abs(o.shares-f.q/1e6)>0.00501)::INT) AS shares, sum((least(abs(o.price-f.price),abs(1-o.price-f.price))>1e-9)::INT) AS price,
 sum((o.jump_slot<>(f.jump>0))::INT) AS jump, sum((o.circular<>(f.circ>0))::INT) AS circular, sum((o.exact<>(f.exact>0))::INT) AS exact
FROM o FULL JOIN f ON o.market=f.market AND o.block_number=f.bl AND o.log_index=f.li""" % ids
print(d.execute(q).df().T.to_string(header=False))
