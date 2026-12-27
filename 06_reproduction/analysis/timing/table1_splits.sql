CREATE VIEW gamma AS
SELECT try_cast(id AS BIGINT) AS market, lower(tags) AS tags, end_date, closed_time
FROM '00_november/markets_final.parquet';

CREATE TEMP TABLE market_groups AS
SELECT a.market, a.trades, epoch(end_date) AS end_s, epoch(closed_time) AS closed_s, a.duration,
       CASE WHEN a.duration IN (5,15) THEN '5/15-min crypto'
            WHEN a.cat IN ('sports','esports') THEN 'Sports & esports'
            WHEN a.cat='crypto' THEN 'Crypto (excl. 5/15 min)'
            WHEN regexp_matches(tags,'(^|[;,|])\s*(politics|elections)\s*([;,|]|$)') THEN 'Politics & elections'
            ELSE 'Other topics' END AS category
FROM '02_processed_data/records/activity.parquet' a LEFT JOIN gamma g USING (market);

CREATE TEMP TABLE jumps AS
SELECT j.market, j.t_close, j.brier_pre, j.brier_jump, j.brier_change, m.category, m.end_s, m.closed_s,
       CASE sign(j.t_close-m.end_s) WHEN -1 THEN 'before' WHEN 0 THEN 'at' WHEN 1 THEN 'after' ELSE 'no end date' END AS timing
FROM '02_processed_data/records/jumps_frozen.parquet' j LEFT JOIN market_groups m USING (market);

CREATE VIEW per_market AS
SELECT coalesce(category,'All') AS category, coalesce(timing,'All') AS timing, market, count(*) AS n,
       count_if(brier_change<0) AS improved, sum(brier_pre) AS pre, sum(brier_jump) AS closing, sum(brier_change) AS delta
FROM jumps GROUP BY GROUPING SETS ((category,timing,market),(category,market),(timing,market),(market));

CREATE TEMP TABLE scores AS
WITH means AS (
    SELECT category, timing, count(*) AS jump_markets, sum(n) AS jumps, sum(improved) AS improved,
           100.0*sum(improved)/sum(n) AS improved_pct, sum(pre)/sum(n) AS brier_before,
           sum(closing)/sum(n) AS brier_at_jump, sum(delta)/sum(n) AS mean_change
    FROM per_market GROUP BY ALL
), errors AS (
    SELECT category, timing, sqrt(sum((delta-n*mean_change)^2)*max(jump_markets)/(max(jump_markets)-1))/max(jumps) AS se,
           100*sqrt(sum((p.improved-n*improved_pct/100)^2)*max(jump_markets)/(max(jump_markets)-1))/max(jumps) AS improved_se
    FROM per_market p JOIN means USING (category,timing) GROUP BY ALL
)
SELECT m.*, mean_change-1.959964*se AS change_low, mean_change+1.959964*se AS change_high,
       improved_pct-1.959964*improved_se AS improved_low, improved_pct+1.959964*improved_se AS improved_high
FROM means m JOIN errors USING (category,timing);

COPY (SELECT * FROM scores ORDER BY category, timing) TO 'table1_scores.csv' (HEADER);
COPY (SELECT category, count_if(trades>0) AS markets, sum(trades)::BIGINT AS trades
      FROM market_groups GROUP BY ROLLUP(category) ORDER BY category) TO 'table1_coverage.csv' (HEADER);
COPY (SELECT category, strftime(make_timestamp((end_s*1000000)::BIGINT),'%Y') AS end_year, count(*) AS jump_markets,
             quantile_cont((closed_s-end_s)/3600,[0.1,0.25,0.5,0.75,0.9]) AS closed_minus_end_hours,
             100.0*count_if(closed_s-end_s BETWEEN 0 AND 6*3600)/count(*) AS closed_within_6h_after_pct,
             100.0*count_if(closed_s<end_s)/count(*) AS closed_before_end_pct, sum(n)::BIGINT AS jumps, sum(late)::BIGINT AS jumps_after_end
      FROM (SELECT market, any_value(category) category, any_value(end_s) end_s, any_value(closed_s) closed_s, count(*) n, count_if(timing='after') late
            FROM jumps GROUP BY market) GROUP BY ALL ORDER BY ALL) TO 'scheduled_end_meaning.csv' (HEADER);
