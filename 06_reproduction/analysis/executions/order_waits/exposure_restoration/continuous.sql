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
COPY (SELECT gt, it, count(*) n, median(elapsed) med_seconds,median(middle/1e6) med_intervening_shares,median(midusd) med_intervening_usd,median(independent/1e6) med_unrelated_shares, median(outsideusd) med_unrelated_usd,
median(outsideusd) FILTER (WHERE outsideusd>0) med_positive_usd,
median(extprior) FILTER(WHERE extprior>=0) med_prior,median(extlater) FILTER(WHERE extlater>=0) med_later,
median(abs(dp::BIGINT)/10000) FILTER(WHERE dp<>-2147483648) prior_abs_pp,avg(dp/10000) FILTER(WHERE dp<>-2147483648) prior_signed_pp,
median(abs(dlast::BIGINT)/10000) FILTER(WHERE dlast<>-2147483648) prior_other_abs_pp, avg(dlast/10000) FILTER(WHERE dlast<>-2147483648) prior_other_signed_pp,
median(distance/10000) FILTER(WHERE distance>0) outside_distance_pp,median(shares/(shares+middle)) volume_share,median(volume/nullif(volume+greatest(midusd,0),0)) dollar_share,
median(individual/1e6) individual_residual,median(residual/1e6) group_residual
FROM r GROUP BY GROUPING SETS ((gt),(it)) ORDER BY ALL) TO 'continuous.csv' (HEADER);
