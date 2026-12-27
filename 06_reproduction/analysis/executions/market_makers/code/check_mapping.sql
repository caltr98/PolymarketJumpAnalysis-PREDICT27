-- Do all rebate rows belong to a known market, and is any condition listed twice?
COPY (SELECT count(*) AS rows, count(*) FILTER (id IS NULL) AS unknown_market, count(*) FILTER (usd <= 0) AS not_positive, count(DISTINCT asset) AS assets, min(usd) AS min_usd, median(usd) AS median_usd, sum(usd) AS total_usd
      FROM read_parquet('rebates/rows_*.parquet') LEFT JOIN '../../00_november/markets_final.parquet' USING (condition_id)) TO '/dev/stdout' (HEADER);
COPY (SELECT count(*) AS markets, count(DISTINCT lower(condition_id)) AS conditions, count(*) FILTER (condition_id != lower(condition_id)) AS not_lower FROM '../../00_november/markets_final.parquet') TO '/dev/stdout' (HEADER);
