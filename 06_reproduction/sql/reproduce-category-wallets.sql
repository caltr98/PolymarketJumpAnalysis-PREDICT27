-- Run from the settlement-based folder containing activity.parquet and scored_jumps.parquet.
-- Short crypto takes precedence over the archive topic tags.
CREATE OR REPLACE TEMP VIEW market_cohorts AS
SELECT market, trades,
       CASE WHEN duration IN (5, 15) THEN 4
            WHEN cat IN ('sports', 'esports') THEN 2
            WHEN cat = 'crypto' THEN 3
            ELSE 1 END AS cohort
FROM read_parquet('activity.parquet');

CREATE OR REPLACE TEMP VIEW cohort_jumps AS
SELECT cohort, market, t_close, takers, brier_pre, brier_jump, brier_change
FROM read_parquet('scored_jumps.parquet') JOIN market_cohorts USING (market);

CREATE OR REPLACE TEMP VIEW wallet_cutoff_support AS
WITH market_support AS (
    SELECT cohort, market, list_sort(list_distinct(list(takers))) AS wallets
    FROM cohort_jumps WHERE takers > 1 GROUP BY cohort, market
), candidates AS (
    SELECT first, second FROM range(3, 13) x(first), range(5, 33) y(second)
    WHERE second >= first + 2
)
SELECT cohort, first, second, count(*) AS multiwallet_markets,
       count_if(wallets[1] < first) AS low_markets,
       count_if(list_count(list_filter(wallets, w -> w >= first AND w < second)) > 0) AS middle_markets,
       count_if(wallets[-1] >= second) AS high_markets
FROM market_support CROSS JOIN candidates GROUP BY cohort, first, second;

CREATE OR REPLACE TEMP VIEW ranked_wallet_cutoffs AS
SELECT first, second,
       min(least(low_markets, middle_markets, high_markets) / multiwallet_markets) AS min_share
FROM wallet_cutoff_support GROUP BY first, second ORDER BY min_share DESC, first, second;

-- Market-cluster totals for the paired bootstrap. The second scheme checks 4 and 8.
CREATE OR REPLACE TEMP VIEW category_wallet_clusters AS
WITH schemes AS (
    (SELECT 'primary' AS scheme, first, second FROM ranked_wallet_cutoffs LIMIT 1)
    UNION ALL SELECT 'alternative', 4, 8
), assigned AS (
    SELECT *, CASE WHEN takers=1 THEN 1 WHEN takers<first THEN 2
                   WHEN takers<second THEN first ELSE second END AS wallet_lower
    FROM cohort_jumps CROSS JOIN schemes
)
SELECT scheme, cohort, market, wallet_lower, count(*) AS jumps,
       sum(brier_pre) AS pre_sum, sum(brier_jump) AS jump_sum, sum(brier_change) AS change_sum
FROM assigned GROUP BY scheme, cohort, market, wallet_lower
ORDER BY scheme, cohort, wallet_lower, market;

CREATE OR REPLACE TEMP VIEW cohort_baseline AS
WITH census AS (
    SELECT cohort, count(*) AS markets, sum(trades) AS trades
    FROM market_cohorts WHERE trades > 0 GROUP BY GROUPING SETS ((cohort), ())
), detected AS (
    SELECT cohort, count(*) AS jumps, count(DISTINCT market) AS jump_markets
    FROM cohort_jumps GROUP BY GROUPING SETS ((cohort), ())
)
SELECT coalesce(c.cohort, 5) AS cohort, c.markets, c.trades, d.jump_markets, d.jumps
FROM census c JOIN detected d ON c.cohort IS NOT DISTINCT FROM d.cohort ORDER BY cohort;

CREATE OR REPLACE TEMP VIEW cohort_forecast AS
WITH clusters AS (
    SELECT coalesce(cohort, 5) AS cohort, market, count(*) AS jumps,
           sum(brier_pre) AS pre_sum, sum(brier_jump) AS jump_sum,
           sum(brier_change) AS change_sum, count_if(brier_change < 0) AS improved
    FROM cohort_jumps GROUP BY GROUPING SETS ((cohort, market), (market))
), means AS (
    SELECT cohort, count(*) AS markets, sum(jumps) AS jumps, sum(improved) AS improved,
           sum(pre_sum) / sum(jumps) AS before, sum(jump_sum) / sum(jumps) AS at_jump,
           sum(change_sum) / sum(jumps) AS mean_change, sum(improved) / sum(jumps) AS share
    FROM clusters GROUP BY cohort
)
SELECT cohort, any_value(m.before) AS before, any_value(m.at_jump) AS at_jump,
       any_value(m.mean_change) AS mean_change, any_value(m.improved) AS improved, any_value(m.share) AS share,
       1.959964 * sqrt(sum((c.change_sum - c.jumps * m.mean_change)^2)
                      * any_value(m.markets) / (any_value(m.markets) - 1)) / any_value(m.jumps) AS margin
FROM means m JOIN clusters c USING (cohort) GROUP BY cohort ORDER BY cohort;

-- Use the same jumps under all four specifications. The minimum applies only
-- to the markets used to estimate each category's lifetime-trade cutoffs.
CREATE OR REPLACE TEMP VIEW activity_cutoffs AS
WITH support AS (
    SELECT market, count(*) AS jumps FROM cohort_jumps GROUP BY market
)
SELECT cohort, min_jumps, count(*) AS cutoff_markets,
       quantile_disc(trades, 1.0/3) AS low_max, quantile_disc(trades, 2.0/3) AS middle_max
FROM market_cohorts LEFT JOIN support USING (market)
CROSS JOIN unnest([0, 1, 2, 5]) minimum(min_jumps)
WHERE trades > 0 AND coalesce(jumps, 0) >= min_jumps
GROUP BY cohort, min_jumps;

CREATE OR REPLACE TEMP VIEW activity_wallet_clusters AS
SELECT cuts.min_jumps, totals.cohort, totals.market, totals.wallet_lower,
       CASE WHEN markets.trades <= cuts.low_max THEN 1
            WHEN markets.trades <= cuts.middle_max THEN 2
            ELSE 3 END AS band,
       totals.jumps, totals.pre_sum, totals.jump_sum, totals.change_sum
FROM category_wallet_clusters totals
JOIN market_cohorts markets USING (cohort, market)
JOIN activity_cutoffs cuts USING (cohort)
WHERE totals.scheme = 'primary';

CREATE OR REPLACE TEMP VIEW activity_wallet_sensitivity AS
SELECT min_jumps, cohort, band, wallet_lower, sum(jumps) AS jumps, count(*) AS markets,
       sum(pre_sum) / sum(jumps) AS before, sum(jump_sum) / sum(jumps) AS at_jump,
       sum(change_sum) / sum(jumps) AS mean_change
FROM activity_wallet_clusters GROUP BY min_jumps, cohort, band, wallet_lower
ORDER BY min_jumps, cohort, band, wallet_lower;
