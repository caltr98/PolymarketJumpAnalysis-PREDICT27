-- Input: table base(market, category, ord, ts, maker, taker, shares, usd, maker_up, circular, exact, jump_slot).
-- ord = block number * 1,000,000 + log index. "Up" means gaining exposure to the first token.

-- Each trade seen from both wallets. passive = this wallet supplied the liquidity.
CREATE TEMP TABLE roles AS
SELECT *, passive AND row_number() OVER (PARTITION BY market, wallet, other, passive, up ORDER BY ord) = 1 AS new_other
FROM (SELECT market, ord, maker AS wallet, taker AS other, true AS passive, maker_up AS up, shares FROM base WHERE maker <> taker
      UNION ALL
      SELECT market, ord, taker, maker, false, NOT maker_up, shares FROM base WHERE maker <> taker);

-- Successive trades of the same two wallets, market and size, with the opposite direction. This is the definition of why.py.
CREATE TEMP TABLE reversals AS
SELECT * EXCLUDE (a_up, open_a_up) FROM (
  SELECT *, lag(ord) OVER s AS open_ord, lag(ts) OVER s AS open_ts, lag(maker) OVER s AS open_maker, lag(usd) OVER s AS open_usd, lag(a_up) OVER s AS open_a_up
  FROM (SELECT *, maker_up = (maker < taker) AS a_up FROM base)
  WINDOW s AS (PARTITION BY market, least(maker, taker), greatest(maker, taker), shares ORDER BY ord))
WHERE a_up <> open_a_up;

CREATE TEMP TABLE needed AS
SELECT DISTINCT market, ord FROM (SELECT market, open_ord AS ord FROM reversals UNION ALL SELECT market, ord FROM base WHERE circular);

-- Passive activity in this market before each trade, without the trades between the two wallets.
CREATE TEMP TABLE before AS
SELECT market, ord, wallet, up_all - up_pair AS up_n, down_all - down_pair AS down_n,
       up_others - (up_pair > 0)::INT AS up_wallets, down_others - (down_pair > 0)::INT AS down_wallets
FROM (SELECT market, ord, wallet,
             count(*) FILTER (passive AND up) OVER w AS up_all, count(*) FILTER (passive AND NOT up) OVER w AS down_all,
             count(*) FILTER (new_other AND up) OVER w AS up_others, count(*) FILTER (new_other AND NOT up) OVER w AS down_others,
             count(*) FILTER (passive AND up) OVER p AS up_pair, count(*) FILTER (passive AND NOT up) OVER p AS down_pair
      FROM roles
      WINDOW w AS (PARTITION BY market, wallet ORDER BY ord ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING),
             p AS (PARTITION BY market, wallet, other ORDER BY ord ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING))
SEMI JOIN needed USING (market, ord);

-- Complete history in the market, first per pair, then per wallet.
CREATE TEMP TABLE pairs AS
SELECT market, wallet, other, count(*) FILTER (passive AND up) AS up_n, count(*) FILTER (passive AND NOT up) AS down_n, count(*) AS n,
       count(*) FILTER (passive) AS passive_n, coalesce(sum(shares) FILTER (passive), 0) AS passive_shares, sum(shares) AS shares,
       sum(CASE WHEN up THEN shares ELSE -shares END) AS net
FROM roles GROUP BY ALL;

CREATE TEMP TABLE wallets AS
SELECT market, wallet, sum(up_n) AS up_n, sum(down_n) AS down_n, count(*) FILTER (up_n > 0) AS up_wallets, count(*) FILTER (down_n > 0) AS down_wallets,
       sum(n) AS n, sum(passive_n) AS passive_n, sum(passive_shares) AS passive_shares, sum(shares) AS shares, sum(net) AS net,
       sum(passive_n * passive_n) AS n_squares, sum(passive_shares * passive_shares) AS shares_squares,
       max(passive_n) AS top_n, max(passive_n) FILTER (n_rank = 2) AS second_n,
       max(passive_shares) AS top_shares, max(passive_shares) FILTER (shares_rank = 2) AS second_shares
FROM (SELECT *, row_number() OVER (PARTITION BY market, wallet ORDER BY passive_n DESC) AS n_rank,
             row_number() OVER (PARTITION BY market, wallet ORDER BY passive_shares DESC) AS shares_rank FROM pairs)
GROUP BY ALL;

-- Complete history without the focal pair. Ratios are missing when the wallet has no outside trades of that kind.
CREATE TEMP TABLE overall AS
SELECT market, wallet, p.other, (w.up_n - p.up_n)::INT AS up_n, (w.down_n - p.down_n)::INT AS down_n,
       (w.up_wallets - (p.up_n > 0)::INT)::INT AS up_wallets, (w.down_wallets - (p.down_n > 0)::INT)::INT AS down_wallets,
       ((w.passive_n - p.passive_n) / nullif(w.n - p.n, 0))::FLOAT AS maker_n,
       (CASE WHEN w.n > p.n THEN (w.passive_shares - p.passive_shares) / nullif(w.shares - p.shares, 0) END)::FLOAT AS maker_shares,
       (CASE WHEN p.passive_n = w.top_n THEN w.second_n ELSE w.top_n END / nullif(w.passive_n - p.passive_n, 0))::FLOAT AS top_n,
       (CASE WHEN w.passive_n > p.passive_n THEN CASE WHEN p.passive_shares = w.top_shares THEN w.second_shares ELSE w.top_shares END / nullif(w.passive_shares - p.passive_shares, 0) END)::FLOAT AS top_shares,
       ((w.n_squares - p.passive_n * p.passive_n) / nullif((w.passive_n - p.passive_n)::DOUBLE ^ 2, 0))::FLOAT AS hhi_n,
       (CASE WHEN w.passive_n > p.passive_n THEN (w.shares_squares - p.passive_shares * p.passive_shares) / nullif((w.passive_shares - p.passive_shares) ^ 2, 0) END)::FLOAT AS hhi_shares,
       (CASE WHEN w.n > p.n THEN abs(w.net - p.net) / nullif(w.shares - p.shares, 0) END)::FLOAT AS imbalance
FROM pairs p JOIN wallets w USING (market, wallet);

-- One row per reversal. m_ = maker of the closing trade, t_ = its taker. pre_ = before the opening trade.
CREATE TEMP TABLE reversal_rows AS
SELECT r.market, r.category, r.jump_slot, r.open_ord, r.ord AS close_ord, r.open_ts, r.ts AS close_ts, r.maker, r.taker, r.open_maker = r.maker AS same_maker,
       r.shares, r.usd + r.open_usd AS usd, bm AS m_pre, bt AS t_pre, om AS m, ot AS t
FROM reversals r
JOIN (SELECT market, ord, wallet, {PRE} AS bm FROM before) x ON (x.market, x.ord, x.wallet) = (r.market, r.open_ord, r.maker)
JOIN (SELECT market, ord, wallet, {PRE} AS bt FROM before) y ON (y.market, y.ord, y.wallet) = (r.market, r.open_ord, r.taker)
JOIN (SELECT market, wallet, other, {ALL} AS om FROM overall) u ON (u.market, u.wallet, u.other) = (r.market, r.maker, r.taker)
JOIN (SELECT market, wallet, other, {ALL} AS ot FROM overall) v ON (v.market, v.wallet, v.other) = (r.market, r.taker, r.maker);

-- One row per trade that the paper marks as part of a circular return. pre_ = before that trade.
CREATE TEMP TABLE execution_rows AS
SELECT r.market, r.category, r.jump_slot, r.exact, r.ord, r.ts, r.maker, r.taker, r.shares, r.usd, bm AS m_pre, bt AS t_pre, om AS m, ot AS t
FROM base r
JOIN (SELECT market, ord, wallet, {PRE} AS bm FROM before) x ON (x.market, x.ord, x.wallet) = (r.market, r.ord, r.maker)
JOIN (SELECT market, ord, wallet, {PRE} AS bt FROM before) y ON (y.market, y.ord, y.wallet) = (r.market, r.ord, r.taker)
JOIN (SELECT market, wallet, other, {ALL} AS om FROM overall) u ON (u.market, u.wallet, u.other) = (r.market, r.maker, r.taker)
JOIN (SELECT market, wallet, other, {ALL} AS ot FROM overall) v ON (v.market, v.wallet, v.other) = (r.market, r.taker, r.maker)
WHERE r.circular;
