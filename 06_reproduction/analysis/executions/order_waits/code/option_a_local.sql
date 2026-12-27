-- Local DuckDB, from order_waits/code. Transfer match_ids.parquet to order_audit/.
COPY (SELECT block_number::UINTEGER AS block_number, (log_index-1)::UINTEGER AS summary_log,
lower(topics[2]) AS taker_hash, lower(transaction_hash) AS tx,'0x'||right(lower(topics[3]),40) AS wallet
FROM '../../../required_logs/*.parquet' WHERE topics[1]='0x174b3811690657c217184f89418266767c87e4805d09680c39fc9c031c0cab7c'
AND block_number>=94968833) TO '../match_raw.parquet' (FORMAT PARQUET,COMPRESSION ZSTD);
COPY (SELECT block_number,summary_log, min((block_number::BIGINT << 32)+summary_log) OVER (PARTITION BY taker_hash) - ((block_number::BIGINT << 32)+summary_log) AS delta
FROM '../match_raw.parquet' WHERE taker_hash IS NOT NULL AND length(taker_hash)=66
ORDER BY block_number,summary_log) TO '../match_ids.parquet' (FORMAT PARQUET,COMPRESSION ZSTD);
SELECT count(*), count_if(r.tx=lower(f.transaction_hash) AND r.wallet=lower(f.taker)), count_if(r.tx IS NULL),count_if(r.taker_hash IS NULL)
FROM '../../../extension/fills_extension.parquet' f
JOIN '../../../extension/sides.parquet' s USING(block_number,log_index)
LEFT JOIN '../match_raw.parquet' r ON r.block_number=s.block_number AND r.summary_log=s.summary_log
WHERE NOT s.is_summary AND f.block_number>=94968833;
WITH t AS (SELECT block_number,log_index,unhex(substr(taker,3)) AS w FROM '../../../extension/fills_extension.parquet' WHERE block_number>=94968833),
r AS (SELECT block_number,summary_log,unhex(substr(wallet,3)) AS w2 FROM '../match_raw.parquet')
SELECT count(*), count_if(w IS DISTINCT FROM w2),count_if(w IS NULL)
FROM t JOIN '../../../extension/sides.parquet' s USING(block_number,log_index) LEFT JOIN r USING(block_number,summary_log) WHERE NOT s.is_summary;
