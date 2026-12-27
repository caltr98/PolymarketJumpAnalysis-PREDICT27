CREATE OR REPLACE TEMP VIEW r AS
SELECT *,case pattern when 4 then 3 else pattern end as legs,
flags&1>0 AS exact_orig,flags&8>0 AS jump,flags&16>0 AS single_tx,flags&128>0 AS intervened,
flags&32>0 AS never_seen, flags&64>0 AS never_exact,individual=0 AS ix,residual=0 AS gx,
individual::HUGEINT*100*(case when pattern=4 then 3 else pattern end)<=shares AS it,
residual::HUGEINT*100*(case when pattern=4 then 3 else pattern end)<=shares AS gt,
case when middle=0 then 'no intervening fills' when independent=0 then 'only participant-linked fills' when distance>0 then 'outside' else 'inside' end AS place,
case when independent=0 then 'no independent fills' when flags&2>0 then 'price reached' else 'not reached' end AS reach,
case when extprior<0 then 'boundary' when extprior=0 then 'zero' else 'positive' end AS prior_activity,
case when extlater<0 then 'boundary' when extlater=0 then 'zero' else 'positive' end AS later_activity
FROM '@root/returns.parquet';
CREATE TEMP VIEW clean AS SELECT r.* FROM r LEFT JOIN 'ambiguous.parquet' USING(market) WHERE NOT coalesce(list_has_any(uncertain,[o1,o2,o3,o4,o5,o6]),false);
COPY (SELECT never_seen,intervened,jump,("external">0) extra,exact_orig,count(*) n,count_if(ix) ix,count_if(gx) gx,count_if(it) it,count_if(gt) gt,count_if(it AND gt) both_ok FROM clean GROUP BY GROUPING SETS ((),(never_seen),(intervened),(jump,"external">0),(exact_orig),(never_seen,exact_orig)) ORDER BY ALL) TO 'outcomes.csv' (HEADER);
COPY (SELECT it,gt,count(*) n,median(elapsed) seconds_open,median(outsideusd) independent_usd,median(extprior) filter(where extprior>=0) preceding_usd,median(abs(dp::bigint)/10000) filter(where dp<>-2147483648) prior_pp,median(abs(dlast::bigint)/10000) filter(where dlast<>-2147483648) last_pp FROM clean GROUP BY GROUPING SETS ((it),(gt))) TO 'medians.csv' (HEADER);
