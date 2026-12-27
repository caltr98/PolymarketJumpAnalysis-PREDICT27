CREATE TEMP TABLE candidates AS
SELECT s.*,j.jump_id,
       abs(s.price-s.pre_price) >= s.threshold_pp/100.0 - 0.000001 AS scored_jump,
       CASE WHEN j.jump_id IS NULL AND s.preceding IS NOT NULL
                AND abs(s.price-s.pre_price) < s.threshold_pp/100.0 - 0.000001 THEN s.endpoint END AS control
FROM ordered s LEFT JOIN jumps j ON j.market=s.market AND j.t_close=s.endpoint;

CREATE TEMP TABLE neighbours AS
SELECT *,
                      ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS earlier,
                      ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING) AS later,
   count(control) OVER (PARTITION BY market) AS market_controls
FROM candidates;

CREATE TEMP TABLE choices AS
SELECT *,CASE WHEN earlier IS NULL THEN later WHEN later IS NULL THEN earlier
              WHEN endpoint-earlier<=later-endpoint THEN earlier ELSE later END AS t_control_nearest,
FROM neighbours WHERE jump_id IS NOT NULL;

CREATE TEMP TABLE pair_data AS
WITH matched AS (
    SELECT j.jump_id,j.market,j.category,j.width,j.t_close,j.t_pre,c.t_control_nearest,
           c.trades AS jump_trades,c.wallets AS jump_wallets,c.usd AS jump_usd,
           s.trades AS nearest_trades,s.wallets AS nearest_wallets,s.usd AS nearest_usd,
           c.span_seconds,c.time_caliper_seconds,c.market_controls,
           CASE WHEN c.market_controls=0 THEN 'no_eligible_nonjump_in_market'
                ELSE 'matched' END AS match_status
    FROM jumps j JOIN choices c USING (jump_id)
    LEFT JOIN candidates s ON s.market=j.market AND s.endpoint=c.t_control_nearest AND s.control IS NOT NULL
)
SELECT *,CASE WHEN match_status='matched' THEN t_control_nearest END AS t_control,
         CASE WHEN match_status='matched' THEN nearest_trades END AS control_trades,
         CASE WHEN match_status='matched' THEN nearest_wallets END AS control_wallets,
         CASE WHEN match_status='matched' THEN nearest_usd END AS control_usd
FROM matched ORDER BY jump_id;
