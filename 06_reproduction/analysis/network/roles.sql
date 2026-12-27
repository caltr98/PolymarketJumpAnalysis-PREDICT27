CREATE OR REPLACE TEMP VIEW legs AS
SELECT i.*, CASE WHEN maker_is_src THEN src ELSE dst END AS maker_id,
       CASE WHEN maker_is_src THEN dst ELSE src END AS taker_id,
       (i.ts::BIGINT//i.width+1)*i.width AS t_close,
       CASE WHEN j.market IS NOT NULL THEN 'jump_slot'
            WHEN m.market_has_jump THEN 'other_slot_in_jump_market'
            ELSE 'zero_jump_market' END AS location,
       m.category
FROM read_parquet('inputs/{part}.parquet') i
JOIN read_parquet('frame_meta.parquet') m USING(market)
LEFT JOIN read_parquet('jumps_frozen.parquet') j
    ON j.market=i.market AND j.t_close=(i.ts::BIGINT//i.width+1)*i.width;

CREATE OR REPLACE TEMP TABLE pairs AS
SELECT market,maker_id,taker_id,category,location,anchorable,count(*) AS executions,
       sum(amt)::DECIMAL(38,0) AS shares_native,sum(pricing_usd) AS pricing_usd
FROM legs GROUP BY ALL;

CREATE OR REPLACE TEMP TABLE pairs_lifetime AS
SELECT market,maker_id,taker_id,sum(executions) AS n FROM pairs GROUP BY ALL;

COPY (
SELECT p.category,p.location,p.anchorable,
       p.maker_id=p.taker_id AS same_address,
       p.maker_id<>p.taker_id AND e.n>=2 AS repeated_ordered,
       p.maker_id<>p.taker_id AND r.n IS NOT NULL AS reversed_roles,
       sum(p.executions) AS executions,sum(p.shares_native) AS shares_native,sum(p.pricing_usd) AS pricing_usd
FROM pairs p JOIN pairs_lifetime e USING(market,maker_id,taker_id)
LEFT JOIN pairs_lifetime r ON (r.market,r.maker_id,r.taker_id)=(p.market,p.taker_id,p.maker_id)
GROUP BY ALL
) TO 'roles/{part}.parquet' (FORMAT PARQUET,COMPRESSION ZSTD);

COPY (
SELECT l.market,l.category,l.location,l.anchorable,l.ts,l.t_close,l.block_number,l.log_index,
       w.address,l.kind,l.amt AS shares_native,l.pricing_rows,l.pricing_usd
FROM legs l JOIN read_parquet('wallets/{part}.parquet') w ON w.wallet_id=l.maker_id
WHERE l.maker_id=l.taker_id ORDER BY l.market,l.block_number,l.log_index
) TO 'self_matches/{part}.parquet' (FORMAT PARQUET,COMPRESSION ZSTD);
