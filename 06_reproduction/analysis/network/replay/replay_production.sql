-- Production replay of one market bucket (W3). Driver: replay_production.py, which defines the views
-- tape_src, jumps_src, members_src (replay/inputs.py) and substitutes {buckets} and {bucket}.
-- Same method as replay_reference.py; only touched slots are recomputed, every other slot keeps its
-- baseline price. All statements are set-based: no per-jump loop.

-- 1. Jumps of the bucket under both rules. Every jump appears, members or not.
CREATE OR REPLACE TEMP TABLE j AS
SELECT *, t_close - width AS t_open FROM jumps_src WHERE market % {buckets} = {bucket};
CREATE OR REPLACE TEMP TABLE jr AS
SELECT j.*, r.rule FROM j CROSS JOIN (VALUES ('exact'), ('tol1pct')) r(rule);

-- 2. Pricing tape of the bucket's markets (usable paper rows, duplicates kept) on each jump width.
CREATE OR REPLACE TEMP TABLE tape AS
SELECT t.market, t.ts, t.ordinal, t.block_number, t.log_index, t.q, t.usd, w.width,
       (t.ts // w.width + 1) * w.width AS sc
FROM tape_src t JOIN (SELECT DISTINCT market, width FROM j) w USING (market)
WHERE t.usable AND t.market % {buckets} = {bucket};

-- 3. Baseline slots: price = sum(q * usd) / sum(usd), or the last q by (ts, ordinal) with no dollars.
CREATE OR REPLACE TEMP TABLE slots AS
SELECT market, width, sc, count(*) AS n,
       coalesce(sum(q * usd ORDER BY ts,ordinal) / nullif(sum(usd ORDER BY ts,ordinal), 0), arg_max(q, struct_pack(ts := ts, ordinal := ordinal))) AS price
FROM tape GROUP BY ALL;

-- 4. Zero-removal baseline of each jump: latest occupied slot closing at or before the jump slot opens.
CREATE OR REPLACE TEMP TABLE base AS
SELECT j.jump_id, p.sc AS t_pre_base, p.price AS y_pre_base, s.price AS p_close_base, s.n AS jump_rows_base
FROM j ASOF LEFT JOIN slots p ON p.market = j.market AND p.width = j.width AND j.t_open >= p.sc
LEFT JOIN slots s ON s.market = j.market AND s.width = j.width AND s.sc = j.t_close;

-- 5. Removal keys per (jump, rule): tol1pct = its own members plus every exact member (STATUS Codex 39).
CREATE OR REPLACE TEMP TABLE mem AS
SELECT DISTINCT m.jump_id, x.rule, m.block_number, m.log_index
FROM members_src m JOIN (VALUES ('exact', 'exact'), ('exact', 'tol1pct'), ('tol1pct', 'tol1pct')) x(source, rule)
  ON m.rule = x.source
WHERE m.jump_id IN (SELECT jump_id FROM j);

-- 6. Removed paper rows: every ordinal of a member key in the jump's market, nothing else.
CREATE OR REPLACE TEMP TABLE removed AS
SELECT jr.jump_id, jr.rule, t.market, t.width, t.sc, t.block_number, t.log_index
FROM mem JOIN jr USING (jump_id, rule)
JOIN tape t ON t.market = jr.market AND t.width = jr.width
           AND t.block_number = mem.block_number AND t.log_index = mem.log_index;
-- 7. A previous occupied slot needs a fallback only if every one of its paper rows was removed.
CREATE OR REPLACE TEMP TABLE changed AS
SELECT r.jump_id, r.rule, r.sc, count(*) AS removed_rows FROM removed r JOIN j USING(jump_id)
WHERE r.sc<=j.t_close GROUP BY ALL;
CREATE OR REPLACE TEMP TABLE need AS
SELECT jr.jump_id,jr.rule,jr.market,jr.width,b.t_pre_base
FROM jr JOIN base b USING(jump_id)
JOIN slots s ON s.market=jr.market AND s.width=jr.width AND s.sc=b.t_pre_base
JOIN changed c ON c.jump_id=jr.jump_id AND c.rule=jr.rule AND c.sc=s.sc AND c.removed_rows=s.n;
CREATE OR REPLACE TEMP TABLE walk AS
SELECT d.jump_id,d.rule,max(s.sc) AS t_pre_walk
FROM need d JOIN slots s ON s.market=d.market AND s.width=d.width AND s.sc<d.t_pre_base
LEFT JOIN changed c ON c.jump_id=d.jump_id AND c.rule=d.rule AND c.sc=s.sc
WHERE coalesce(c.removed_rows,0)<s.n GROUP BY ALL;

-- 8. Of the lifetime removal set, only two surviving price slots can affect this replay.
CREATE OR REPLACE TEMP TABLE targets AS
SELECT jr.*,b.* EXCLUDE(jump_id),CASE WHEN d.jump_id IS NULL THEN b.t_pre_base ELSE w.t_pre_walk END AS t_pre_cf
FROM jr JOIN base b USING(jump_id) LEFT JOIN need d USING(jump_id,rule) LEFT JOIN walk w USING(jump_id,rule);
CREATE OR REPLACE TEMP TABLE touched AS
SELECT a.jump_id,a.rule,a.market,a.width,c.sc FROM targets a JOIN changed c USING(jump_id,rule)
WHERE c.sc=a.t_close OR c.sc=a.t_pre_cf;
CREATE OR REPLACE TEMP TABLE kept AS
SELECT a.jump_id,a.rule,a.sc,t.ts,t.ordinal,t.q,t.usd FROM touched a
JOIN tape t ON t.market=a.market AND t.width=a.width AND t.sc=a.sc
ANTI JOIN removed r ON r.jump_id=a.jump_id AND r.rule=a.rule
                    AND r.block_number=t.block_number AND r.log_index=t.log_index;
CREATE OR REPLACE TEMP TABLE cf_slots AS
SELECT a.jump_id,a.rule,a.sc,count(k.ts) AS n,
       coalesce(sum(k.q*k.usd ORDER BY k.ts,k.ordinal)/nullif(sum(k.usd ORDER BY k.ts,k.ordinal),0),
                arg_max(k.q,struct_pack(ts:=k.ts,ordinal:=k.ordinal))) AS price
FROM touched a LEFT JOIN kept k USING(jump_id,rule,sc) GROUP BY ALL;

-- 9. Use the baseline value only for a slot whose set of paper ordinals is unchanged.
CREATE OR REPLACE TEMP TABLE cf_pre AS
SELECT a.*,cj.sc IS NULL AND cp.sc IS NULL AND a.t_pre_cf IS NOT DISTINCT FROM a.t_pre_base AS no_effect,
       CASE WHEN cj.sc IS NULL THEN a.p_close_base ELSE cj.price END AS p_close_cf,
       CASE WHEN cp.sc IS NULL THEN s.price ELSE cp.price END AS y_pre_cf,
       coalesce(cj.n,a.jump_rows_base) AS jump_rows_cf,
       CASE WHEN outcome IS NULL OR outcome NOT IN (0,1) THEN 'outcome_not_settled'
            WHEN NOT coalesce(t_pre_base=t_pre AND abs(y_pre_base-y_pre)<=1e-12
                              AND abs(p_close_base-p_close)<=1e-12,false) THEN 'baseline_mismatch' END AS unscorable_reason
FROM targets a LEFT JOIN cf_slots cj ON cj.jump_id=a.jump_id AND cj.rule=a.rule AND cj.sc=a.t_close
LEFT JOIN cf_slots cp ON cp.jump_id=a.jump_id AND cp.rule=a.rule AND cp.sc=a.t_pre_cf
LEFT JOIN slots s ON s.market=a.market AND s.width=a.width AND s.sc=a.t_pre_cf;

-- 10. Removal counts per (jump, rule).
CREATE OR REPLACE TEMP TABLE keys AS SELECT jump_id, rule, count(*) AS n FROM mem GROUP BY ALL;
CREATE OR REPLACE TEMP TABLE counts AS
SELECT jr.jump_id, jr.rule, count(r.sc) AS n_removed_rows, count(*) FILTER(WHERE r.sc = jr.t_close) AS n_removed_jump_slot,
       count(*) FILTER(WHERE r.sc = b.t_pre_base) AS n_removed_pre_slot
FROM jr JOIN base b USING (jump_id)
LEFT JOIN removed r ON r.jump_id = jr.jump_id AND r.rule = jr.rule GROUP BY jr.jump_id, jr.rule;

-- 11. Status (paper test |p - y| >= threshold/100 - 1e-6) and Brier against the original settlement.
CREATE OR REPLACE TEMP TABLE result AS
SELECT c.jump_id, c.rule, market, width, t_close, threshold_pp, outcome,
       CASE WHEN unscorable_reason IS NOT NULL THEN 'unscorable'
            WHEN p_close_cf IS NULL THEN 'jump_slot_emptied'
            WHEN t_pre_cf IS NULL THEN 'no_earlier_surviving_price'
            WHEN abs(p_close_cf - y_pre_cf) < threshold_pp / 100.0 - 1e-6 THEN 'disappears_threshold'
            WHEN (p_close_cf - y_pre_cf > 0) = (p_close - y_pre > 0) THEN 'survives'
            ELSE 'reverses' END AS status,
       unscorable_reason,
       CASE WHEN unscorable_reason IS NULL THEN no_effect END AS no_effect,
       CASE WHEN unscorable_reason IS NULL THEN coalesce(t_pre_cf <> t_pre_base, false) END AS fallback,
       coalesce(k.n, 0) AS n_member_keys, n_removed_rows, n_removed_jump_slot, n_removed_pre_slot,
       t_pre, y_pre, p_close, t_pre_base, y_pre_base, p_close_base,
       CASE WHEN unscorable_reason IS NULL THEN t_pre_cf END AS t_pre_cf,
       CASE WHEN unscorable_reason IS NULL THEN y_pre_cf END AS y_pre_cf,
       CASE WHEN unscorable_reason IS NULL THEN p_close_cf END AS p_close_cf,
       CASE WHEN unscorable_reason IS NULL THEN jump_rows_cf END AS jump_rows_cf,
       CASE WHEN outcome IN (0, 1) THEN (y_pre - outcome) ^ 2 END AS brier_pre,
       CASE WHEN outcome IN (0, 1) THEN (p_close - outcome) ^ 2 END AS brier_jump,
       CASE WHEN unscorable_reason IS NULL THEN (y_pre_cf - outcome) ^ 2 END AS brier_pre_cf,
       CASE WHEN unscorable_reason IS NULL THEN (p_close_cf - outcome) ^ 2 END AS brier_jump_cf
FROM cf_pre c JOIN counts n ON n.jump_id = c.jump_id AND n.rule = c.rule
LEFT JOIN keys k ON k.jump_id = c.jump_id AND k.rule = c.rule;
