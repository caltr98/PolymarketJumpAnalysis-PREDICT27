"""Check the results on the real slots in SQL, from single moves and with none of the code in reversal.py.

Usage: check.py SLOTS_FOLDER ACTIVITY_FILE MARKETS_FILE RESULTS_FOLDER THREADS
The folder published/ beside RESULTS_FOLDER holds the earlier tables that the new ones must reproduce."""
import csv
import sys

import duckdb

Z95 = 1.959963984540054
TIMING = (1877142, 121621, 721289)  # Jumps before, at and after the scheduled date in the paper.
SPLITS = {"all": "'all'", "previous_slot": "CASE WHEN after_gap THEN 'empty' ELSE 'had trades' END", "trades_in_slot": "trades",
          "starting_price": "CASE start_bin WHEN 8 THEN '80 and above' ELSE start_bin * 10 || '-' || (start_bin + 1) * 10 END"}

# Number of band edges below the price. The edges are the doubles of the paper's November version.
BAND = " + ".join("(price > %s)::INTEGER" % edge for edge in (0.1, 0.2, 0.30000000000000004, 0.4, 0.5, 0.6000000000000001, 0.7000000000000001, 0.8, 0.9))

SLOTS = f"""INSERT INTO slots SELECT s.market, category, width, t_close, is_jump, price, pricing_rows, outcome, end_date,
       {BAND} AS band,
       lag(price) OVER w AS old, lag(t_close) OVER w AS old_close
FROM read_parquet('{{slots}}/part_*{{digit}}.parquet') s JOIN '{{activity}}' USING (market)
JOIN (SELECT try_cast(id AS BIGINT) AS market, end_date FROM '{{markets}}') USING (market)
WINDOW w AS (PARTITION BY s.market ORDER BY t_close)"""

MOVES = """CREATE TABLE moves AS SELECT * EXCLUDE (threshold), floor(10 * (start + 1e-6))::INTEGER AS start_bin
FROM (SELECT market, category, width, is_jump, sign(t_close - epoch(end_date)) AS stage, t_close - width > old_close AS after_gap,
             price - old AS x, outcome - price AS z, outcome - price - usual AS z_net, if(price > old, old, 1 - old) AS start,
             CASE WHEN pricing_rows = 1 THEN '1' WHEN pricing_rows < 5 THEN '2-4' WHEN pricing_rows < 13 THEN '5-12' WHEN pricing_rows < 50 THEN '13-49' ELSE '50+' END AS trades,
             CASE width WHEN 5 THEN 0.16 WHEN 60 THEN 0.19 ELSE 0.17 END AS threshold
      FROM slots JOIN (SELECT category, band, avg(outcome - price) AS usual FROM slots GROUP BY ALL) USING (category, band)
      WHERE old IS NOT NULL AND abs(price - old) > 1e-6)
WHERE start <= 1 - threshold + 1e-6"""

# A smaller move weighs as many jumps as its stratum holds per smaller move.
WEIGHTED = """WITH split AS (SELECT *, {split} AS part FROM moves),
strata AS (SELECT category, width, stage, start_bin, part, count(*) FILTER (is_jump) / count(*) FILTER (NOT is_jump) AS ratio
           FROM split GROUP BY ALL HAVING count(*) FILTER (NOT is_jump) > 0),
weighted AS (SELECT split.*, if(is_jump, 1, ratio) AS w FROM split LEFT JOIN strata USING (category, width, stage, start_bin, part))
SELECT coalesce(category, 'All'), part, is_jump,
       (sum(w) * sum(w * x * z) - sum(w * x) * sum(w * z)) / (sum(w) * sum(w * x * x) - sum(w * x) ^ 2),
       (sum(w) * sum(w * x * z_net) - sum(w * x) * sum(w * z_net)) / (sum(w) * sum(w * x * x) - sum(w * x) ^ 2),
       1 + sum(w * sign(x) * z) / sum(w * abs(x)), 1 + sum(w * sign(x) * z_net) / sum(w * abs(x))
FROM weighted GROUP BY GROUPING SETS ((part, is_jump), (category, part, is_jump))"""

# Clustered error of the jumps' slope, from the residuals of a plain regression.
ERRORS = """WITH line AS (SELECT {category} AS c, {split} AS part, count(*) AS n, avg(x) AS mx, var_pop(x) AS vx, regr_slope(z, x) AS b, regr_intercept(z, x) AS a
                          FROM moves WHERE is_jump GROUP BY ALL),
market AS (SELECT c, part, market, sum((x - mx) * (z - a - b * x)) / any_value(n * vx) AS u
           FROM moves JOIN line ON c = {category} AND part = {split} WHERE is_jump GROUP BY ALL)
SELECT c, part, sqrt(sum(u * u) * count(*) / (count(*) - 1)) FROM market GROUP BY ALL"""


def load(db, slots, activity, markets):
    db.execute("""CREATE TABLE slots (market BIGINT, category VARCHAR, width INTEGER, t_close BIGINT, is_jump BOOLEAN, price DOUBLE,
                  pricing_rows BIGINT, outcome INTEGER, end_date TIMESTAMPTZ, band BIGINT, old DOUBLE, old_close BIGINT)""")
    for digit in range(10):
        db.execute(SLOTS.format(slots=slots, activity=activity, markets=markets, digit=digit))
    db.execute(MOVES)


def read(path):
    with open(path) as file:
        return list(csv.DictReader(file))


def report(label, differences, limit):
    print("%s: %d numbers, largest difference %.1e" % (label, len(differences), max(differences)), flush=True)
    assert max(differences) < limit, label


def check_counts(db, published):
    """Jumps by category and by whether the previous slot had trades."""
    counts = {(c, gap): n for c, gap, n in db.sql("SELECT category, after_gap, count(*) FROM moves WHERE is_jump GROUP BY ALL").fetchall()}
    paper = {(row["category"], row["gap"] != "Zero"): int(row["all_jumps"]) for row in read(published + "/table5_ab.csv") if row["panel"] == "A"}
    assert len(counts) == 8 and all(paper[key] == n for key, n in counts.items())
    print("jumps by category and previous slot match the paper", flush=True)


def check_timing(db):
    timing = db.sql("SELECT count(*) FROM moves WHERE is_jump GROUP BY stage ORDER BY stage").fetchall()
    assert tuple(n for n, in timing) == TIMING, timing
    print("jumps before, at and after the scheduled date match the paper", flush=True)


def check_prices(results, published):
    """Average prices and win shares of the jumps and of the matched smaller moves, against the finished comparison."""
    names = {("old_price", "old_price"), ("new_price", "new_price"), ("improved_share", "win_share")}
    earlier = {(row["category"], row["metric"]): row for row in read(published + "/brier_comparison.csv") if row["comparison"] == "matched"}
    pairs = [(row[mine + "_" + own], earlier[row["category"], theirs][kind]) for row in results if row["split"] == "all" for theirs, own in names for mine, kind in (("jump", "jump"), ("smaller", "non_jump"))]
    report("prices and win shares against the finished comparison", [abs(float(own) - float(other)) for own, other in pairs], 1e-9)


def check_estimates(db, results, split):
    """Both measures, both price levels, jumps and smaller moves."""
    written = {(row["category"], row["group"], row["measure"], row["price_level"]): row for row in results if row["split"] == split}
    names = [(measure, level) for measure in ("slope", "share_backed") for level in ("as published", "usual error removed")]
    found = [(row[:2] + name, "jump" if row[2] else "smaller", value) for row in db.execute(WEIGHTED.format(split=SPLITS[split])).fetchall() for name, value in zip(names, row[3:])]
    report("estimates by " + split, [abs(float(written[key][kind]) - value) for key, kind, value in found], 1e-7)


def check_errors(db, results, split):
    written = {(row["category"], row["group"]): row for row in results if (row["split"], row["measure"], row["price_level"]) == (split, "slope", "as published")}
    found = [row for category in ("category", "'All'") for row in db.execute(ERRORS.format(category=category, split=SPLITS[split])).fetchall()]
    margin = lambda row: (float(row["jump_high"]) - float(row["jump"])) / Z95
    report("errors of the jumps' slopes by " + split, [abs(margin(written[c, part]) / error - 1) for c, part, error in found], 1e-6)


def main(slots, activity, markets, output, threads):
    db, results = duckdb.connect(output + "/check.duckdb", config={"threads": int(threads), "memory_limit": "6GB"}), read(output + "/reversal.csv")
    load(db, slots, activity, markets)
    check_published(db, results, "published")
    for split in SPLITS:
        check_split(db, results, split)


def check_published(db, results, published):
    check_counts(db, published)
    check_timing(db)
    check_prices(results, published)


def check_split(db, results, split):
    check_estimates(db, results, split)
    check_errors(db, results, split)


if __name__ == "__main__":
    main(*sys.argv[1:])
