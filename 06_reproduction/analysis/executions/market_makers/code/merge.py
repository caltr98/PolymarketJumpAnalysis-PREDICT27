"""Add the 32 groups up and write the tables. Run after summarise.py has finished every group."""
import duckdb

import summarise

SIZES = "(VALUES ('all', true, true), ('without 0.02', false, true), ('only 0.02', true, false)) z(size, with_tiny, with_rest)"
KEEP = "((tiny AND with_tiny) OR (NOT tiny AND with_rest))"
COUNTS = f"""COPY (SELECT source, criterion, size, coalesce(category, 'All') AS category, CASE WHEN grouping(jump_slot) = 1 THEN 'all' WHEN jump_slot THEN 'jump' ELSE 'other' END AS slots,
    sum(n) AS rows, sum(pass_n) AS passing, 100 * sum(pass_n) / sum(n) AS pct, 100 * sum(pass_shares) / sum(shares) AS pct_of_shares, 100 * sum(pass_usd) / sum(usd) AS pct_of_dollars
  FROM read_parquet('summary/counts_*.parquet'), {SIZES} WHERE {KEEP} GROUP BY source, criterion, size, GROUPING SETS ((), (category), (jump_slot), (category, jump_slot)) ORDER BY ALL) TO 'market_makers.csv' (HEADER)"""


def equal_weight(db):
    # Every wallet pair counts once with its own share of passing reversals; every trade counts once.
    names, rows = summarise.PAIR_TESTS, []
    pair = f"WITH p AS (SELECT size, a, b, sum(n) AS n, {', '.join(f'sum(p{i}) AS p{i}' for i in range(len(names)))} FROM read_parquet('summary/pairs_*.parquet'), {SIZES} WHERE {KEEP} GROUP BY ALL)"
    for i, name in enumerate(names):
        rows += [("wallet pair", name, *r) for r in db.execute(f"{pair} SELECT size, count(*), 100 * avg(p{i} / n) FROM p GROUP BY 1").fetchall()]
        rows += [("trade", name, *r) for r in db.execute(f"SELECT size, sum(n), 100 * sum(p{i}) / sum(n) FROM read_parquet('summary/executions_*.parquet'), {SIZES} WHERE {KEEP} GROUP BY 1").fetchall()]
    return rows


def main():
    db = duckdb.connect(config={"threads": 4, "memory_limit": "32GB"}); db.execute("SET enable_progress_bar=false"); db.execute(COUNTS)
    db.execute("CREATE TABLE w (each_counts_once VARCHAR, criterion VARCHAR, size VARCHAR, n BIGINT, pct DOUBLE)"); db.executemany("INSERT INTO w VALUES (?,?,?,?,?)", equal_weight(db))
    db.execute("COPY (FROM w ORDER BY ALL) TO 'equal_weight.csv' (HEADER)")


if __name__ == "__main__":
    main()
