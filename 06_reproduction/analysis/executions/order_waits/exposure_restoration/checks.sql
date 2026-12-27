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
COPY (SELECT count(*) n,count(distinct market) markets,count_if(ix AND NOT gx) impossible,count_if("external"=0 AND NOT gx) inconsistent,count_if(residual>"external" OR shares>orderq OR independent>middle OR elapsed<0) invalid,count_if(dp=-2147483648) no_prior,count_if(dlast=-2147483648) no_last,count_if(flags&16>0) same_tx,count_if(distance>0 AND independent=0) bad_range,count_if(exact_orig) exacts,count_if(volume=0) no_volume FROM r) TO 'checks.csv' (HEADER);
