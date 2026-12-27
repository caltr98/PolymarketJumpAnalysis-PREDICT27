COPY (WITH u AS (SELECT m, (ts//width+1)*width AS ep, usd, IF(yes_token,p,1-p) AS y,circ,exact_flag FROM 'roi.parquet' r JOIN '../../../circular/report_in/frame_meta.parquet' f ON r.m=f.market),
prices AS (SELECT m,ep,sum(usd) AS dollars,sum(usd*y)/sum(usd) AS observed,
sum(usd*y) FILTER(NOT circ)/nullif(sum(usd) FILTER(NOT circ),0) AS ci, sum(usd*y) FILTER(NOT exact_flag)/nullif(sum(usd) FILTER(NOT exact_flag),0) AS ce, bool_or(circ) AS inc,bool_or(exact_flag) AS ex FROM u GROUP BY ALL),
jump AS (SELECT j.*,l.observed AS oldprior,r.observed AS oldprice, l.ci pre1,r.ci now1,l.ce pre2,r.ce now2,r.inc, r.ex
FROM '../../../circular/report_in/jumps_frozen.parquet' j JOIN prices r ON j.market=r.m AND j.t_close=r.ep LEFT JOIN prices l ON j.market=l.m AND j.t_pre=l.ep
WHERE j.t_close-j.width>=1791158401),
cases AS (SELECT *, CASE WHEN t_pre-width<1791158401 OR oldprior IS NULL OR oldprice IS NULL THEN 'incomplete' WHEN abs(oldprior-y_pre)>0.000001 OR abs(oldprice-p_close)>0.000001 THEN 'price_mismatch' WHEN curr IS NULL THEN 'empty_current' WHEN prev IS NULL THEN 'empty_previous' WHEN abs(curr-prev)<threshold_pp/100.0-0.000001 THEN 'disappears' WHEN (curr-prev)*(p_close-y_pre)<0 THEN 'reverses' ELSE 'persists' END status FROM jump, LATERAL (VALUES ('1%',pre1,now1,inc),('exact',pre2,now2,ex)) AS x(criterion,prev,curr,flagged))
SELECT criterion,flagged,status,count(*) AS jumps FROM cases GROUP BY ALL ORDER BY ALL) TO 'jump_check.csv' (HEADER)
