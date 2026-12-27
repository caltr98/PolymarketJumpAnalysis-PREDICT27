WITH legs AS (
    SELECT jump_id,rule,market,t_close, count(*) AS n_legs,
           min(ts) AS start_ts, max(ts) AS close_ts, max(ts)-min(ts) AS elapsed_s,
           max(ts) < t_close AS closed_by_jump,
           list(struct_pack(block_number:=block_number,log_index:=log_index,ts:=ts,kind:=kind,shares:=shares)
                ORDER BY block_number,log_index) AS executions,
           sum(shares)::HUGEINT AS total_executed_native,
           CASE WHEN count_if(kind IN ('M','G'))>0 THEN 'complement'
                WHEN count(DISTINCT kind)=1 THEN 'same_token' ELSE 'mixed_direct' END AS source
    FROM ef_single GROUP BY jump_id,rule,market,t_close
), impacts AS (
    SELECT jump_id,rule,maker AS wallet,d_maker AS residual FROM ef_single
    UNION ALL SELECT jump_id,rule,taker,-d_maker FROM ef_single
), balances AS (
    SELECT jump_id,rule,wallet,sum(residual)::BIGINT AS residual_native
    FROM impacts GROUP BY jump_id,rule,wallet
), wallets AS (
    SELECT jump_id,rule,count(*) AS n_wallets,
           list(struct_pack(wallet:=wallet,residual_native:=residual_native) ORDER BY wallet) AS balances
    FROM balances GROUP BY jump_id,rule
)
SELECT legs.*,wallets.balances,
    CASE WHEN n_legs=1 THEN 'self' WHEN n_legs=2 THEN 'ABA'
         WHEN n_wallets=2 THEN 'split3' ELSE 'triangle' END AS family
FROM legs JOIN wallets USING(jump_id,rule) ORDER BY jump_id,rule
