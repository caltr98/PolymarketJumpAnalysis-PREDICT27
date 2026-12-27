"""Check the scan against the published figures, then compare the three entry choices on the same jumps."""
import duckdb

from extract import JUMPS, ROOT

ENTRIES = f"""CREATE TABLE entries AS SELECT j.jump_id, j.market, j.category, j.width, j.t_close-j.t_pre=j.width AS adjacent,
    e.start-j.t_close AS wait, e.rank, e.ts, e.price, e.ts-j.t_close AS seconds, 100*(j.payout-e.price) AS gain
  FROM read_csv('{ROOT}/out/entries.csv', header=false, columns={{'key':'BIGINT','start':'BIGINT','rank':'INT','ts':'BIGINT',
    'block':'BIGINT','log':'BIGINT','row_id':'BIGINT','price':'DOUBLE'}}) e
  JOIN (SELECT *, unnest([0,60,3600,86400]) AS w FROM jumps) j ON e.key=j.key AND e.start=j.t_close+j.w"""
# Panel A of Table 3: payout minus the average price paid over all purchases in the slot, in cents per share.
SLOT_GAINS = f"""CREATE TABLE slot_gains AS SELECT s.jump_id, j.market, j.category, j.t_close-j.t_pre=j.width AS adjacent, s.slot,
    100*(j.payout-s.cash/s.shares) AS gain FROM '{ROOT}/out/slot_sums.parquet' s JOIN jumps j USING (jump_id) WHERE s.shares>0"""

GATE_ENTRIES = f"""SELECT p.wait_seconds, count(*) AS published, count(e.jump_id) AS found,
    count_if(e.ts=p.buy_ts AND e.price=p.buy_price) AS identical FROM '{ROOT}/inputs/november_matched_entries.parquet' p
  JOIN jumps j USING (market, t_close) LEFT JOIN entries e ON e.jump_id=j.jump_id AND e.wait=p.wait_seconds AND e.rank=1
  GROUP BY 1 ORDER BY 1"""
GATE_MEANS = "SELECT wait, count(*), avg(gain) FROM entries WHERE adjacent AND rank=1 GROUP BY 1 ORDER BY 1"
GATE_PANEL_A = "SELECT adjacent, count(*), avg(gain) FROM slot_gains WHERE slot=0 GROUP BY 1 ORDER BY 1 DESC"

# One row per jump and entry moment. A jump is in a "same jumps" set only if every moment of that option exists.
OPTIONS = """CREATE TABLE options AS
  SELECT '1 next slot' AS option, slot AS moment, jump_id, market, category, adjacent, gain, NULL::BIGINT AS seconds, 2 AS moments FROM slot_gains
  UNION ALL SELECT '2 next purchases', rank, jump_id, market, category, adjacent, gain, seconds, 3 FROM entries WHERE wait=0
  UNION ALL SELECT '3 fixed times', wait, jump_id, market, category, adjacent, gain, seconds, 4 FROM entries WHERE rank=1"""
SAME = """CREATE TABLE same AS SELECT *, gain-first_value(gain) OVER w AS change FROM options
  WINDOW w AS (PARTITION BY option, jump_id ORDER BY moment) QUALIFY count(*) OVER (PARTITION BY option, jump_id)=moments"""

# 95% interval with jumps grouped by market: sqrt(G/(G-1) * sum (S_m - n_m * mean)^2) / N, times 1.95996.
def interval(table, value, groups):
    return f"""WITH m AS (SELECT {groups}, market, count(*) n, sum({value}) s FROM {table} GROUP BY ALL),
      t AS (SELECT *, sum(s) OVER g/sum(n) OVER g AS mean FROM m WINDOW g AS (PARTITION BY {groups}))
      SELECT {groups}, sum(n)::BIGINT AS jumps, count(*) AS markets, any_value(mean) AS mean,
        1.95996*sqrt(count(*)/(count(*)-1)*sum((s-n*mean)^2))/sum(n) AS half_width
      FROM t GROUP BY {groups} ORDER BY ALL"""

WAITS = """SELECT option, moment, median(seconds), quantile_cont(seconds,0.9), max(seconds) FROM same WHERE adjacent AND option<>'1 next slot'
  GROUP BY 1,2 ORDER BY 1,2"""
REPEATS = """SELECT a.wait, b.wait, count(*), avg((a.ts=b.ts AND a.price=b.price)::INT) FROM entries a JOIN entries b USING (jump_id)
  WHERE a.adjacent AND a.rank=1 AND b.rank=1 AND (a.wait,b.wait) IN ((0,60),(60,3600),(3600,86400)) GROUP BY 1,2 ORDER BY 1"""
MIX = """SELECT category, count(*) AS jumps, count_if(jump_id IN (SELECT jump_id FROM same WHERE option='1 next slot')) AS next_slot,
    count_if(jump_id IN (SELECT jump_id FROM same WHERE option='2 next purchases')) AS purchases,
    count_if(jump_id IN (SELECT jump_id FROM same WHERE option='3 fixed times')) AS fixed_times,
    count_if(jump_id IN (SELECT jump_id FROM entries WHERE wait=0)) AS any_later_purchase
  FROM jumps WHERE t_close-t_pre=width GROUP BY ROLLUP (category) ORDER BY 1"""

def show(db, title, query):
    print("\n" + title)
    for row in db.execute(query).fetchall():
        print(row)

def save(db, name, query):
    db.execute(f"COPY ({query}) TO '{ROOT}/out/{name}.csv' (HEADER)")
    show(db, name, f"FROM '{ROOT}/out/{name}.csv'")

def build(db):
    for query in (JUMPS, ENTRIES, SLOT_GAINS):
        db.execute(query)

def check(db):
    show(db, "published entries: wait, published, found, identical time and price", GATE_ENTRIES)
    show(db, "entry means, adjacent: wait, jumps, cents", GATE_MEANS)
    show(db, "Panel A: adjacent, jumps, cents", GATE_PANEL_A)

# The agreed stop: nothing is compared unless the published counts and means come back exactly.
def stop_on_mismatch(db):
    entries = [(n, round(mean, 5)) for wait, n, mean in db.execute(GATE_MEANS).fetchall() if wait]
    panel_a = [(n, round(mean, 2)) for _, n, mean in db.execute(GATE_PANEL_A).fetchall()]
    assert entries == [(558357, -0.34481), (184738, -0.90785), (55853, -0.83393)], entries
    assert panel_a == [(721296, 5.42), (158408, -4.82)], panel_a

def compare(db):
    db.execute(OPTIONS)
    db.execute(SAME)
    save(db, "own_jumps", interval("options", "gain", "adjacent, option, moment"))
    save(db, "same_jumps", interval("same", "gain", "adjacent, option, moment"))
    save(db, "same_jumps_change", interval("same", "change", "adjacent, option, moment"))

def describe(db):
    save(db, "category_mix", MIX)
    show(db, "seconds after the close, same jumps: median, p90, max", WAITS)
    show(db, "share of entries that repeat the previous fixed time", REPEATS)

if __name__ == "__main__":
    db = duckdb.connect(config={"threads": 4, "memory_limit": "7GB", "temp_directory": f"{ROOT}/tmp"})
    build(db)
    check(db)
    stop_on_mismatch(db)
    compare(db)
    describe(db)
