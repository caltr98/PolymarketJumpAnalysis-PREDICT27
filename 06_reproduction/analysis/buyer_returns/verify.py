"""Second, independent look at the parts the published figures cannot check, plus the next-slot result by category."""
import duckdb

from compare import ENTRIES, OPTIONS, SAME, SLOT_GAINS, interval, save, show
from extract import JUMPS, ROOT

# Rank the later purchases of every 500th jump directly in SQL and compare with the C++ output.
RANKS = f"""WITH picked AS (SELECT * FROM jumps WHERE jump_id%500=0),
  orders AS (SELECT j.jump_id, p.order_id, min((p.ts,p.block,p.log,p.row_id)) AS first, arg_min(p.price,(p.ts,p.block,p.log,p.row_id)) AS price
    FROM picked j JOIN '{ROOT}/out/purchases/*.parquet' p ON p.key=j.key AND p.ts>=j.t_close WHERE p.entry_ok GROUP BY 1,2),
  direct AS (SELECT jump_id, row_number() OVER (PARTITION BY jump_id ORDER BY first) AS rank, price FROM orders QUALIFY rank<=3),
  matcher AS (SELECT jump_id, rank, price FROM entries WHERE wait=0 AND jump_id%500=0)
  SELECT count(*) AS compared, count_if(d.price=m.price) AS identical FROM direct d FULL JOIN matcher m USING (jump_id, rank)"""
# When the next slot is itself a jump of the same token, its sums must equal that jump's own sums.
NEXT = f"""SELECT count(*) AS compared, count_if(b.cash IS NOT DISTINCT FROM s.cash AND b.shares IS NOT DISTINCT FROM s.shares) AS identical
  FROM jumps a JOIN jumps n ON n.key=a.key AND n.t_close=a.t_close+a.width
  LEFT JOIN (FROM '{ROOT}/out/slot_sums.parquet' WHERE slot=1) b ON b.jump_id=a.jump_id
  LEFT JOIN (FROM '{ROOT}/out/slot_sums.parquet' WHERE slot=0) s ON s.jump_id=n.jump_id"""
# Panel A again, now jump by jump against the sums behind the published table.
PANEL_A = f"""WITH old AS (SELECT jump_id, sum(cash_units) cash, sum(share_units) shares FROM (SELECT jump_id,cash_units,share_units FROM '{ROOT}/inputs/sums_archive.parquet'
    UNION ALL SELECT jump_id,cash_units,share_units FROM '{ROOT}/inputs/sums_extension.parquet') GROUP BY 1)
  SELECT count(*), count_if(o.cash=s.cash AND o.shares=s.shares) FROM old o FULL JOIN (FROM '{ROOT}/out/slot_sums.parquet' WHERE slot=0) s USING (jump_id)"""
RANGE = "SELECT option, min(gain), max(gain), count_if(gain IS NULL) FROM options GROUP BY 1 ORDER BY 1"
NEXT_SLOT = "(FROM same WHERE option='1 next slot' AND adjacent)"

if __name__ == "__main__":
    db = duckdb.connect(config={"threads": 4, "memory_limit": "7GB", "temp_directory": f"{ROOT}/tmp"})
    for query in (JUMPS, ENTRIES, SLOT_GAINS, OPTIONS, SAME):
        db.execute(query)
    show(db, "1st to 3rd purchase, every 500th jump: compared, identical", RANKS)
    show(db, "next slot against the following jump's own slot: compared, identical", NEXT)
    show(db, "Panel A jump by jump: compared, identical", PANEL_A)
    show(db, "gain range in cents, missing", RANGE)
    save(db, "next_slot_by_category", interval(NEXT_SLOT, "gain", "category, moment"))
    save(db, "next_slot_change_by_category", interval(NEXT_SLOT, "change", "category, moment"))
