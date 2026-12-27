-- Random sports markets with at least one jump after the scheduled end, for a lookup of the game start time.
COPY (SELECT market, count(*) AS late_jumps, any_value(epoch(end_date)) AS end_s
      FROM 'jumps_frozen.parquet' j JOIN (SELECT try_cast(id AS BIGINT) AS market, end_date FROM '00_november/markets_final.parquet') m USING (market)
      WHERE category='Sports & esports' AND t_close>epoch(end_date) GROUP BY market ORDER BY hash(market+20261224) LIMIT 600)
TO 'sports_sample.csv' (HEADER);