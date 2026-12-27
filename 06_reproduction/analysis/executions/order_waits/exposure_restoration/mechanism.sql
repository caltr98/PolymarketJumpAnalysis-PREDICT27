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
CREATE TEMP VIEW reviewed AS SELECT r.*,coalesce(list_has_any(uncertain,[o1,o2,o3,o4,o5,o6]),false) ambiguous_hash,"external">0 AS extra FROM r LEFT JOIN 'ambiguous.parquet' USING(market);
COPY (select ambiguous_hash,count(*) n,count_if(ix) ix,count_if(gx) gx,count_if(it) it,count_if(gt) gt from reviewed group by all) TO 'coverage.csv' (HEADER);
COPY (select extra,reach,place,prior_activity,pattern,jump,count(*) n,count_if(ix) ix,count_if(gx) gx,count_if(it) it,count_if(gt) gt,count_if(never_seen) outside_history,count_if(intervened) same_order_between,sum(outsideusd) dollars,sum(independent)/1e6 shares_between
FROM reviewed WHERE NOT ambiguous_hash GROUP BY GROUPING SETS ((),(extra),(reach),(place),(prior_activity),(jump),(extra,reach),(extra,place),(extra,prior_activity),(extra,pattern,reach),(extra,reach,prior_activity),(extra,reach,jump),(extra,reach,place),(extra,reach,pattern,jump)) ORDER BY ALL) TO 'mechanism.csv' (HEADER);
