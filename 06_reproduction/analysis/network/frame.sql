COPY (
    SELECT o.market,o.width,o.endpoint AS t_close,o.preceding AS t_pre,
           coalesce(abs(o.price-o.pre_price) >= o.threshold_pp/100.0-0.000001,false) AS is_jump,
           o.preceding IS NULL AS is_first,m.market_has_jump,m.category,
           o.trades AS pricing_rows,o.usd,o.wallets,o.price,o.pre_price
    FROM ordered o JOIN metadata m USING (market)
    ORDER BY o.market,o.endpoint
) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)
