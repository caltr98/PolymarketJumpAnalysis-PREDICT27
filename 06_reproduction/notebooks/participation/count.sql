CREATE TEMP TABLE jumps AS
SELECT jump_id, market, category, t_close, width, takers, brier_change,
       p_close, y_pre, CASE WHEN p_close > y_pre THEN 1 ELSE -1 END AS direction
FROM frozen
WHERE t_close-width >= epoch(TIMESTAMP '2026-10-05')
  AND t_close <= epoch(TIMESTAMP '2026-11-28');

CREATE TEMP TABLE wallet_fills AS
WITH widths AS (SELECT DISTINCT market, width FROM jumps),
pricing AS (
    SELECT f.market, w.width, (f.ts//w.width+1)*w.width AS t_close,
           f.taker, f.block_number, f.log_index, f.usd_amount AS dollars,
           CASE WHEN f.nonusdc_side='token1' THEN f.price ELSE 1-f.price END AS q
    FROM fills f JOIN widths w USING (market)
    WHERE f.ts >= epoch(TIMESTAMP '2026-10-05') AND f.ts < epoch(TIMESTAMP '2026-11-28')
      AND f.taker IS NOT NULL AND f.nonusdc_side IN ('token1','token2')
      AND f.price BETWEEN 0 AND 1 AND isfinite(f.usd_amount) AND f.usd_amount >= 0
)
SELECT j.jump_id, p.taker, p.block_number, p.log_index, p.dollars, p.q,
       p.dollars * p.q AS weighted_price,
       p.dollars * j.direction * (p.q - j.y_pre) AS weighted_change
FROM pricing p JOIN jumps j USING (market,width,t_close);

CREATE TEMP TABLE wallets AS
SELECT jump_id, taker, sum(dollars) AS dollars, sum(weighted_price) AS weighted_price,
       fsum(weighted_change) AS net_change, count(*) AS fills
FROM wallet_fills GROUP BY jump_id, taker;

CREATE TEMP TABLE counts AS
WITH totals AS (
    SELECT jump_id, count(*) AS wallet_count, count_if(net_change>0) AS positive_takers,
           sum(dollars) AS dollars, sum(weighted_price) AS weighted_price,
           fsum(net_change) AS net_change, sum(fills) AS fills
    FROM wallets GROUP BY jump_id
), fallback AS (
    SELECT f.jump_id, arg_max(f.q, (f.block_number, f.log_index)) AS last_price,
           arg_max(f.taker, (f.block_number, f.log_index)) AS last_taker
    FROM wallet_fills f JOIN totals t USING (jump_id) WHERE t.dollars=0 GROUP BY f.jump_id
)
SELECT j.*, t.* EXCLUDE (jump_id, positive_takers),
       CASE WHEN t.dollars=0 THEN (last_taker IS NOT NULL AND j.direction*(last_price-y_pre)>0)::INT
            ELSE t.positive_takers END AS positive_takers,
       coalesce(weighted_price/nullif(dollars,0), last_price) AS rebuilt_price,
       coalesce(net_change/nullif(dollars,0), j.direction*(last_price-y_pre)) AS rebuilt_change
FROM jumps j LEFT JOIN totals t USING (jump_id) LEFT JOIN fallback USING (jump_id);
