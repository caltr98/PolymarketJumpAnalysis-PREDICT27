"""Distributions of the measures that have no threshold: maker fraction, largest counterparty, Herfindahl index and inventory imbalance.
All describe the maker's trades with wallets other than its counterparty, in the same market over the whole period. Usage: distributions.py"""
import classify

MEASURES = {"maker fraction, trades": "maker_n", "maker fraction, shares": "maker_shares", "largest counterparty, trades": "top_n", "largest counterparty, shares": "top_shares",
            "Herfindahl, trades": "hhi_n", "Herfindahl, shares": "hhi_shares", "inventory imbalance": "imbalance"}
SOURCES = {"reversals": ("reversal_rows", "same_maker"), "marked_trades": ("execution_rows", "true")}
SIZES = {"all": "true", "without 0.02": "shares != 0.02", "only 0.02": "shares = 0.02"}


def quantiles(source, size, name):
    folder, one_maker = SOURCES[source]; column = f"m.{MEASURES[name]}"
    return f"""SELECT '{source}' AS source, '{name}' AS measure, '{size}' AS size, coalesce(category, 'All') AS category, count(*) AS rows, count({column}) AS known, avg({column}) AS mean,
      unnest([10, 25, 50, 75, 90]) AS percentile, unnest(quantile_cont({column}, [.1, .25, .5, .75, .9])) AS value
      FROM read_parquet('{folder}/*.parquet') WHERE {one_maker} AND {SIZES[size]} GROUP BY GROUPING SETS ((), (category))"""


def main():
    db = classify.connect("dist"); db.execute("CREATE TEMP TABLE d AS " + quantiles("reversals", "all", "inventory imbalance") + " LIMIT 0")
    [db.execute("INSERT INTO d " + quantiles(s, z, n)) for s in SOURCES for z in SIZES for n in MEASURES]
    db.execute("COPY (FROM d ORDER BY ALL) TO 'distributions.csv' (HEADER)")


if __name__ == "__main__":
    main()
