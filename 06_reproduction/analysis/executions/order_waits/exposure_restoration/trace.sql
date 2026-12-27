WITH fills AS (SELECT f.block_number bl, f.log_index li, lower(f.maker) a,lower(f.taker) b,lower(f.order_hash) h,r.taker_hash k,IF((f.maker_direction='BUY')=(f.nonusdc_side='token1'),1,-1)*f.token_native::bigint AS d FROM (SELECT * FROM '../../../extension/fills_extension.parquet' WHERE market=562793 AND block_number>=94968833) f JOIN '../../../extension/sides.parquet' s USING(block_number,log_index) JOIN '../match_raw.parquet' r ON r.block_number=f.block_number AND r.summary_log=s.summary_log),
selected AS (SELECT * FROM fills WHERE (bl,li) IN ((95264535,608),(95770487,572))),
ids AS (SELECT h AS id FROM selected UNION SELECT k FROM selected),
parties AS (SELECT a w FROM selected UNION SELECT b FROM selected),
all_fills AS (SELECT * FROM fills WHERE h IN (FROM ids) OR k IN (FROM ids)),
pos AS (SELECT w,sum(delta) change FROM (SELECT a w,d delta FROM all_fills UNION ALL SELECT b,-d FROM all_fills) GROUP BY w)
SELECT (SELECT count(*) FROM all_fills) fills,(SELECT sum(abs(d)) FROM all_fills) executed, max(abs(change)) max_delta,abs(sum(change)) group_delta FROM pos SEMI JOIN parties USING(w)
