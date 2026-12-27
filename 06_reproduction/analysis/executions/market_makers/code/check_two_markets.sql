-- The Codex thread counted by hand: market 2906527 -> 28 reversals, 28 same maker, 8 two-sided, 1 before opening; 2906528 -> 18, 18, 17, 15.
COPY (SELECT market, count(*) AS reversals, count(*) FILTER (same_maker) AS same_maker, count(*) FILTER (shares = 0.02) AS size_002,
             count(*) FILTER (same_maker AND m.up_n > 0 AND m.down_n > 0) AS two_sided,
             count(*) FILTER (same_maker AND m_pre.up_n > 0 AND m_pre.down_n > 0) AS two_sided_before
      FROM read_parquet('reversal_rows/*.parquet') WHERE market IN (2906527, 2906528) GROUP BY 1 ORDER BY 1) TO '/dev/stdout' (HEADER);
