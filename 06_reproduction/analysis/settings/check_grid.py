"""Recompute a sample of the grid in SQL, independently of the C++ program, and compare. Fails if any sampled combination differs.

Usage: check_grid.py [every]   ("every" adds the markets without a verified settlement and checks the circular returns only)"""
import csv
import sys
import duckdb

SHIFTS = "(CASE s.width WHEN 5 THEN 16 WHEN 60 THEN 19 ELSE 17 END + {shift})/100.0"
LOAD = """CREATE TABLE s AS
WITH j AS (SELECT a.*, k.wallets, k.exact_return, k.circular_return AS within_return, k.market AS k_market FROM read_parquet({slots}, union_by_name=true) a POSITIONAL JOIN read_parquet({marks}) k)
SELECT market, width, t_close, price, pricing_rows AS trades, wallets, exact_return, within_return,
  lag(price) OVER w AS pre, lag(t_close) OVER w AS t_pre, k_market FROM j WINDOW w AS (PARTITION BY market ORDER BY t_close)"""
MARKETS = """CREATE TABLE m AS WITH x AS (SELECT a.market, a.outcome, a.trades, epoch(e.end_date) AS end_s,
    CASE WHEN duration=5 THEN 'five' WHEN duration=15 THEN 'fifteen' WHEN cat IN ('sports','esports') THEN 'sports' WHEN cat='crypto' THEN 'crypto' ELSE 'other' END AS type
  FROM 'in/activity.parquet' a LEFT JOIN 'in/ends_final.parquet' e USING (market) WHERE a.trades>0),
 g AS (SELECT *, CASE WHEN type IN ('five','fifteen') THEN 'short' ELSE type END AS category FROM x)
SELECT *, CASE WHEN trades<=quantile_disc(trades,1/3) OVER (PARTITION BY category) THEN 'low' WHEN trades<=quantile_disc(trades,2/3) OVER (PARTITION BY category) THEN 'mid' ELSE 'high' END AS activity FROM g"""
DATE = "CASE WHEN t_close<end_s THEN 'before' WHEN t_close=end_s THEN 'at' ELSE 'after' END"
FINE = f"CASE WHEN t_close>=end_s THEN {DATE} WHEN end_s-t_close<=3600 THEN 'hour' WHEN end_s-t_close<=86400 THEN 'day' WHEN end_s-t_close<=604800 THEN 'week' ELSE 'more' END"
MATCH = {"price": "0", "price+type": "type", "price+type+date": f"type||{DATE}", "price+type+date+activity": f"type||{DATE}||activity", "price+type+fine date": f"type||{FINE}"}
BRIER = """WITH a AS (SELECT s.*, m.*, abs(price-pre) AS size, {cut} AS cut, CASE WHEN price>pre THEN pre ELSE 1-pre END AS old_p,
    ((price>pre)=(outcome=1))::INT AS win, (price-outcome)^2-(pre-outcome)^2 AS change FROM s JOIN m USING (market) WHERE pre IS NOT NULL AND abs(price-pre)>1e-6 {empty}),
 b AS (SELECT market, size>=cut-1e-6 AS jump, win, change, floor(floor((old_p+1e-6)*20)/({bins}//5)) AS bin, {match} AS grp FROM a
    WHERE size>=cut-1e-6 OR (size>={smallest}/100.0-1e-6 AND old_p<=1-cut+1e-6)),
 c AS (SELECT *, {weight} AS w FROM b),
 d AS (SELECT grp, bin, sum(w) FILTER (jump) jw, sum(w*win) FILTER (jump) jv, sum(w*change) FILTER (jump) jc, sum(w) FILTER (NOT jump) nw, sum(w*win) FILTER (NOT jump) nv,
    sum(w*change) FILTER (NOT jump) nc, count(*) FILTER (jump) j FROM c GROUP BY 1,2)
SELECT sum(j), 100*sum(jv)/sum(jw), 100*sum(jw*nv/nw)/sum(jw), sum(jc)/sum(jw), sum(jw*nc/nw)/sum(jw) FROM d WHERE jw>0 AND nw>0"""
FIVE = "CASE WHEN {v}<={a} THEN 0 WHEN {v}<5 THEN 1 WHEN {v}<13 THEN 2 WHEN {v}<50 THEN 3 ELSE 4 END"
BUSY = {"trades, 5 groups": FIVE.format(v="trades", a=1), "wallets, 5 groups": FIVE.format(v="wallets", a=2),
        "trades, exact to 49": "CASE WHEN trades<50 THEN trades WHEN trades<100 THEN 50 WHEN trades<200 THEN 100 WHEN trades<500 THEN 200 ELSE 500 END"}
DAY = "make_timestamp((t_close-width)*1000000)"
PERIOD = {"any time": "0", "same week": f"epoch(date_trunc('week', {DAY}))", "same day": f"epoch(date_trunc('day', {DAY}))"}
CIRCULAR = """WITH a AS (SELECT market, abs(price-pre)>={cut}-1e-6 AS jump, {flag}::INT AS hit, {busy} AS busy, {period} AS period FROM s
    WHERE pre IS NOT NULL AND {flag} IS NOT NULL {control}),
 g AS (SELECT market, count(*) FILTER (jump) j, sum(hit) FILTER (jump) jh, count(*) FILTER (NOT jump) n, sum(hit) FILTER (NOT jump) nh FROM a GROUP BY market, busy, period),
 k AS (SELECT market, sum(j) j, sum(jh) jh, sum(j*nh/n) c FROM g WHERE j>0 AND n>0 GROUP BY 1)
SELECT sum(j), {means} FROM k"""
EVERY = sys.argv[1:] == ["every"]
FOLDER = "every_market/results" if EVERY else "results"
BRIER_SAMPLE = [] if EVERY else [(0, 0, "kept", 10, "price+type+date", "move"), (-5, 10, "kept", 5, "price+type+fine date", "move"), (10, 2, "left out", 20, "price", "market"),
                (3, 5, "left out", 10, "price+type+date+activity", "market"), (-3, 1, "kept", 20, "price+type", "market")]
CIRCULAR_SAMPLE = [(0, "trades, 5 groups", "within 1%", "any time", "all non-jump slots", "jump"), (-5, "trades, exact to 49", "exact", "same day", "price changed", "market"),
                   (10, "wallets, 5 groups", "within 1%", "same week", "all non-jump slots", "market"), (3, "trades, exact to 49", "within 1%", "same week", "price changed", "jump")]


def rows(name, keys):
    return {tuple(list(r.values())[:keys]): r for r in csv.DictReader(open(f"{FOLDER}/{name}.csv")) if r["category"] == "All"}


def agree(label, found, expected):
    worst = max(abs(float(a) - float(b)) for a, b in zip(found, expected))
    print("sql agrees" if worst < 1e-7 else "DIFFERENT", label, [round(float(v), 4) for v in found], "largest difference %.1e" % worst, flush=True)
    return worst < 1e-7


def check_brier(db, grid, choice):
    shift, smallest, empty, bins, match, weight = choice
    sql = BRIER.format(cut=SHIFTS.format(shift=shift), smallest=smallest, bins=bins, match=MATCH[match], empty="AND t_close-t_pre=width" if empty == "left out" else "",
                       weight="1.0" if weight == "move" else "1.0/count(*) OVER (PARTITION BY market, jump)")
    r = grid[tuple(map(str, choice))]
    return agree(choice, db.execute(sql).fetchone(), [r[k] for k in ("jumps", "jump_improved_pct", "non_jump_improved_pct", "jump_brier_change", "non_jump_brier_change")])


def check_circular(db, grid, choice):
    shift, busy, closure, period, control, weight = choice
    means = "100*sum(jh)/sum(j), 100*sum(c)/sum(j)" if weight == "jump" else "100*avg(jh/j), 100*avg(c/j)"
    sql = CIRCULAR.format(cut=SHIFTS.format(shift=shift), flag="exact_return" if closure == "exact" else "within_return", busy=BUSY[busy], period=PERIOD[period], means=means,
                          control=f"AND abs(price-pre)>1e-6" if control == "price changed" else "")
    r = grid[tuple(map(str, choice))]
    return agree(choice, db.execute(sql).fetchone(), [r[k] for k in ("jumps", "jump_pct", "non_jump_pct")])


if __name__ == "__main__":
    db = duckdb.connect(":memory:", config={"threads": 4, "memory_limit": "8GB", "temp_directory": "tmp"})
    name = lambda folder: [f"in/{folder}/part_{n:03}.parquet" for n in range(512)]
    added = lambda folder: [f"in/{folder}/part_000.parquet"] if EVERY else []
    db.execute(LOAD.format(slots=name("slots") + added("added_slots"), marks=name("marks_parts") + added("added_marks")))
    assert db.execute("SELECT count(*), count_if(market<>k_market OR k_market IS NULL) FROM s").fetchone() == (81004868 if EVERY else 76013229, 0)
    db.execute(MARKETS)
    brier, circular = {} if EVERY else rows("brier_grid", 6), rows("circular_grid", 6)
    passed = [check_brier(db, brier, c) for c in BRIER_SAMPLE] + [check_circular(db, circular, c) for c in CIRCULAR_SAMPLE]
    assert all(passed)
    print("all sampled combinations agree")
