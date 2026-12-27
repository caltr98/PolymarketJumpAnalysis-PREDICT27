-- One pass over the trade archive: block time and economic direction of the maker, split by market group.
-- maker_up is true when the maker gains exposure to the first token (buys token 1 or sells token 2).
COPY (SELECT block_number, log_index, timestamp AS ts, (maker_direction = 'BUY') = (nonusdc_side = 'token1') AS maker_up,
             try_cast(market_id AS INTEGER) % 32 AS bucket
      FROM read_parquet('../../00_november/trades_final.parquet')
      WHERE block_number BETWEEN 86126080 AND 98079014 AND timestamp >= 1777374000)
TO 'sides' (FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (bucket), OVERWRITE_OR_IGNORE);
