-- Wallets that supplied liquidity in a marked trade, one row per UTC day, with their address. addresses.sql must run first.
COPY (SELECT wallet, address, day, executions FROM (
        SELECT f.maker AS wallet, s.ts // 86400 AS day, count(*) AS executions
        FROM read_parquet('04_additional_analyses/order_execution/full/*/*.parquet') f JOIN read_parquet('sides/*/*.parquet') s USING (block_number, log_index)
        WHERE f.circular GROUP BY ALL) JOIN 'addresses.parquet' USING (wallet) ORDER BY day, wallet) TO 'wallet_days.parquet' (FORMAT PARQUET);
COPY (SELECT count(*) AS wallet_days, count(DISTINCT wallet) AS wallets, count(DISTINCT day) AS days, sum(executions) AS executions, count(DISTINCT address) AS addresses FROM 'wallet_days.parquet') TO '/dev/stdout' (HEADER);
