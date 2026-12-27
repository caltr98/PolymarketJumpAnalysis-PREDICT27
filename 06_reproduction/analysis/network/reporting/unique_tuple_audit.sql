CREATE OR REPLACE TEMP TABLE cited AS
WITH legs AS (
    SELECT jump_id,rule,market,t_close,generate_subscripts(executions,1) AS ord,unnest(executions) AS e
    FROM single_tuple_intervals
), flattened AS (
    SELECT jump_id,rule,market,t_close,ord,e.block_number AS block_number,e.log_index AS log_index,
           e.ts cited_ts,e.kind cited_kind,e.shares cited_shares FROM legs
)
SELECT c.*,i.width,f.maker,f.taker,f.d_maker,f.ts AS native_ts,f.kind AS native_kind,f.shares AS native_shares,f.anchor_ok,
       CASE WHEN c.rule='exact' THEN m.exact_primary ELSE m.inclusive_primary END AS primary_member,
       lag(c.block_number) OVER w AS prev_block,lag(c.log_index) OVER w AS prev_log
FROM flattened c JOIN trace_index i USING(jump_id,market,t_close)
LEFT JOIN member_legs f USING(market,block_number,log_index)
LEFT JOIN members m USING(market,jump_id,block_number,log_index)
WINDOW w AS (PARTITION BY c.jump_id,c.rule ORDER BY c.ord);

CREATE OR REPLACE TEMP TABLE native_balances AS
SELECT jump_id,rule,wallet,sum(delta)::HUGEINT AS residual FROM (
    SELECT jump_id,rule,maker AS wallet,d_maker AS delta FROM cited
    UNION ALL SELECT jump_id,rule,taker,-d_maker FROM cited
) deltas GROUP BY ALL;

CREATE OR REPLACE TEMP VIEW recorded AS
SELECT jump_id,rule,w.wallet AS wallet,w.residual_native AS residual
FROM (SELECT jump_id,rule,unnest(balances) AS w FROM single_tuple_intervals);
