-- The few legs of reversals that the paper does not mark as circular.
COPY (SELECT wallet, address, day, count(*) AS executions FROM (
        SELECT maker AS wallet, close_ts // 86400 AS day FROM read_parquet('reversal_rows/*.parquet')
        UNION ALL SELECT CASE WHEN same_maker THEN maker ELSE taker END, open_ts // 86400 FROM read_parquet('reversal_rows/*.parquet'))
      ANTI JOIN 'wallet_days.parquet' USING (wallet, day) JOIN 'addresses.parquet' USING (wallet) GROUP BY ALL) TO 'wallet_days_extra.parquet' (FORMAT PARQUET);
