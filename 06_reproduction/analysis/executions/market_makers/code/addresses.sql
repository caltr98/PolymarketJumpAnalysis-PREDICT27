COPY (SELECT DISTINCT hash(lower(maker)) AS wallet, lower(maker) AS address FROM read_parquet('../../00_november/trades_final.parquet')
      WHERE block_number BETWEEN 86126080 AND 98079014 AND timestamp >= 1777374000) TO 'addresses.parquet' (FORMAT PARQUET);
