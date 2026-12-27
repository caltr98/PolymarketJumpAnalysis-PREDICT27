-- Run from the November directory containing activity.parquet and scored_jumps.parquet.
WITH market_cohorts AS (
    SELECT market, CASE WHEN duration IN (5, 15) THEN 4
                        WHEN cat IN ('sports', 'esports') THEN 2
                        WHEN cat = 'crypto' THEN 3 ELSE 1 END AS cohort
    FROM read_parquet('activity.parquet')
), observations AS (
    SELECT cohort, CASE WHEN takers = 1 THEN 1 WHEN takers BETWEEN 2 AND 4 THEN 2
                        WHEN takers BETWEEN 5 AND 12 THEN 5 WHEN takers >= 13 THEN 13 END AS wallet_lower,
           brier_pre - brier_jump AS reduction
    FROM read_parquet('scored_jumps.parquet') JOIN market_cohorts USING (market)
)
SELECT cohort, wallet_lower, count(*) AS jumps, count(reduction) AS scored,
       count_if(reduction > 0) AS improved, avg(reduction) AS mean_reduction,
       stddev_pop(reduction) AS population_sd,
       mean_reduction - population_sd AS band_low, mean_reduction + population_sd AS band_high
FROM observations GROUP BY cohort, wallet_lower ORDER BY cohort, wallet_lower;
