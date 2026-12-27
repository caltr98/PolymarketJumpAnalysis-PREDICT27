-- Use the same usable tape and ordering as the closing-slot replay.
CREATE TEMP VIEW af AS SELECT * FROM read_parquet('gpu_results/all_slots/{part}.parquet');
CREATE TEMP VIEW am AS SELECT * FROM read_parquet('gpu_results/all_members/{part}.parquet');
CREATE TEMP VIEW jm AS SELECT * FROM read_parquet('gpu_results/jump_members/{part}.parquet');
CREATE TEMP VIEW jc AS SELECT * FROM read_parquet('gpu_results/jump_counts/{part}.parquet');
CREATE TEMP VIEW ff AS SELECT * FROM read_parquet('frame/part_{number}.parquet');
CREATE TEMP VIEW orig AS
SELECT z.jump_id, z.market,z.width,z.rule,z.t_pre,z.t_close,z.y_pre AS p,z.p_close AS j,z.outcome AS y,z.threshold_pp,
       f.category,f.pre_price AS earlier_price,previous.jump_id AS pre_jump_id,
       CASE z.rule WHEN 'exact' THEN a.unrestricted_exact_flag ELSE a.unrestricted_inclusive_flag END AS pre_flag,
       CASE z.rule WHEN 'exact' THEN b.unrestricted_exact_flag ELSE b.unrestricted_inclusive_flag END AS close_flag
FROM result z JOIN ff f ON (f.market,f.t_close)=(z.market,z.t_pre)
LEFT JOIN af a ON (a.market,a.t_close)=(z.market,z.t_pre)
LEFT JOIN af b ON (b.market,b.t_close)=(z.market,z.t_close)
LEFT JOIN j previous ON (previous.market,previous.t_close)=(z.market,z.t_pre);

CREATE TEMP TABLE pre_targets AS SELECT DISTINCT market,width,t_pre FROM orig WHERE pre_flag;
CREATE TEMP TABLE pre_rows AS
SELECT t.*, a.t_pre,
       coalesce(m.unrestricted_exact_flag,false) AS ex,
       coalesce(m.unrestricted_inclusive_flag,false) AS inc
FROM tape t JOIN pre_targets a ON (a.market,a.width,a.t_pre)=(t.market,t.width,t.sc)
LEFT JOIN am m ON (m.market,m.width,m.t_close,m.block_number,m.log_index)=(t.market,t.width,t.sc,t.block_number,t.log_index);

CREATE TEMP TABLE pre_prices AS
SELECT market,width,t_pre,rule,count(*) AS original_rows,count_if(rem) AS removed_rows,
       coalesce(sum(q*usd ORDER BY ts,ordinal)/nullif(sum(usd ORDER BY ts,ordinal),0),arg_max(q,(ts,ordinal))) AS original_price,
       coalesce(sum(q*usd ORDER BY ts,ordinal) FILTER (WHERE NOT rem)/nullif(sum(usd ORDER BY ts,ordinal) FILTER (WHERE NOT rem),0),
                arg_max(q,(ts,ordinal)) FILTER (WHERE NOT rem)) AS r,
       min(q)=max(q) AS constant_price
FROM pre_rows CROSS JOIN LATERAL (VALUES ('exact',ex),('tol1pct',inc)) v(rule,rem)
GROUP BY market,width,t_pre,rule;

CREATE TEMP TABLE timing_keys AS
SELECT m.market,m.block_number,m.log_index,m.ts,m.jump_id,j.t_close AS anchor_close,v.rule,v.early
FROM jm m JOIN j ON m.jump_id::VARCHAR=j.jump_id AND m.market=j.market
CROSS JOIN LATERAL (VALUES ('exact',exact_primary,exact_closed_by_end),('tol1pct',inclusive_primary,inclusive_closed_by_end)) v(rule,ok,early)
WHERE ok;
CREATE TEMP TABLE timing_union AS
SELECT market,jump_id,rule,max(ts) AS last_ts,bool_or(early) AS has_early FROM timing_keys GROUP BY ALL;
CREATE TEMP TABLE timing_bounds AS
SELECT k.market,a.t_close AS endpoint,k.rule,
       min(least(u.last_ts,CASE WHEN k.early THEN k.anchor_close-1 ELSE u.last_ts END)) AS upper_bound
FROM timing_keys k JOIN timing_union u USING(market,jump_id,rule)
JOIN am a USING(market,block_number,log_index) WHERE a.anchorable GROUP BY ALL;
CREATE TEMP TABLE timing_count AS
SELECT jump_id,'exact' AS rule,exact_cycles_self+exact_cycles_ABA+exact_cycles_split3+exact_cycles_ordered_triangle AS n FROM jc
UNION ALL
SELECT jump_id,'tol1pct',inclusive_cycles_self+inclusive_cycles_ABA+inclusive_cycles_split3+inclusive_cycles_ordered_triangle FROM jc;
CREATE TEMP TABLE self_slots AS
SELECT DISTINCT market,(ts::BIGINT//width+1)*width AS t_close
FROM read_parquet('inputs/{part}.parquet') WHERE src=dst AND anchorable AND kind IN (0,1,2,3);

CREATE TEMP TABLE endpoint_result AS
WITH linked AS (
    SELECT e.*,a.original_rows,a.removed_rows,a.original_price,a.constant_price,
      CASE WHEN a.constant_price AND a.r IS NOT NULL THEN e.p ELSE a.r END AS r,
      CASE WHEN pre_flag IS NULL OR close_flag IS NULL THEN 'unknown'
           WHEN pre_flag AND close_flag THEN 'both' WHEN pre_flag THEN 'preceding_only'
           WHEN close_flag THEN 'jump_only' ELSE 'neither' END AS endpoint_group,
      least(b.upper_bound,CASE WHEN s.market IS NOT NULL OR u.has_early THEN e.t_pre-1 END) AS latest_possible,
      CASE WHEN c.n=1 THEN u.last_ts WHEN u.has_early=false THEN e.t_pre ELSE e.t_pre-e.width END AS earliest_possible,
      CASE WHEN close_flag AND z.has_early THEN 'during_jump'
           WHEN close_flag AND z.has_early=false THEN 'after_jump'
           WHEN close_flag THEN 'unresolved' END AS closing_timing
    FROM orig e LEFT JOIN pre_prices a ON e.pre_flag AND (a.market,a.width,a.t_pre,a.rule)=(e.market,e.width,e.t_pre,e.rule)
    LEFT JOIN self_slots s ON (s.market,s.t_close)=(e.market,e.t_pre)
    LEFT JOIN timing_bounds b ON (b.market,b.endpoint,b.rule)=(e.market,e.t_pre,e.rule)
    LEFT JOIN timing_union u ON (u.jump_id::VARCHAR,u.rule)=(e.pre_jump_id,e.rule)
    LEFT JOIN timing_count c ON (c.jump_id::VARCHAR,c.rule)=(e.pre_jump_id,e.rule)
    LEFT JOIN timing_union z ON (z.jump_id::VARCHAR,z.rule)=(e.jump_id,e.rule)
)
SELECT *,CASE WHEN NOT coalesce(pre_flag,false) THEN NULL
              WHEN latest_possible<t_close-width THEN 'before_jump'
              WHEN earliest_possible>=t_close THEN 'after_jump'
              WHEN earliest_possible>=t_close-width AND latest_possible<t_close THEN 'during_jump'
              WHEN latest_possible<t_close THEN 'before_or_during'
              WHEN earliest_possible>=t_close-width THEN 'during_or_after'
              ELSE 'unresolved' END AS preceding_timing
FROM linked;
