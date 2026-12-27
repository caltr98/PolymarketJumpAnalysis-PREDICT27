-- Classify the paper's occupied slots before reading any wallet flags.
CREATE TEMP MACRO count_band(n) AS
  CASE WHEN n < 4 THEN n ELSE 4 + floor(log2(n))::INTEGER - 2 END;
-- November rerun: wallets are hash(lower(address)); same exclusions (empty and zero address).
CREATE TEMP MACRO valid_wallet(w) AS
  w IS NOT NULL AND w <> hash('') AND w <> hash('0x0000000000000000000000000000000000000000');

CREATE TEMP TABLE slots AS
WITH priced AS (
    SELECT t.market,r.width,r.threshold_pp,(ts // r.width + 1)*r.width AS endpoint,
           ts,ordinal,usd,q,maker_h AS maker,taker_h AS taker
    FROM tape t JOIN rules r USING (market) WHERE usable
)
SELECT market,width,threshold_pp,endpoint,count(*) AS trades,sum(usd) AS usd,
       len(list_distinct(list_concat(list(DISTINCT maker) FILTER (WHERE valid_wallet(maker)),
                                     list(DISTINCT taker) FILTER (WHERE valid_wallet(taker))))) AS wallets,
       coalesce(sum(q*usd)/nullif(sum(usd),0),arg_max(q,struct_pack(t:=ts,o:=ordinal))) AS price
FROM priced GROUP BY market,width,threshold_pp,endpoint;

CREATE TEMP TABLE ordered AS
SELECT s.*,lag(endpoint) OVER times AS preceding,lag(price) OVER times AS pre_price,
       max(endpoint) OVER by_market - min(endpoint) OVER by_market AS span_seconds,
       count_band(trades) AS trades_band,count_band(wallets) AS wallets_band,
       CASE WHEN usd=0 THEN -2147483648 ELSE floor(log2(usd))::INTEGER END AS usd_band
FROM slots s WINDOW by_market AS (PARTITION BY market),times AS (PARTITION BY market ORDER BY endpoint);

