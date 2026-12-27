-- Independent reconstruction of the common-pair estimand for prior two-sided activity.
CREATE TEMP TABLE differences AS
WITH slot AS (
  SELECT market,ending,avg((pre>=1)::int) FILTER(circ=1)*100 AS circular,
         avg((pre>=1)::int) FILTER(circ=0)*100 AS other
  FROM 'comparison/rows/*.parquet' GROUP BY 1,2
)
SELECT p.market,j.circular jc,j.other jn,c.circular cc,c.other cn,
       j.circular-j.other AS jump_gap,c.circular-c.other AS control_gap,
       (j.circular-j.other)-(c.circular-c.other) AS delta
FROM 'comparison/pairs.parquet' p
LEFT JOIN slot j ON p.market=j.market AND p.t_close=j.ending
LEFT JOIN slot c ON p.market=c.market AND p.t_control=c.ending;
COPY (WITH x AS (
  SELECT count(*) n,count(jump_gap) j,count(control_gap) c,count(delta) pairs,avg(jump_gap) j_gap,avg(control_gap) c_gap,avg(delta) d,
         avg(jc) FILTER(delta IS NOT NULL) jc,avg(jn) FILTER(delta IS NOT NULL) jn,
         avg(cc) FILTER(delta IS NOT NULL) cc,avg(cn) FILTER(delta IS NOT NULL) cn
  FROM differences
), clusters AS (
  SELECT market,sum(delta-x.d) residual FROM differences, x WHERE delta IS NOT NULL GROUP BY 1
), se AS (
  SELECT count(*) markets,sqrt(sum(residual*residual)*count(*)/(count(*)-1)) sigma FROM clusters
)
SELECT x.*,markets,d-1.96*sigma/pairs low,d+1.96*sigma/pairs high FROM x,se)
TO 'comparison/qa/independent.csv' (HEADER);
