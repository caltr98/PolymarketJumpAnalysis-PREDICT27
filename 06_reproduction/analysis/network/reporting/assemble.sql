CREATE TEMP TABLE market_coverage AS
WITH census AS (
    SELECT c.*, CASE WHEN duration IN (5,15) THEN '5/15-min crypto'
          WHEN cat='crypto' THEN 'Crypto (excl. 5/15 min)'
          WHEN cat IN ('sports','esports') THEN 'Sports & esports'
          ELSE 'Non-sports, non-crypto' END AS category
    FROM coverage c
), jumps_per_market AS (
    SELECT market, count(*) AS baseline_jumps FROM baseline GROUP BY market
), observed AS (
    SELECT c.*,coalesce(j.baseline_jumps,0) AS baseline_jumps,h.* EXCLUDE(market),
        h.matched_economic_legs-h.recovered_after_cutoff AS matched_through_archive,
        h.market IS NOT NULL AND h.pricing_rows=c.paper_trade_rows AS pricing_reconciled,
        h.market IS NOT NULL AND coalesce(c.canonical_early_keys,c.raw_legs_through_archive)=h.matched_economic_legs-h.recovered_after_cutoff AS archive_legs_reconciled,
        h.market IS NOT NULL AND coalesce(c.canonical_late_keys,c.raw_legs_after_archive)=h.recovered_after_cutoff AS later_legs_reconciled
    FROM census c LEFT JOIN jumps_per_market j USING(market) LEFT JOIN health h USING(market)
)
SELECT *, CASE WHEN baseline_jumps=0 THEN 'zero_paper_jumps'
               WHEN matched_economic_legs IS NULL THEN 'missing_extraction'
               WHEN NOT pricing_reconciled THEN 'pricing_rows_unreconciled'
               WHEN recovery_catalog_agrees=false THEN 'raw_catalog_unreconciled'
               WHEN ambiguity_count>0 OR coalesce(quarantine_keys,0)>0 THEN 'ambiguous_execution'
               WHEN NOT archive_legs_reconciled THEN 'archive_legs_unreconciled'
               WHEN NOT later_legs_reconciled THEN 'later_legs_unreconciled'
               ELSE 'complete_observed_history' END AS history_status
FROM observed;

CREATE TEMP TABLE jump_replay AS
SELECT b.category,b.rule AS paper_jump_rule,b.condition_id,c.history_status,
       r.* EXCLUDE(jump_id), b.jump_id,
       coalesce(t.n_early_member_keys,0) AS n_early_member_keys,
       r.n_member_keys>0 AS contains_pattern,
       coalesce(t.n_early_member_keys,0)>0 AS has_pattern_closed_by_jump,
       r.n_member_keys>0 AND coalesce(t.n_early_member_keys,0)=0 AS all_witnesses_close_later,
       CASE WHEN r.n_member_keys>0 THEN 'witness_observed'
            WHEN c.history_status='complete_observed_history' THEN 'no_qualifying_return'
            ELSE 'indeterminate' END AS lifetime_pattern_class,
       CASE WHEN c.history_status='complete_observed_history' THEN r.status ELSE 'indeterminate' END AS lifetime_replay_status,
       r.brier_jump-r.brier_pre AS original_change,
       r.brier_jump_cf-r.brier_pre_cf AS replay_change
FROM replay r JOIN baseline b ON r.jump_id::BIGINT=b.jump_id JOIN market_coverage c ON c.market=b.market
LEFT JOIN timing t ON r.jump_id::BIGINT=t.jump_id::BIGINT AND t.rule=r.rule;

CREATE TEMP VIEW scopes AS
SELECT e.*, s.scope FROM jump_replay e
CROSS JOIN (VALUES('observed_executions'),('complete_observed_history')) s(scope)
WHERE s.scope='observed_executions' OR e.history_status='complete_observed_history';

CREATE TEMP VIEW status_summary AS
SELECT scope,rule,coalesce(category,'All') AS category,count(*) AS baseline_jumps,
       count(*) FILTER(WHERE contains_pattern) AS contain_pattern,
       count(*) FILTER(WHERE lifetime_pattern_class='no_qualifying_return') AS verified_no_pattern,
       count(*) FILTER(WHERE lifetime_pattern_class='indeterminate') AS indeterminate_pattern,
       count(*) FILTER(WHERE lifetime_replay_status='indeterminate') AS indeterminate_lifetime_replay,
       count(*) FILTER(WHERE has_pattern_closed_by_jump) AS contain_pattern_closed_by_jump,
       count(*) FILTER(WHERE all_witnesses_close_later) AS contain_only_later_closures,
       count(*) FILTER(WHERE status='survives') AS survive_original_direction,
       count(*) FILTER(WHERE status='disappears_threshold') AS below_threshold,
       count(*) FILTER(WHERE status='jump_slot_emptied') AS jump_slot_emptied,
       count(*) FILTER(WHERE status='no_earlier_surviving_price') AS no_comparison_price,
       count(*) FILTER(WHERE status='reverses') AS reverse_direction,
       count(*) FILTER(WHERE status='unscorable') AS unscorable,
       count(*) FILTER(WHERE status IN ('disappears_threshold','jump_slot_emptied')) AS vanished,
       count(*) FILTER(WHERE fallback) AS used_earlier_price
FROM scopes GROUP BY GROUPING SETS ((scope,rule,category),(scope,rule));

CREATE TEMP VIEW brier_summary AS
WITH compare AS (
    SELECT s.*,p.subset FROM scopes s CROSS JOIN (VALUES('all_jumps'),('contains_pattern')) p(subset)
    WHERE p.subset='all_jumps' OR s.contains_pattern
), paired AS (
    SELECT *,original_change IS NOT NULL AND replay_change IS NOT NULL AS both_prices FROM compare
)
SELECT scope,rule,subset,coalesce(category,'All') AS category,count(*) AS baseline_jumps,
       count(original_change) AS original_n, count(*) FILTER(WHERE original_change<0) AS original_improved_all,
       avg(original_change) AS original_mean_change_all,
       count(*) FILTER(WHERE both_prices) AS paired_n, count(*) FILTER(WHERE NOT both_prices) AS no_price_pair,
       count(*) FILTER(WHERE both_prices AND original_change<0) AS original_improved_paired,
       count(*) FILTER(WHERE both_prices AND replay_change<0) AS replay_improved_paired,
       100.0*avg((original_change<0)::INT) FILTER(WHERE both_prices) AS original_improved_pct_paired,
       100.0*avg((replay_change<0)::INT) FILTER(WHERE both_prices) AS replay_improved_pct_paired,
       avg(original_change) FILTER(WHERE both_prices) AS original_mean_change_paired,
       avg(replay_change) FILTER(WHERE both_prices) AS replay_mean_change_paired,
       avg(replay_change-original_change) FILTER(WHERE both_prices) AS mean_paired_difference
FROM paired GROUP BY GROUPING SETS ((scope,rule,subset,category),(scope,rule,subset));

CREATE TEMP VIEW market_linked_jumps AS
SELECT market,
       count(*) FILTER(WHERE rule='exact' AND contains_pattern) AS exact_linked_jumps,
       count(*) FILTER(WHERE rule='tol1pct' AND contains_pattern) AS inclusive_linked_jumps,
       count(*) FILTER(WHERE rule='exact' AND status IN ('jump_slot_emptied','disappears_threshold')) AS exact_vanished_jumps,
       count(*) FILTER(WHERE rule='tol1pct' AND status IN ('jump_slot_emptied','disappears_threshold')) AS inclusive_vanished_jumps
FROM jump_replay GROUP BY market;

CREATE TEMP VIEW market_delivery AS
SELECT m.*,coalesce(p.exact_linked_jumps,0) AS exact_linked_jumps,
       coalesce(p.inclusive_linked_jumps,0) AS inclusive_linked_jumps,
       coalesce(p.exact_vanished_jumps,0) AS exact_vanished_jumps,coalesce(p.inclusive_vanished_jumps,0) AS inclusive_vanished_jumps
FROM market_coverage m LEFT JOIN market_linked_jumps p USING(market);

CREATE TEMP VIEW market_occurrence AS
WITH census AS (
    SELECT coalesce(category,'All') AS category,count(*) AS paper_markets,count(*) FILTER(WHERE baseline_jumps=0) AS zero_jump_markets
    FROM market_coverage GROUP BY GROUPING SETS ((category),())
), linked AS (
    SELECT scope,rule,coalesce(category,'All') AS category,count(DISTINCT market) AS jump_markets,
           count(DISTINCT market) FILTER(WHERE contains_pattern) AS markets_with_linked_jump,
           count(DISTINCT market) FILTER(WHERE status IN ('jump_slot_emptied','disappears_threshold')) AS markets_with_vanished_jump
    FROM scopes GROUP BY GROUPING SETS ((scope,rule,category),(scope,rule))
)
SELECT scope,rule,category,paper_markets,zero_jump_markets,jump_markets,markets_with_linked_jump,markets_with_vanished_jump
FROM linked JOIN census USING(category);
