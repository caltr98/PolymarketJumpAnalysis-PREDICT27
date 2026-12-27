-- Order execution. Use clean destinations and separate sessions for each side.
SET threads=7;
SET memory_limit='120GB';
COPY (WITH members AS (SELECT block_number,log_index,exact FROM 'order_audit/prior_members.parquet' UNION ALL SELECT block_number,log_index,exact FROM 'marks/members.parquet'), trades AS (SELECT hash(lower(maker)) a,hash(lower(taker)) b,exact FROM '../../00_november/trades_final.parquet' JOIN members USING(block_number,log_index))
SELECT unnest([a,b]) AS w,exact FROM trades) TO 'order_audit/all_roles.parquet' (FORMAT PARQUET);
COPY (SELECT w,bool_or(exact) AS exact FROM 'order_audit/all_roles.parquet' GROUP BY w) TO 'order_audit/ever.parquet' (FORMAT PARQUET);
COPY ((WITH src AS (SELECT * FROM 'full/bucket=*/*.parquet' WHERE resting_ms IS NOT NULL),
keys_c AS (SELECT maker,token,resting_ms,bool_or(exact) AS ex FROM src WHERE circular GROUP BY ALL),
orders AS (SELECT maker,token,resting_ms,ex,bool_or(w IS NULL) AS outside_all, bool_or(NOT coalesce(e.exact,false)) AS outside_exact
FROM src s JOIN keys_c USING(maker,token,resting_ms) LEFT JOIN 'order_audit/ever.parquet' e ON s.taker=e.w GROUP BY ALL)
SELECT 'maker' AS kind,count_if(outside_all AND ex) AS exact_vs_all,count(*) AS n,count_if(outside_all) AS n_out,count_if(ex) AS nx,count_if(ex AND outside_exact) AS nx_out FROM orders) UNION ALL (WITH src AS (SELECT * FROM 'full/bucket=*/*.parquet' WHERE taking_ms IS NOT NULL),
keys_c AS (SELECT taker,market,taking_ms,bool_or(exact) AS ex FROM src WHERE circular GROUP BY ALL),
orders AS (SELECT taker,market,taking_ms,ex,bool_or(w IS NULL) AS outside_all, bool_or(NOT coalesce(e.exact,false)) AS outside_exact
FROM src s JOIN keys_c USING(taker,market,taking_ms) LEFT JOIN 'order_audit/ever.parquet' e ON s.maker=e.w GROUP BY ALL)
SELECT 'taker' AS kind,count_if(outside_all AND ex) AS exact_vs_all,count(*) AS n,count_if(outside_all) AS n_out,count_if(ex) AS nx,count_if(ex AND outside_exact) AS nx_out FROM orders)) TO 'order_audit/ever_counts.csv' (HEADER);
SELECT count(*),count_if(circular),count_if(f.exact),count_if(circular AND resting_ms IS NULL),count_if(circular AND taking_ms IS NULL),count_if(circular AND resting_ms IS NOT NULL AND taking_ms IS NOT NULL),count_if(circular AND (m.w IS NULL OR t.w IS NULL)), count_if(f.exact AND (NOT m.exact OR NOT t.exact)) FROM 'full/*/*.parquet' f LEFT JOIN 'order_audit/ever.parquet' m ON m.w=f.maker LEFT JOIN 'order_audit/ever.parquet' t ON t.w=f.taker;
COPY (SELECT block_number,log_index,lower(order_hash) AS maker_hash,summary_log,lower(transaction_hash) AS tx,lower(taker) AS wallet
 FROM '../../00_november/trades_final.parquet' WHERE block_number BETWEEN 86126080 AND 98079014 AND (order_hash IS NOT NULL OR summary_log IS NOT NULL)) TO 'order_audit/known' (FORMAT PARQUET, FILE_SIZE_BYTES '1GB');
COPY (SELECT f.block_number,f.log_index,k.maker_hash, k.summary_log, f.maker,f.token,f.resting_ms,f.taker,f.market,f.taking_ms,f.circular,f.exact,k.tx,k.wallet
FROM 'full/*/*.parquet' f JOIN 'order_audit/known/*.parquet' k USING(block_number,log_index))
TO 'order_audit/bench' (FORMAT PARQUET, FILE_SIZE_BYTES '1GB');
-- Run maker in a fresh DuckDB session.
CREATE TEMP TABLE tagged AS SELECT maker, token, resting_ms,maker_hash AS real_id,circular,b0.exact,w IS NULL AS outside_all, NOT coalesce(e.exact,false) AS outside_exact FROM 'order_audit/bench/*.parquet' b0 LEFT JOIN 'order_audit/ever.parquet' e ON taker=e.w WHERE maker_hash IS NOT NULL;

CREATE TEMP TABLE actual AS SELECT real_id,bool_or(circular) AS circ,bool_or(exact) AS ex,bool_or(outside_all) AS yes_all,bool_or(outside_exact) AS yes_exact,count(*) AS fills,count(resting_ms) AS timed FROM tagged GROUP BY real_id HAVING bool_or(circular);
CREATE TEMP TABLE grouped AS SELECT maker, token, resting_ms,bool_or(circular) AS circ,bool_or(exact) AS ex,bool_or(outside_all) AS yes_all,bool_or(outside_exact) AS yes_exact,count(*) AS fills FROM tagged WHERE resting_ms IS NOT NULL GROUP BY ALL HAVING bool_or(circular);
CREATE TEMP TABLE edges AS SELECT maker, token, resting_ms,real_id, count(*) OVER(PARTITION BY real_id) AS parts FROM (SELECT DISTINCT maker, token, resting_ms,real_id FROM tagged SEMI JOIN actual USING(real_id) WHERE resting_ms IS NOT NULL);
CREATE TEMP TABLE test AS SELECT maker, token, resting_ms,count(DISTINCT real_id) AS hashes, min(real_id) FILTER (WHERE circular) AS real_id,
bool_or(circular AND coalesce(a_true,false)) AS confirmed_all,bool_or(exact AND coalesce(x_true,false)) AS confirmed_exact
FROM tagged SEMI JOIN grouped USING(maker, token, resting_ms) LEFT JOIN (SELECT real_id,yes_all a_true,yes_exact x_true FROM actual) USING(real_id) GROUP BY ALL;
CREATE TEMP TABLE assess AS SELECT g.*,x.hashes,x.confirmed_all,x.confirmed_exact,e.parts,a.fills AS real_fills,a.yes_all AS true_all,a.yes_exact AS true_exact FROM grouped g JOIN test x USING(maker, token, resting_ms) JOIN actual a USING(real_id) JOIN edges e USING(maker, token, resting_ms,real_id);
COPY (SELECT 'circ' AS criterion, (SELECT count(*) FROM actual WHERE circ) AS real_orders,(SELECT count(*) FROM actual WHERE circ AND yes_all) AS real_positive,
(SELECT count(*) FROM actual WHERE circ AND timed=0) AS untimed,
(SELECT count(*) FROM actual WHERE circ AND timed<fills) AS incomplete,
(SELECT count(*) FROM (SELECT DISTINCT real_id FROM edges WHERE parts>1) JOIN actual USING(real_id) WHERE circ) AS split,
count(*) AS proxies,count_if(hashes>1) AS merged,count_if(hashes=1 AND parts=1 AND real_fills=fills) AS identical,
count_if(yes_all) AS positive,count_if(yes_all AND hashes=1 AND parts=1 AND real_fills=fills) AS identical_pos,count_if(yes_all AND hashes>1) AS merged_pos,
count_if(yes_all AND hashes=1 AND true_all) AS confirmed_unmerged,count_if(yes_all AND confirmed_all) AS supported
FROM assess WHERE circ UNION ALL SELECT 'ex' AS criterion, (SELECT count(*) FROM actual WHERE ex) AS real_orders,(SELECT count(*) FROM actual WHERE ex AND yes_exact) AS real_positive,
(SELECT count(*) FROM actual WHERE ex AND timed=0) AS untimed,
(SELECT count(*) FROM actual WHERE ex AND timed<fills) AS incomplete,
(SELECT count(*) FROM (SELECT DISTINCT real_id FROM edges WHERE parts>1) JOIN actual USING(real_id) WHERE ex) AS split,
count(*) AS proxies,count_if(hashes>1) AS merged,count_if(hashes=1 AND parts=1 AND real_fills=fills) AS identical,
count_if(yes_exact) AS positive,count_if(yes_exact AND hashes=1 AND parts=1 AND real_fills=fills) AS identical_pos,count_if(yes_exact AND hashes>1) AS merged_pos,
count_if(yes_exact AND hashes=1 AND true_exact) AS confirmed_unmerged,count_if(yes_exact AND confirmed_exact) AS supported
FROM assess WHERE ex) TO 'order_audit/maker_validation.csv' (HEADER);
WITH z AS (SELECT maker_hash AS id,b.circular,b.exact,taker AS opponent FROM 'order_audit/bench/*.parquet' b), targets AS (SELECT id,bool_or(exact) AS x FROM z WHERE circular GROUP BY id), outside AS (SELECT id,bool_or(w IS NULL) AS never FROM z LEFT JOIN 'order_audit/ever.parquet' e ON opponent=w WHERE NOT coalesce(e.exact,false) GROUP BY id)
SELECT count(*),count_if(never),count_if(x),count_if(x AND never IS NOT NULL) FROM targets LEFT JOIN outside USING(id);
-- Run taker in a fresh DuckDB session.
CREATE TEMP TABLE tagged AS SELECT taker, market, taking_ms,((block_number::BIGINT << 32)+summary_log+delta) AS real_id,circular,b0.exact,w IS NULL AS outside_all, NOT coalesce(e.exact,false) AS outside_exact FROM 'order_audit/bench/*.parquet' b0 JOIN 'order_audit/match_ids.parquet' USING(block_number,summary_log) LEFT JOIN 'order_audit/ever.parquet' e ON maker=e.w WHERE ((block_number::BIGINT << 32)+summary_log+delta) IS NOT NULL;

CREATE TEMP TABLE actual AS SELECT real_id,bool_or(circular) AS circ,bool_or(exact) AS ex,bool_or(outside_all) AS yes_all,bool_or(outside_exact) AS yes_exact,count(*) AS fills,count(taking_ms) AS timed FROM tagged GROUP BY real_id HAVING bool_or(circular);
CREATE TEMP TABLE grouped AS SELECT taker, market, taking_ms,bool_or(circular) AS circ,bool_or(exact) AS ex,bool_or(outside_all) AS yes_all,bool_or(outside_exact) AS yes_exact,count(*) AS fills FROM tagged WHERE taking_ms IS NOT NULL GROUP BY ALL HAVING bool_or(circular);
CREATE TEMP TABLE edges AS SELECT taker, market, taking_ms,real_id, count(*) OVER(PARTITION BY real_id) AS parts FROM (SELECT DISTINCT taker, market, taking_ms,real_id FROM tagged SEMI JOIN actual USING(real_id) WHERE taking_ms IS NOT NULL);
CREATE TEMP TABLE test AS SELECT taker, market, taking_ms,count(DISTINCT real_id) AS hashes, min(real_id) FILTER (WHERE circular) AS real_id,
bool_or(circular AND coalesce(a_true,false)) AS confirmed_all,bool_or(exact AND coalesce(x_true,false)) AS confirmed_exact
FROM tagged SEMI JOIN grouped USING(taker, market, taking_ms) LEFT JOIN (SELECT real_id,yes_all a_true,yes_exact x_true FROM actual) USING(real_id) GROUP BY ALL;
CREATE TEMP TABLE assess AS SELECT g.*,x.hashes,x.confirmed_all,x.confirmed_exact,e.parts,a.fills AS real_fills,a.yes_all AS true_all,a.yes_exact AS true_exact FROM grouped g JOIN test x USING(taker, market, taking_ms) JOIN actual a USING(real_id) JOIN edges e USING(taker, market, taking_ms,real_id);
COPY (SELECT 'circ' AS criterion, (SELECT count(*) FROM actual WHERE circ) AS real_orders,(SELECT count(*) FROM actual WHERE circ AND yes_all) AS real_positive,
(SELECT count(*) FROM actual WHERE circ AND timed=0) AS untimed,
(SELECT count(*) FROM actual WHERE circ AND timed<fills) AS incomplete,
(SELECT count(*) FROM (SELECT DISTINCT real_id FROM edges WHERE parts>1) JOIN actual USING(real_id) WHERE circ) AS split,
count(*) AS proxies,count_if(hashes>1) AS merged,count_if(hashes=1 AND parts=1 AND real_fills=fills) AS identical,
count_if(yes_all) AS positive,count_if(yes_all AND hashes=1 AND parts=1 AND real_fills=fills) AS identical_pos,count_if(yes_all AND hashes>1) AS merged_pos,
count_if(yes_all AND hashes=1 AND true_all) AS confirmed_unmerged,count_if(yes_all AND confirmed_all) AS supported
FROM assess WHERE circ UNION ALL SELECT 'ex' AS criterion, (SELECT count(*) FROM actual WHERE ex) AS real_orders,(SELECT count(*) FROM actual WHERE ex AND yes_exact) AS real_positive,
(SELECT count(*) FROM actual WHERE ex AND timed=0) AS untimed,
(SELECT count(*) FROM actual WHERE ex AND timed<fills) AS incomplete,
(SELECT count(*) FROM (SELECT DISTINCT real_id FROM edges WHERE parts>1) JOIN actual USING(real_id) WHERE ex) AS split,
count(*) AS proxies,count_if(hashes>1) AS merged,count_if(hashes=1 AND parts=1 AND real_fills=fills) AS identical,
count_if(yes_exact) AS positive,count_if(yes_exact AND hashes=1 AND parts=1 AND real_fills=fills) AS identical_pos,count_if(yes_exact AND hashes>1) AS merged_pos,
count_if(yes_exact AND hashes=1 AND true_exact) AS confirmed_unmerged,count_if(yes_exact AND confirmed_exact) AS supported
FROM assess WHERE ex) TO 'order_audit/taker_validation.csv' (HEADER);
WITH z AS (SELECT ((block_number::BIGINT << 32)+summary_log+delta) AS id,b.circular,b.exact,maker AS opponent FROM 'order_audit/bench/*.parquet' b JOIN 'order_audit/match_ids.parquet' USING(block_number,summary_log)), targets AS (SELECT id,bool_or(exact) AS x FROM z WHERE circular GROUP BY id), outside AS (SELECT id,bool_or(w IS NULL) AS never FROM z LEFT JOIN 'order_audit/ever.parquet' e ON opponent=w WHERE NOT coalesce(e.exact,false) GROUP BY id)
SELECT count(*),count_if(never),count_if(x),count_if(x AND never IS NOT NULL) FROM targets LEFT JOIN outside USING(id);
WITH m AS (SELECT block_number,log_index,exact FROM 'order_audit/prior_members.parquet' UNION ALL SELECT block_number,log_index,exact FROM 'marks/members.parquet'), pos AS (
 SELECT m.block_number,m.log_index, count(t.log_index) n, min(hash(t.maker,t.taker))<>max(hash(t.maker,t.taker)) AS conflict FROM m LEFT JOIN '../../00_november/trades_final.parquet' t USING(block_number,log_index) GROUP BY 1,2)
 SELECT count(*), count_if(n=0),count_if(n>1), count_if(conflict) FROM pos;
SELECT count(*),count_if(b.circular),count_if(b.exact), count_if(delta IS NULL),count_if(b.circular AND delta IS NULL),count_if(hash(wallet)<>taker) FROM 'order_audit/bench/*.parquet' b LEFT JOIN 'order_audit/match_ids.parquet' USING(block_number,summary_log) WHERE block_number>=94968833 AND summary_log IS NOT NULL;
WITH base AS (SELECT maker,token,resting_ms,taker AS opponent,circular,exact FROM 'full/*/*.parquet' WHERE resting_ms IS NOT NULL),
people AS (SELECT w FROM 'order_audit/all_roles.parquet' GROUP BY w),
outside AS (SELECT DISTINCT maker,token,resting_ms FROM base ANTI JOIN people ON opponent=w)
SELECT count(*) FROM (SELECT maker,token,resting_ms FROM base WHERE circular INTERSECT SELECT * FROM outside);
WITH base AS (SELECT taker,market,taking_ms,maker AS opponent,circular,exact FROM 'full/*/*.parquet' WHERE taking_ms IS NOT NULL),
people AS (SELECT w FROM 'order_audit/all_roles.parquet' GROUP BY w),
outside AS (SELECT DISTINCT taker,market,taking_ms FROM base ANTI JOIN people ON opponent=w)
SELECT count(*) FROM (SELECT taker,market,taking_ms FROM base WHERE circular INTERSECT SELECT * FROM outside);
