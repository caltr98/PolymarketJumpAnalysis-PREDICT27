"""Recompute the main results in SQL, with none of the C++ code, and compare them with its CSV files.

Usage: check.py brier|circular (run from the task folder)"""
import sys
import duckdb

SLOTS = """CREATE TEMP TABLE moves AS
WITH s AS (SELECT *, lag(price) OVER (PARTITION BY market ORDER BY t_close) AS previous
                  FROM read_parquet('in/slots/part_*{digit}.parquet'))
SELECT s.market, s.category, s.width, is_jump, price > previous AS rose, previous, price, outcome,
       sign(t_close - epoch(end_date)) AS stage, CASE width WHEN 5 THEN 0.16 WHEN 60 THEN 0.19 ELSE 0.17 END AS threshold,
       CASE WHEN price > previous THEN previous ELSE 1 - previous END AS old_price
FROM s JOIN 'in/activity.parquet' USING (market) JOIN 'in/ends_final.parquet' USING (market)
WHERE previous IS NOT NULL AND abs(price - previous) > 1e-6"""

# Sums per market and stratum are enough for both the means and the clustered errors.
PARTS = """INSERT INTO parts SELECT market, category, width, stage,
       CASE WHEN old_price > 1 - threshold + 1e-6 THEN 10 ELSE floor(10 * (old_price + 1e-6)) END::INTEGER AS bin, is_jump,
       count(*) AS n, count_if((price - outcome) ^ 2 < (previous - outcome) ^ 2) AS improved,
       sum((price - outcome) ^ 2 - (previous - outcome) ^ 2) AS change,
       sum((rose = (outcome = 1))::INTEGER - CASE WHEN rose THEN price ELSE 1 - price END) AS price_gap
FROM moves GROUP BY ALL"""

MATCHED = """WITH chosen AS (SELECT *, {metric}::DOUBLE AS y FROM parts WHERE {where} AND bin < 10),
strata AS (SELECT category, width, stage, bin, sum(n) FILTER (is_jump) AS nj, sum(n) FILTER (NOT is_jump) AS no,
                  sum(y) FILTER (is_jump) AS yj, sum(y) FILTER (NOT is_jump) / no AS mean_other
           FROM chosen GROUP BY ALL HAVING nj > 0 AND no > 0),
means AS (SELECT sum(nj) AS jumps, sum(yj) / jumps AS mj, sum(nj * mean_other) / jumps AS mo FROM strata),
effects AS (SELECT market, sum(CASE WHEN is_jump THEN (y - n * mean_other - n * (mj - mo)) / jumps
                                    ELSE -nj / jumps * (y - n * mean_other) / no END) AS u
            FROM chosen JOIN strata USING (category, width, stage, bin), means GROUP BY market)
SELECT any_value(mj), any_value(mo), any_value(mj - mo), sqrt(count(*) / (count(*) - 1) * sum(u * u)) FROM effects, means"""

CIRCULAR = """CREATE TEMP TABLE slots AS
WITH s AS (SELECT *, lag(price) OVER (PARTITION BY market ORDER BY t_close) AS previous FROM read_parquet('in/slots/part_*.parquet'))
SELECT market, category, is_jump, circular_return::INTEGER AS flag,
       CASE WHEN pricing_rows = 1 THEN '1' WHEN pricing_rows <= 4 THEN '2-4' WHEN pricing_rows <= 12 THEN '5-12'
            WHEN pricing_rows <= 49 THEN '13-49' ELSE '50+' END AS trades
FROM s WHERE previous IS NOT NULL AND circular_return IS NOT NULL"""

SAME_TRADES = """WITH g AS (SELECT market, trades, count_if(is_jump) AS j, count_if(NOT is_jump) AS c,
        sum(flag) FILTER (is_jump) AS jf, avg(flag) FILTER (NOT is_jump) AS rate FROM slots GROUP BY ALL HAVING j > 0 AND c > 0),
m AS (SELECT market, sum(j) AS n, sum(jf) AS a, sum(j * rate) AS b FROM g WHERE {where} GROUP BY market),
t AS (SELECT sum(n) AS jumps, sum(a) / jumps AS mj, sum(b) / jumps AS mo FROM m)
SELECT 100 * any_value(mj), 100 * any_value(mo), 100 * any_value(mj - mo),
       100 * sqrt(count(*) / (count(*) - 1) * sum((a - b - n * (mj - mo)) ^ 2)) / any_value(jumps) FROM m, t"""


def compare(label, sql_row, csv_row):
    difference = max(abs(a - b) for a, b in zip(sql_row, csv_row))
    print(label, [round(v, 6) for v in sql_row], "largest difference %.1e" % difference, flush=True)
    assert difference < 1e-7, label


def check_brier(db):
    db.execute("CREATE TABLE parts (market BIGINT, category VARCHAR, width INTEGER, stage DOUBLE, bin INTEGER, is_jump BOOLEAN, n BIGINT, improved DOUBLE, change DOUBLE, price_gap DOUBLE)")
    for digit in range(10):
        db.execute(SLOTS.format(digit=digit).replace("TEMP TABLE", "OR REPLACE TEMP TABLE"))
        db.execute(PARTS)
    names = {"improved": "improved_share", "change": "brier_change", "price_gap": "win_share_minus_new_price"}
    for category in ["All"] + [r[0] for r in db.sql("SELECT DISTINCT category FROM parts ORDER BY 1").fetchall()]:
        for metric, name in names.items():
            compare_brier(db, category, metric, name)


def compare_brier(db, category, metric, name):
    where = "true" if category == "All" else "category = '%s'" % category
    found = db.execute(MATCHED.format(metric=metric, where=where)).fetchone()
    written = db.execute("""SELECT jump, non_jump, difference, (difference_high95 - difference) / 1.959963984540054
        FROM 'results/brier_comparison.csv' WHERE category = ? AND comparison = 'matched' AND metric = ?""", [category, name]).fetchone()
    compare(category + " " + name, found, written)


def check_circular(db):
    db.execute(CIRCULAR)
    for trades in ("1", "2-4", "5-12", "13-49", "50+", "all"):
        where = "true" if trades == "all" else "trades = '%s'" % trades
        written = db.execute("""SELECT jump_pct, non_jump_pct, gap_points, (gap_high95 - gap_points) / 1.959963984540054
            FROM read_csv('results/circular_by_trades.csv', types={'trades_in_slot': 'VARCHAR'})
            WHERE category = 'All' AND comparison = 'same_market_same_trades' AND trades_in_slot = ?""", [trades]).fetchone()
        compare("trades " + trades, db.execute(SAME_TRADES.format(where=where)).fetchone(), written)


if __name__ == "__main__":
    connection = duckdb.connect(config={"threads": 2, "memory_limit": "4GB"})
    {"brier": check_brier, "circular": check_circular}[sys.argv[1]](connection)
