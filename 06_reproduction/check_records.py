"""Cross-check the archived tables against the public intermediate records."""
from pathlib import Path
import csv
import duckdb
root=Path(__file__).resolve().parents[1]
data=root/'02_processed_data'
add=root/'04_additional_analyses'
db=duckdb.connect()
db.execute("SET threads=4;SET memory_limit='8GB';SET enable_progress_bar=false")
def rows(sql):
    return db.execute(sql).fetchall()
def check(label, actual, expected):
    if actual!=expected:raise ValueError((label,actual,expected))
    print(label,actual,flush=True)
def source(name,path):
    db.read_parquet(str(path)).create_view(name)
source("catalog",root/'00_november/markets_final.parquet')
source("records",data/'records/jumps_frozen.parquet')
source("activity",data/'records/activity.parquet')
source("scored",data/'jump_detection/scored_jumps.parquet')
check('catalog',rows('SELECT count(*), count(distinct id),count(verified_outcome) FROM catalog')[0],(6013464,6013464,5779675))
check('verified outcomes',rows("""SELECT count(*) FROM activity a FULL JOIN
  (SELECT id::BIGINT AS market,verified_outcome,category FROM catalog WHERE verified_outcome IN (0,1)) m
   USING(market) WHERE m.verified_outcome IS DISTINCT FROM a.outcome OR a.cat IS DISTINCT FROM m.category""")[0][0],0)
check('traded markets and fills',rows("SELECT count_if(trades>0),sum(trades) FROM activity")[0],(3144890,1354803033))
check('frozen jumps',rows("""SELECT count(*),count(DISTINCT jump_id),count(DISTINCT market),count_if(brier_change<0),
 count_if(t_close-t_pre=width),round(avg(brier_change),6) FROM records""")[0],(2720052,2720052,1367215,2054381,1620685,-0.106687))
check('join scored',rows("""SELECT count(*) FROM records r FULL JOIN scored s USING(market,t_close)
    WHERE r.p_close IS DISTINCT FROM s.p_close OR r.y_pre IS DISTINCT FROM s.y_pre OR r.outcome IS DISTINCT FROM s.outcome""")[0][0],0)
check("scheduled end",rows("""SELECT sign(t_close-epoch(end_date))::INT AS stage,count(*),count_if(brier_change<0)
 FROM records r JOIN catalog m ON r.market=try_cast(m.id as bigint) GROUP BY 1 ORDER BY 1"""),[(-1,1877142,1326860),(0,121621,109052),(1,721289,618469)])
check("politics and elections",rows(r"""SELECT count(*),count_if(brier_change<0)
 FROM records r JOIN catalog m ON r.market=try_cast(m.id as bigint)
 WHERE r.category='Non-sports, non-crypto' AND regexp_matches(lower(m.tags),'(^|[;,|])\s*(politics|elections)\s*([;,|]|$)')""")[0],(102559,62480))
check("short-duration commodities",rows("""SELECT count(*), count(distinct market)
 FROM records r JOIN activity a USING(market) WHERE a.duration IN (5,15) AND a.cat<>'crypto'""")[0],(4932,2961))
check("trade count bands",rows("""WITH groups AS (
 SELECT trades, CASE WHEN duration IN (5,15) THEN 4 WHEN cat IN ('sports','esports') THEN 2
 WHEN cat='crypto' THEN 3 ELSE 1 END g FROM activity WHERE trades>0)
 SELECT coalesce(g,0),quantile_disc(trades,[1.0/3,2.0/3]) FROM groups
 GROUP BY GROUPING SETS ((g),()) ORDER BY 1"""),[(0,[8,82]),(1,[32,189]),(2,[3,19]),(3,[3,45]),(4,[67,425])])
for name,expected in [('circular',(432,397,-1.26,5.32)),('brier',(1800,1800,11.04,39.57))]:
    db.read_csv(str(add/'sensitivity_analysis'/(name+'_grid.csv'))).create_view(name)
    check(name+' grid',rows(f"""SELECT count(*),count_if(gap_points>0),round(min(gap_points),2),round(max(gap_points),2)
    FROM {name} WHERE category='All'""")[0],expected)
check('status quo circular',rows("SELECT count(*),count_if(gap_points>0) FROM circular WHERE category='All' and threshold_shift=0")[0],(72,72))
check("raw movement counts",rows(f"""SELECT sum(jumps),sum(non_jumps) FROM '{add.as_posix()}/ordinary_price_movements/brier_census.csv' WHERE category<>'All'""")[0],(2720052,56944978))
check("matched comparison",rows(f"""WITH s AS (
 SELECT category,slot_seconds,stage,old_price_from_cents,
 sum(wins) FILTER (WHERE kind='jump') AS jwon,sum(moves) FILTER (WHERE kind='jump') AS jn,
 sum(wins) FILTER (WHERE kind='non_jump') AS nwon,sum(moves) FILTER (WHERE kind='non_jump') AS nn
 FROM '{add.as_posix()}/ordinary_price_movements/brier_strata.csv' GROUP BY ALL)
 SELECT sum(jn),sum(nn),round(100*sum(jwon)/sum(jn),2),round(100*sum(jn*nwon/nn)/sum(jn),2)
 FROM s WHERE jn>0""")[0],(2720052,41614597,75.53,50.48))
print("Checks passed")
