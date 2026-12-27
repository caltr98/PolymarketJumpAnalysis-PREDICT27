-- Why does weighting by dollars change the answer? Reversals by dollar size (both legs together).
COPY (SELECT CASE WHEN usd < 1 THEN '1: under $1' WHEN usd < 10 THEN '2: $1 to $10' WHEN usd < 100 THEN '3: $10 to $100' WHEN usd < 1000 THEN '4: $100 to $1,000' WHEN usd < 10000 THEN '5: $1,000 to $10,000' ELSE '6: $10,000 or more' END AS size,
        count(*) AS reversals, round(sum(usd)) AS usd, round(100 * avg(same_maker::INT), 1) AS same_maker, round(100 * avg((same_maker AND least(m.up_wallets, m.down_wallets) >= 1)::INT), 1) AS both_sides,
        round(100 * avg((least(m.up_n, m.down_n) = 0 AND least(t.up_n, t.down_n) = 0)::INT), 1) AS neither, count(DISTINCT market) AS markets, count(DISTINCT (least(maker, taker), greatest(maker, taker))) AS pairs
      FROM read_parquet('reversal_rows/*.parquet') GROUP BY 1 ORDER BY 1) TO '/dev/stdout' (HEADER);
COPY (WITH p AS (SELECT least(maker, taker) AS a, greatest(maker, taker) AS b, sum(usd) AS usd, count(*) AS n, avg(same_maker::INT) AS same, avg((least(m.up_n, m.down_n) = 0 AND least(t.up_n, t.down_n) = 0)::INT) AS neither, mode(category) AS category, count(DISTINCT market) AS markets
        FROM read_parquet('reversal_rows/*.parquet') GROUP BY 1, 2)
      SELECT row_number() OVER (ORDER BY usd DESC) AS rank, round(usd) AS usd, round(100 * usd / sum(usd) OVER (), 2) AS pct, round(100 * sum(usd) OVER (ORDER BY usd DESC) / sum(usd) OVER (), 1) AS cumulative, n, markets, round(same, 2) AS same, round(neither, 2) AS neither, category FROM p ORDER BY usd DESC LIMIT 15) TO '/dev/stdout' (HEADER);
