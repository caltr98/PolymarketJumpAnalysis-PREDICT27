-- First look on the finished groups: % of reversals whose single maker trades passively on both sides with other wallets.
COPY (SELECT coalesce(category, 'All') AS category, size, count(*) AS n, round(100 * avg(same_maker::INT), 2) AS same_maker,
   round(100 * avg((same_maker AND least(m.up_wallets, m.down_wallets) >= 1)::INT), 2) AS both_1, round(100 * avg((same_maker AND least(m.up_wallets, m.down_wallets) >= 10)::INT), 2) AS both_10,
   round(100 * avg((same_maker AND least(m.up_wallets, m.down_wallets) >= 100)::INT), 2) AS both_100, round(100 * avg((same_maker AND least(m_pre.up_wallets, m_pre.down_wallets) >= 1)::INT), 2) AS before_1,
   round(100 * avg((same_maker AND least(m_pre.up_wallets, m_pre.down_wallets) >= 10)::INT), 2) AS before_10,
   round(100 * avg((least(m.up_n, m.down_n) = 0 AND least(t.up_n, t.down_n) = 0)::INT), 2) AS neither, round(median(m.maker_n) FILTER (same_maker), 3) AS median_maker_fraction, round(median(m.top_n) FILTER (same_maker), 3) AS median_top
 FROM read_parquet('reversal_rows/*.parquet'), (VALUES ('all'), ('without 0.02'), ('only 0.02')) z(size)
 WHERE size = 'all' OR (size = 'only 0.02') = (shares = 0.02) GROUP BY GROUPING SETS ((size), (category, size)) ORDER BY ALL) TO '/dev/stdout' (HEADER);
