SELECT
    (SELECT count(*)-count(DISTINCT market) FROM raw) AS duplicate_native_market,
    (SELECT count(*) FROM (SELECT * FROM coverage WHERE baseline_jumps>0) c FULL JOIN raw r USING(market)
     WHERE c.market IS NULL OR r.market IS NULL) AS native_market_mismatch,
    (SELECT count(*) FROM raw WHERE canonical_early_keys>raw_rows OR canonical_late_keys>raw_later_rows
        OR canonical_early_keys+canonical_late_keys<>canonical_keys OR valid_supplement_keys>supplement_keys
        OR verified_self_archive_keys>self_archive_keys) AS inconsistent_native_keys,
    (SELECT count(*) FROM coverage WHERE history_status='complete_observed_history'
        AND (coalesce(recovery_catalog_agrees,false)=false OR matched_economic_legs<>canonical_keys OR quarantine_keys>0
             OR ambiguity_count>0 OR pricing_rows<>paper_trade_rows OR NOT archive_legs_reconciled OR NOT later_legs_reconciled)) AS incomplete_markets_classified_complete,
    (SELECT count(*)-count(DISTINCT market) FROM settled) AS duplicate_settlement,
    (SELECT count(*) FROM jumps j LEFT JOIN settled s USING(market) WHERE s.market IS NULL OR s.outcome IS DISTINCT FROM j.outcome
        OR abs(j.brier_pre-(j.y_pre-s.outcome)^2)>1e-12 OR abs(j.brier_jump-(j.p_close-s.outcome)^2)>1e-12) AS settlement_score_mismatch,
    (SELECT count(*)-count(DISTINCT(jump_id,rule)) FROM singles) AS duplicate_unique_witness,
    (SELECT count(*) FROM singles s JOIN jumps j ON j.jump_id=s.jump_id AND j.rule=s.rule
       WHERE s.elapsed_s IS DISTINCT FROM s.close_ts-s.start_ts OR s.elapsed_s<0 OR s.n_legs NOT BETWEEN 1 AND 3
          OR s.n_legs<>j.n_member_keys OR s.closed_by_jump IS DISTINCT FROM (s.close_ts<j.t_close)) AS invalid_unique_witness,
    (SELECT count(*) FROM singles s,unnest(s.balances) b(w) WHERE
        (s.rule='exact' AND w.residual_native<>0) OR 100::HUGEINT*s.n_legs*abs(w.residual_native)>s.total_executed_native) AS invalid_single_witness_balance,
    (SELECT count(*) FROM singles s FULL JOIN (SELECT jump_id,'exact' AS rule FROM trace WHERE exact_cycles=1
                         UNION ALL SELECT jump_id,'tol1pct' FROM trace WHERE inclusive_cycles=1) t
     USING(jump_id,rule) WHERE s.jump_id IS NULL OR t.jump_id IS NULL) AS missing_unique_witness
