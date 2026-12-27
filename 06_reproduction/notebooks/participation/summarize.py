"""Regenerate the Figure 3 and Table S1 cell summaries from counts.parquet."""
import argparse
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--counts", type=Path, default=HERE.parents[2] / "02_processed_data" / "wallet_participation" / "counts.parquet")
parser.add_argument("--output", type=Path, default=HERE.parent / "data")
args = parser.parse_args()
db = duckdb.connect()
db.read_parquet(str(args.counts)).create_view("counts")
db.execute("""
    CREATE TEMP VIEW grouped AS SELECT *,
        CASE WHEN positive_takers <= 1 THEN positive_takers WHEN positive_takers < 5 THEN 2
             WHEN positive_takers < 13 THEN 5 ELSE 13 END AS wallet_lower
    FROM counts
""")
keys = ["category", "wallet_lower"]
cells = db.sql("""
    SELECT category, wallet_lower, count(*) AS jumps, count(DISTINCT market) AS markets,
           count_if(brier_change < 0) AS improved, count_if(brier_change > 0) AS worsened,
           avg(brier_change) FILTER (WHERE brier_change < 0) AS mean_if_improved,
           avg(brier_change) FILTER (WHERE brier_change > 0) AS mean_if_worsened,
           avg(brier_change) AS mean_change, 100*count_if(brier_change<0)/count(*) AS improved_pct,
           stddev_pop(brier_change) AS population_sd
    FROM grouped GROUP BY ALL ORDER BY category, wallet_lower
""").df()
clusters = db.sql("""
    SELECT category, wallet_lower, market, count(*) AS jumps, sum(brier_change) AS change_sum
    FROM grouped GROUP BY ALL ORDER BY category, wallet_lower, market
""").df()


def resampled_mean(rng, totals, sizes):
    indices = rng.integers(len(sizes), size=len(sizes))
    return totals[indices].sum() / sizes[indices].sum()


def market_interval(group):
    sizes = group.jumps.to_numpy(dtype=int)
    totals = group.change_sum.to_numpy()
    rng = np.random.default_rng(0)
    draws = [resampled_mean(rng, totals, sizes) for _ in range(1000)]
    return np.percentile(draws, [2.5, 97.5]) if len(sizes) > 1 else [np.nan, np.nan]


bounds = [(*key, *market_interval(group)) for key, group in clusters.groupby(keys)]
intervals = pd.DataFrame(bounds, columns=[*keys, "lower95", "upper95"])
figure = cells.assign(mean_reduction=-cells.mean_change)
figure = figure[[*keys, "jumps", "mean_reduction", "population_sd", "improved_pct"]]
table = cells.drop(columns="population_sd").merge(intervals, on=keys, validate="one_to_one")
assert len(cells) == 16 and cells.jumps.sum() == len(db.table("counts"))
weighted_change = table.improved * table.mean_if_improved + table.worsened * table.mean_if_worsened
np.testing.assert_allclose(table.mean_change, weighted_change / table.jumps, rtol=0, atol=1e-12)
args.output.mkdir(exist_ok=True, parents=True)
figure.to_csv(args.output / "positive-taker-figure.csv", index=False)
table.to_csv(args.output / "positive-taker-s1.csv", index=False)
