"""Report 27 settings with market-clustered intervals and audit the published rule."""
import csv
from pathlib import Path
from prepare import connection

folder = Path("04_additional_analyses/width_sensitivity")
processed = Path("02_processed_data")
db = connection()
assert len(list(folder.glob("part_*.parquet")))==64
db.execute(f"""CREATE VIEW movements AS SELECT * FROM '{folder}/part_*.parquet'""")
db.execute("""CREATE VIEW standard AS SELECT * FROM movements
    WHERE width=CASE duration WHEN 0 THEN 1800 WHEN 5 THEN 5 ELSE 60 END AND
          magnitude>=CASE duration WHEN 0 THEN 0.17 WHEN 5 THEN 0.16 ELSE 0.19 END-1e-6""")
db.execute("""CREATE TEMP TABLE rules AS SELECT duration,threshold FROM
    (VALUES (0,12),(0,17),(0,22),(5,11),(5,16),(5,21),(15,14),(15,19),(15,24)) r(duration,threshold)""")

def estimate(expression, label, condition):
    # A cluster contributes its centered total. The variance uses G/(G-1).
    return f"""WITH per_market AS (
        SELECT duration,width,threshold,market,count(*) AS n,sum({expression}) AS total
        FROM movements JOIN rules USING (duration)
        WHERE magnitude>=threshold/100.0-1e-6 AND {condition} GROUP BY ALL
    ), centered AS (
        SELECT *,sum(total) OVER w / sum(n) OVER w AS mu FROM per_market
        WINDOW w AS (PARTITION BY duration,width,threshold)
    ), stats AS (
        SELECT duration,width,threshold,count(*) AS g,sum(n)::BIGINT AS obs,any_value(mu) AS estimate,
            sum((total-n*mu)^2) AS ss FROM centered GROUP BY ALL
    )
    SELECT duration,width,threshold,obs AS n_{label},g AS markets_{label},estimate AS {label},
           CASE WHEN g>1 THEN 1.959963984540054*sqrt(ss*g/(g-1))/obs END AS margin_{label} FROM stats"""

panels = [('100.0*(delta<0)::INT','improved_pct','TRUE'),('delta','brier_change','TRUE'),
          ('gain','first_cents','adjacent AND gain IS NOT NULL'),
          ('next_gain','next_cents','adjacent AND next_gain IS NOT NULL')]
for expr,label,condition in panels:
    db.execute(f"CREATE TEMP TABLE t_{label} AS "+estimate(expr,label,condition))
joins=" LEFT JOIN ".join(["t_improved_pct"] + [f"t_{label} USING (duration,width,threshold)" for _,label,_ in panels[1:]])
db.execute(f"""CREATE TEMP TABLE estimates AS SELECT * REPLACE (coalesce(n_next_cents,0) AS n_next_cents,
    coalesce(markets_next_cents,0) AS markets_next_cents) FROM {joins}""")
assert db.sql("SELECT count(*) FROM estimates").fetchone()[0]==27
print("Small next-slot samples",db.sql("SELECT duration,width,threshold,n_next_cents,markets_next_cents FROM estimates WHERE markets_next_cents<2").fetchall())
db.execute(f"COPY (SELECT * FROM estimates ORDER BY duration,width,threshold) TO '{folder}/widths.csv' (HEADER)")
counts=db.execute("""SELECT count(*),count_if(delta<0),count_if(adjacent),avg(delta),count(gain) FILTER (adjacent),
    avg(gain) FILTER (adjacent),count(next_gain) FILTER (adjacent),avg(next_gain) FILTER (adjacent) FROM standard""").fetchone()
print("Standard rule",counts,flush=True)
frozen = processed/'records/jumps_frozen.parquet'
original = processed/'slots'
if frozen.exists():
    audit = db.sql(f"""SELECT count(*) AS joined,
        count_if(a.market IS NULL) AS missing_new, count_if(b.market IS NULL) AS missing_old,
        count_if(a.t_pre<>b.t_pre) AS changed_previous,
        count_if(a.trades<>b.slot_trades) AS changed_trades,count_if(a.wallets<>b.takers) AS changed_wallets,
        count_if(a.outcome<>b.outcome) AS changed_outcomes,
        count_if(abs(a.y_pre-b.y_pre)>1e-6 OR abs(a.p_close-b.p_close)>1e-6) AS changed_price,
        max(abs(a.p_close-b.p_close)) AS max_price_difference
        FROM standard a FULL JOIN '{frozen}' b USING (market,width,t_close)""")
    audit.write_csv(str(folder/'jump_audit.csv'), header=True)
    print("Jump reconciliation",audit.fetchall(),flush=True)
if original.exists():
    db.execute(f"""CREATE VIEW slot_source AS SELECT * FROM '{processed}/width_slots/*.parquet'
        WHERE width=CASE duration WHEN 0 THEN 1800 WHEN 5 THEN 5 ELSE 60 END""")
    # Keep joins small. The archived slot files use market modulo 512.
    with open(folder/'slot_audit.csv','w',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['bucket','joined','missing_new','missing_old','changed_trades','changed_prices','largest_price_diff'])
        for i in range(64):
            files = [str(original/f'part_{m:03}.parquet') for m in range(i,512,64)]
            row=db.execute(f"""SELECT count(*),count_if(s.market IS NULL),count_if(t.market IS NULL),
                count_if(s.trades<>t.pricing_rows),count_if(abs(s.price-t.price)>1e-6),max(abs(s.price-t.price))
                FROM (SELECT * FROM '{processed}/width_slots/part_{i:02}.parquet'
                WHERE width=CASE duration WHEN 0 THEN 1800 WHEN 5 THEN 5 ELSE 60 END) s
                FULL JOIN read_parquet(?) t USING (market,width,t_close)""",[files]).fetchone()
            writer.writerow([i,*row])
    total=db.sql(f"""SELECT sum(joined),sum(missing_new),sum(missing_old),sum(changed_trades),sum(changed_prices),
            max(largest_price_diff) FROM '{folder}/slot_audit.csv'""").fetchone()
    print("Slot reconciliation",total,flush=True)
    assert total[:5]==(76013229,0,0,0,0)
assert counts[:3]==(2720052,2054381,1620685)
assert counts[4]==749929 and counts[6]==432048
assert abs(counts[3]+0.106687241459216)<1e-6 and abs(counts[5]+0.15124785893)<1e-6 and abs(counts[7]-0.026701253796)<1e-6
if frozen.exists():
    assert audit.fetchone()[:8]==(2720052,0,0,0,0,0,0,0)
print("Published rule verified",flush=True)
