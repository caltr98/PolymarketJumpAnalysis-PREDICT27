-- Totals that earlier work already established, for comparison.
COPY (SELECT coalesce(category, 'All') AS category, count(*) AS reversals, count(*) FILTER (same_maker) AS same_maker, round(100 * avg(same_maker::INT), 2) AS pct FROM read_parquet('reversal_rows/*.parquet') GROUP BY GROUPING SETS ((), (category)) ORDER BY ALL) TO '/dev/stdout' (HEADER);
COPY (SELECT count(*) AS marked, count(*) FILTER (exact) AS exact, count(*) FILTER (exact AND shares = 0.02) AS exact_002 FROM read_parquet('execution_rows/*.parquet')) TO '/dev/stdout' (HEADER);
