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
COPY (SELECT place,reach,prior_activity,later_activity,("external">0) AS extra,jump,single_tx,category,pattern,count(*) n, count_if(ix) individual_exact,count_if(gx) group_exact,count_if(it) individual_1pct,count_if(gt) group_1pct,
count_if(it and gt) both_1pct,count_if(it AND NOT gt) individual_only,count_if(gt AND NOT it) group_only,count_if(NOT gt AND NOT it) neither, count_if("external"=0) internal_only,
sum(shares)/1e6 selected_shares,sum(volume) selected_usd,sum(orderq)/1e6 all_fill_shares,sum("external")/1e6 external_shares, sum(outsideusd) independent_usd,sum(independent)/1e6 independent_shares
FROM r GROUP BY GROUPING SETS ((place),(reach),(prior_activity),(later_activity),(place,reach),(prior_activity,reach),(place,jump),(place,single_tx),(reach,"external">0),(place,"external">0),(prior_activity,"external">0),(category,place),(category,reach),(pattern,place),(pattern,reach),(prior_activity,later_activity)) ORDER BY ALL) TO 'context.csv' (HEADER);
