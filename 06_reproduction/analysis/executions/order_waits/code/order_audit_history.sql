-- Run locally from order_waits/code and transfer the output into order_audit in the order execution folder.
COPY (SELECT block_number::UINTEGER block_number, log_index::UINTEGER log_index,
 bool_or(unrestricted_exact_flag) AS exact
 FROM '../../../circular/report_in/gpu/all_members/*.parquet'
 WHERE unrestricted_inclusive_flag AND block_number < 86126080
 GROUP BY 1,2 ORDER BY 1,2) TO '../prior_members.parquet' (COMPRESSION ZSTD);
-- Run below in the order execution folder.
COPY (WITH wallets AS (SELECT DISTINCT lower(taker) AS w FROM 'order_audit/observed_maker_fills.parquet')
 SELECT block_number, log_index, lower(maker) AS a, lower(taker) AS b
 FROM '../../00_november/trades_final.parquet'
 WHERE lower(maker) IN (SELECT w FROM wallets) OR lower(taker) IN (SELECT w FROM wallets)
 ) TO 'order_audit/counterparty_history.parquet' (FORMAT PARQUET, COMPRESSION ZSTD);
COPY (WITH target_pairs AS (
 SELECT DISTINCT order_hash, lower(taker) AS wallet FROM 'order_audit/targets.parquet' WHERE order_hash IS NOT NULL
), extra AS (
 SELECT DISTINCT f.order_hash, lower(f.maker) AS owner_wallet, lower(f.taker) AS wallet
 FROM 'order_audit/observed_maker_fills.parquet' f
 ANTI JOIN target_pairs t ON t.order_hash=f.order_hash AND t.wallet=lower(f.taker)
), members AS (
 SELECT block_number,log_index,exact FROM 'order_audit/prior_members.parquet'
 UNION ALL SELECT block_number,log_index,exact FROM 'marks/members.parquet'
), pairs AS (
 SELECT least(a,b) AS x,greatest(a,b) AS y,bool_or(exact) AS exact
 FROM 'order_audit/counterparty_history.parquet' JOIN members USING(block_number,log_index)
 GROUP BY 1,2
), activity AS (
 SELECT w, bool_or(exact) AS exact FROM (SELECT x AS w,exact FROM pairs UNION ALL SELECT y,exact FROM pairs) GROUP BY w
)
SELECT e.*, p.x IS NULL AS pair_absent, NOT coalesce(p.exact,false) AS pair_absent_exact,
 g.w IS NULL AS global_absent, NOT coalesce(g.exact,false) AS global_absent_exact
FROM extra e LEFT JOIN pairs p ON p.x=least(e.wallet,e.owner_wallet) AND p.y=greatest(e.wallet,e.owner_wallet)
LEFT JOIN activity g ON g.w=e.wallet
) TO 'order_audit/counterparty_flags.parquet' (FORMAT PARQUET);
WITH flags AS (SELECT * FROM 'order_audit/counterparty_flags.parquet')
SELECT criterion, count(distinct order_hash), count(distinct wallet), count(*)
FROM flags, LATERAL (VALUES ('any',true),('pair',pair_absent),('global',global_absent),('pair_exact',pair_absent_exact),('global_exact',global_absent_exact)) c(criterion,met)
WHERE met GROUP BY criterion ORDER BY criterion;
WITH m AS (SELECT block_number,log_index,exact FROM 'order_audit/prior_members.parquet' UNION ALL SELECT block_number,log_index,exact FROM 'marks/members.parquet'), h AS (SELECT * FROM 'order_audit/counterparty_history.parquet')
SELECT count(*),count(DISTINCT (h.block_number,h.log_index)),count_if(a IS NULL OR b IS NULL), min(h.block_number),max(h.block_number),count_if(m.exact), count_if(m.log_index IS NOT NULL AND h.block_number<86126080),count_if(m.log_index IS NOT NULL)
FROM h LEFT JOIN m USING(block_number,log_index);
WITH m AS (SELECT block_number,log_index,exact FROM 'order_audit/prior_members.parquet' UNION ALL SELECT block_number,log_index,exact FROM 'marks/members.parquet'), seen AS (
SELECT a,b,exact FROM 'order_audit/counterparty_history.parquet' JOIN m USING (block_number,log_index)
), both_sides AS (SELECT a AS w,b AS partner,exact FROM seen UNION ALL SELECT b,a,exact FROM seen),
test AS (SELECT f.order_hash,f.wallet,f.owner_wallet, count(w)=0 AS g, count_if(exact)=0 AS gx,
count_if(partner=owner_wallet)=0 AS p, count_if(exact AND partner=owner_wallet)=0 AS px
FROM 'order_audit/counterparty_flags.parquet' f LEFT JOIN both_sides ON wallet=w GROUP BY 1,2,3)
SELECT count(*),count_if(g<>global_absent OR gx<>global_absent_exact OR p<>pair_absent OR px<>pair_absent_exact) FROM test JOIN 'order_audit/counterparty_flags.parquet' USING(order_hash,wallet,owner_wallet);
WITH d AS (SELECT block_number,log_index,count(*) n,min(a)<>max(a) OR min(b)<>max(b) AS diff FROM 'order_audit/counterparty_history.parquet' GROUP BY 1,2 HAVING count(*)>1), m AS (SELECT block_number,log_index FROM 'order_audit/prior_members.parquet' UNION ALL SELECT block_number,log_index FROM 'marks/members.parquet') SELECT count(*),sum(n-1),count_if(diff),count(m.log_index), count_if(diff AND m.log_index IS NOT NULL),count_if(d.log_index IS NULL) FROM d LEFT JOIN m USING(block_number,log_index);
SELECT sum(token_native),sum(token_native) FILTER (WHERE wallet IS NOT NULL),sum(token_native) FILTER (WHERE pair_absent),sum(token_native) FILTER (WHERE global_absent),sum(token_native) FILTER (WHERE pair_absent_exact),sum(token_native) FILTER (WHERE global_absent_exact),count(*),count(wallet)
FROM 'order_audit/observed_maker_fills.parquet' f LEFT JOIN 'order_audit/counterparty_flags.parquet' g ON f.order_hash=g.order_hash AND lower(f.taker)=g.wallet;
