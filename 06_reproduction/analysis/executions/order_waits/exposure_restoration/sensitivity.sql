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
COPY (WITH u AS (SELECT market,o1,o2,o3,o4,o5,o6,count(*) AS multiplicity, bool_and(ix) AS ix,bool_and(gx) AS gx,bool_and(it) AS ia,bool_or(it) AS io,bool_and(gt) AS ga,bool_or(gt) AS go1, min(individual)=max(individual) AND min(residual)=max(residual) AS agrees FROM r GROUP BY ALL)
SELECT count(*) n,sum(multiplicity) tuples,max(multiplicity) most,count_if(ix) individual_exact,count_if(gx) group_exact,count_if(ia) individual_all,count_if(io) individual_any,count_if(ga) group_all,count_if(go1) group_any,count_if(NOT agrees) inconsistent FROM u) TO 'sensitivity.csv' (HEADER);
