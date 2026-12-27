-- Run after reproduce-category-wallets.sql from the verified jump directory.
CREATE TEMP VIEW wallet_jump_distribution AS
WITH cells AS (
    SELECT cohort, market, CASE WHEN takers=1 THEN 1 WHEN takers<6 THEN 2
             WHEN takers<14 THEN 6 ELSE 14 END AS wallet_lower, brier_change
    FROM cohort_jumps
)
SELECT cohort,wallet_lower,count(*) jumps,count(DISTINCT market) markets,
       avg(brier_change) AS mean_change, countif(brier_change<0) improved,
       100.0*countif(brier_change<0)/count(*) AS improved_pct,
       quantile_cont(brier_change,.25) AS q25, median(brier_change) AS median_change,
       quantile_cont(brier_change,.75) AS q75
FROM cells GROUP BY ALL;

-- Each market belongs to one activity band. Within a band it can supply multiple jumps.
CREATE TEMP VIEW primary_band_precision AS
WITH clusters AS (
    SELECT cohort,wallet_lower,band,jumps,change_sum,
           sum(change_sum) OVER w / sum(jumps) OVER w AS mean_change
    FROM activity_wallet_clusters WHERE min_jumps=0
    WINDOW w AS (PARTITION BY cohort,wallet_lower,band)
)
SELECT cohort,wallet_lower,band,count(*) AS markets,sum(jumps) AS jumps,mean_change,
       (count(*)::DOUBLE/(count(*)-1))*sum((change_sum-jumps*mean_change)^2)/sum(jumps)^2 AS variance_of_mean
FROM clusters GROUP BY ALL;

CREATE TEMP VIEW activity_differences AS
SELECT l.cohort,l.wallet_lower,l.jumps low_jumps,h.jumps high_jumps,
       l.markets low_markets,h.markets high_markets,l.mean_change-h.mean_change AS low_minus_high,
       1.96*sqrt(l.variance_of_mean+h.variance_of_mean) AS margin95
FROM primary_band_precision l JOIN primary_band_precision h USING (cohort,wallet_lower)
WHERE l.band=1 AND h.band=3;
