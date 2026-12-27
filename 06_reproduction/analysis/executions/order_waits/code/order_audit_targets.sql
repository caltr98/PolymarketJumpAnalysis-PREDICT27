COPY (SELECT block_number, log_index, transaction_hash, order_hash, summary_log,
    maker, taker, market_id, token_amount, token_native, timestamp
 from '../../00_november/trades_final.parquet' join (select block_number,log_index from 'full/*/*.parquet' where exact and round(shares,6)=0.02) using(block_number,log_index) where block_number between 86126080 and 98079014 ) TO 'order_audit/targets.parquet' (FORMAT PARQUET);
COPY (SELECT block_number, log_index, transaction_hash, order_hash, summary_log, maker, taker, market_id, token_amount, token_native, timestamp FROM '../../00_november/trades_final.parquet' WHERE order_hash IN (SELECT order_hash FROM 'order_audit/targets.parquet' WHERE order_hash IS NOT NULL)) TO 'order_audit/observed_maker_fills.parquet' (FORMAT PARQUET);
WITH orders AS (
  SELECT order_hash, count(*) AS fills, count(DISTINCT lower(maker)) AS makers,
         count(DISTINCT lower(taker)) AS takers, count(DISTINCT (block_number, log_index)) AS positions,
         count(*) FILTER (WHERE lower(maker) = lower(taker)) AS self_matches,
         count(*) FILTER (WHERE lower(taker) IN ('0xe111180000d2663c0091e4f400237545b87b996b','0xe2222d279d744050d28e00520010520000310f59')) AS exchange
  FROM 'order_audit/observed_maker_fills.parquet' GROUP BY order_hash
)
SELECT count(*),sum(fills),count_if(fills>1), count_if(takers>1), count_if(makers<>1),
       count_if(positions<>fills),sum(self_matches),sum(exchange) FROM orders;
WITH target_pairs AS (
 SELECT DISTINCT order_hash, lower(taker) AS wallet FROM 'order_audit/targets.parquet' WHERE order_hash IS NOT NULL
), extra AS (
 SELECT f.order_hash, lower(f.taker) AS wallet, f.block_number, f.log_index
 FROM 'order_audit/observed_maker_fills.parquet' f
 ANTI JOIN target_pairs t ON t.order_hash=f.order_hash AND t.wallet=lower(f.taker)
)
SELECT count(*), count(DISTINCT e.order_hash), count(DISTINCT e.wallet),
 count(DISTINCT e.order_hash) FILTER (WHERE m.log_index IS NULL),
 count(DISTINCT e.order_hash) FILTER (WHERE m.log_index IS NOT NULL)
FROM extra e LEFT JOIN 'marks/members.parquet' m USING(block_number,log_index);
