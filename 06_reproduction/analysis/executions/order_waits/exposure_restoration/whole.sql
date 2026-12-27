COPY (WITH all_slots AS (SELECT * FROM 'slots/*.parquet'), pooled AS
(SELECT *, 'all' AS population,1 weight FROM all_slots UNION ALL SELECT *,'matched',paired FROM all_slots WHERE paired>0)
SELECT population,is_jump, sum(weight)::BIGINT AS slots,sum(weight*inc::int)::BIGINT AS circular_slots,
sum(weight*ex::int)::BIGINT AS exact_slots,
sum(weight*(inc AND abs(usd-ci)<0.000001)::int)::BIGINT AS only_circular_volume,
sum(weight*usd) AS dollars,sum(weight*ci) AS circular_dollars,
sum(weight*usd) FILTER(inc) AS flagged_dollars, sum(weight*ce) AS exact_dollars
FROM pooled GROUP BY ALL ORDER BY 1,2) TO 'all_market_slots.csv' (HEADER)
