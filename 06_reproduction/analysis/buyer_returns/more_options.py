"""Ten more ways to enter after a jump (options 4 to 13 in PARAMETERS.md). Adjacent-slot jumps only."""
import sys
import duckdb

from compare import interval, save, show
from extract import JUMPS, ROOT

# A few logs appear twice in the archive. Panel A counts them once, so the repeats are dropped here too.
REPEATS = f"""COPY (WITH p AS (SELECT key, block, log, row_id FROM '{ROOT}/out/purchases/*.parquet' WHERE panel_ok),
  twice AS (SELECT key, block, log, min(row_id) AS kept FROM p GROUP BY ALL HAVING count(*)>1)
  SELECT row_id FROM p JOIN twice USING (key, block, log) WHERE row_id>kept) TO '{ROOT}/out/repeats.parquet' (FORMAT PARQUET)"""
BUYS = f"(FROM '{ROOT}/out/purchases/*.parquet' ANTI JOIN '{ROOT}/out/repeats.parquet' USING (row_id))"
NEAR = f"(FROM '{ROOT}/out/near_wallets.parquet' ANTI JOIN '{ROOT}/out/repeats.parquet' USING (row_id))"
ADJACENT = """CREATE TABLE adj AS SELECT *, CASE WHEN p_close>y_pre THEN p_close ELSE 1-p_close END AS slot_price,
  row_number() OVER (PARTITION BY market ORDER BY t_close)=1 AS first_jump FROM jumps WHERE t_close-t_pre=width"""

# Step "wallets": who bought in the jump slot and in the next slot.
WALLETS = f"""COPY (
  WITH near AS (SELECT j.jump_id, slot, p.row_id, p.cash, p.shares FROM adj j CROSS JOIN (VALUES (0),(1)) s(slot)
    JOIN {BUYS} p ON p.key=j.key AND (p.ts//j.width+1)*j.width=j.t_close+slot*j.width WHERE p.panel_ok)
  SELECT n.*, hash(lower(t.taker)) AS wallet FROM near n JOIN (
    SELECT file_row_number AS row_id, taker FROM read_parquet('00_november/trades_final.parquet', file_row_number=true)
    WHERE maker_direction='SELL' AND archive_source<>'recovered') t USING (row_id)
) TO '{ROOT}/out/near_wallets.parquet' (FORMAT PARQUET)"""

# Step "slots": all purchases of a token summed per slot, with running totals before and through the slot.
SLOTS = f"""COPY (
  WITH sums AS (SELECT p.key, (p.ts//w.width+1)*w.width AS slot_close, sum(p.cash)::DOUBLE AS cash, sum(p.shares)::DOUBLE AS shares
    FROM {BUYS} p JOIN (SELECT DISTINCT key, width FROM adj) w USING (key) WHERE p.panel_ok GROUP BY 1,2)
  SELECT *, sum(cash) OVER o AS cash_so_far, sum(shares) OVER o AS shares_so_far, sum(shares) OVER o-shares AS shares_before
  FROM sums WINDOW o AS (PARTITION BY key ORDER BY slot_close)
) TO '{ROOT}/out/token_slots.parquet' (FORMAT PARQUET)"""

# Each query gives jump_id, the price paid and the seconds from the close to the start of the entry slot (or to the purchase).
def slot_after(steps, extra=""):
    return f"SELECT jump_id, s.cash/s.shares AS price, {steps-1}*width AS wait FROM adj j JOIN slots s ON s.key=j.key AND s.slot_close=j.t_close+{steps}*width {extra}"

SECOND_SLOT = slot_after(2)
NEXT_WITH_PURCHASE = "SELECT jump_id, s.cash/s.shares AS price, s.slot_close-width-t_close AS wait FROM adj j ASOF JOIN slots s ON s.key=j.key AND s.slot_close>j.t_close"
FIRST_IN_NEXT = f"""SELECT jump_id, e.price, e.ts-t_close AS wait FROM adj j JOIN read_csv('{ROOT}/out/entries.csv', header=false,
  names=['key','start','rank','ts','block','log','row_id','price']) e ON e.key=j.key AND e.start=j.t_close AND e.rank=1 WHERE e.ts<t_close+width"""
SLOT_PRICE = "SELECT jump_id, slot_price AS price, 0 AS wait FROM adj"
NEW_BUYERS = f"""SELECT n.jump_id, sum(n.cash)/sum(n.shares) AS price, 0 AS wait FROM {NEAR} n
  WHERE n.slot=1 AND NOT EXISTS (SELECT 1 FROM {NEAR} b WHERE b.slot=0 AND b.jump_id=n.jump_id AND b.wallet=n.wallet) GROUP BY 1"""
FIRST_JUMP = slot_after(1, "WHERE first_jump")
# Later purchases = everything bought until trading ends, less what was bought up to the close.
ALL_LATER = """SELECT jump_id, (t.cash-coalesce(s.cash_so_far,0))/(t.shares-coalesce(s.shares_so_far,0)) AS price, NULL AS wait
  FROM adj j JOIN (SELECT key, max(cash_so_far) AS cash, max(shares_so_far) AS shares FROM slots GROUP BY 1) t USING (key)
  ASOF LEFT JOIN slots s ON s.key=j.key AND s.slot_close<=j.t_close WHERE t.shares>coalesce(s.shares_so_far,0)"""
SAME_VOLUME = """WITH goal AS (SELECT j.*, s.shares_so_far+s.shares AS goal FROM adj j JOIN slots s ON s.key=j.key AND s.slot_close=j.t_close)
  SELECT jump_id, s.cash/s.shares AS price, s.slot_close-width-t_close AS wait FROM goal g ASOF JOIN slots s ON s.key=g.key AND s.shares_before>=g.goal"""
LIMIT = f"""SELECT jump_id, arg_min(p.price,(p.ts,p.block,p.log,p.row_id)) AS price, min(p.ts)-any_value(t_close) AS wait FROM adj j
  JOIN {BUYS} p ON p.key=j.key AND (p.ts//j.width+1)*j.width=j.t_close+j.width WHERE p.entry_ok AND p.price<=j.slot_price GROUP BY 1"""
OPTIONS = {4: SECOND_SLOT, 5: NEXT_WITH_PURCHASE, 6: FIRST_IN_NEXT, 7: SLOT_PRICE, 8: NEW_BUYERS, 10: FIRST_JUMP, 11: ALL_LATER,
           12: SAME_VOLUME, 13: LIMIT, 1: slot_after(1)}

GAINS = """CREATE TABLE gains AS SELECT e.option, j.jump_id, j.market, j.category, j.width, e.wait, 100*(j.payout-e.price) AS gain,
  100*(j.payout-s.cash/s.shares) AS jump_slot_gain FROM entered e JOIN adj j USING (jump_id) LEFT JOIN slots s ON s.key=j.key AND s.slot_close=j.t_close"""
PAIRED = "(FROM gains WHERE jump_slot_gain IS NOT NULL)"
MIX = """SELECT option, count(*) AS jumps, count(*)/1620685 AS coverage, median(wait) AS median_wait, quantile_cont(wait,0.9) AS p90_wait, max(wait) AS max_wait,
  avg((category='5/15-min crypto')::INT) AS short_crypto, avg((category='Crypto (excl. 5/15 min)')::INT) AS other_crypto,
  avg((category='Sports & esports')::INT) AS sports, avg((category='Non-sports, non-crypto')::INT) AS other FROM gains GROUP BY 1 ORDER BY 1"""
# Option 9: money of everyone who bought, in millions of dollars. Ratio of sums, with the same market clusters.
MONEY = """WITH m AS (SELECT slot, market, sum(s.cash)/1e12 AS cost, sum(s.shares*payout)/1e12 AS paid FROM adj j CROSS JOIN (VALUES (0),(1)) x(slot)
    JOIN slots s ON s.key=j.key AND s.slot_close=j.t_close+slot*width
    WHERE EXISTS (FROM slots a WHERE a.key=j.key AND a.slot_close=j.t_close) AND EXISTS (FROM slots b WHERE b.key=j.key AND b.slot_close=j.t_close+width) GROUP BY 1,2),
  t AS (SELECT *, sum(paid-cost) OVER g/sum(cost) OVER g AS r FROM m WINDOW g AS (PARTITION BY slot))
  SELECT slot, sum(cost) AS cost, sum(paid) AS payout, sum(paid-cost) AS gain, 100*any_value(r) AS gain_per_100_dollars,
    100*1.95996*sqrt(count(*)/(count(*)-1)*sum((paid-cost-r*cost)^2))/sum(cost) AS half_width FROM t GROUP BY 1 ORDER BY 1"""
CHECK_SLOTS = f"""SELECT count(*), count_if(o.cash=s.cash AND o.shares=s.shares) FROM (FROM '{ROOT}/out/slot_sums.parquet' SEMI JOIN adj USING (jump_id)) o
  JOIN adj j USING (jump_id) LEFT JOIN slots s ON s.key=j.key AND s.slot_close=j.t_close+o.slot*j.width"""

def enter(db):
    db.execute("CREATE TABLE entered(option INT, jump_id BIGINT, price DOUBLE, wait BIGINT)")
    for number, query in OPTIONS.items():
        db.execute(f"INSERT INTO entered SELECT {number}, jump_id, price, wait FROM ({query})")

def report(db):
    db.execute(f"CREATE VIEW slots AS FROM '{ROOT}/out/token_slots.parquet'")
    show(db, "slot totals against the first run: compared, identical", CHECK_SLOTS)
    enter(db)
    db.execute(GAINS)
    save(db, "more_options_own", interval("gains", "gain", "option"))
    save(db, "more_options_after", interval(PAIRED, "gain", "option"))
    save(db, "more_options_jump_slot", interval(PAIRED, "jump_slot_gain", "option"))
    save(db, "more_options_by_category", interval("gains", "gain", "option, category"))
    save(db, "more_options_mix", MIX)
    save(db, "more_options_money", MONEY)
    db.execute(f"COPY gains TO '{ROOT}/out/gains.parquet' (FORMAT PARQUET)")

if __name__ == "__main__":
    step, threads, memory = sys.argv[1:]
    db = duckdb.connect(config={"threads": int(threads), "memory_limit": memory, "temp_directory": f"{ROOT}/tmp/{step}", "preserve_insertion_order": False})
    db.execute(JUMPS)
    db.execute(ADJACENT)
    report(db) if step == "report" else db.execute({"repeats": REPEATS, "wallets": WALLETS, "slots": SLOTS}[step])
