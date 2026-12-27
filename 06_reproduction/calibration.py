"""Reproduce the selection grid, or check candidate pairs against the archived grid."""
import argparse
import csv
from pathlib import Path
import pandas as pd
from concurrent.futures import ThreadPoolExecutor
import duckdb
from elbow import find
from joint_rule_grid import joint_grid

data = Path('02_processed_data')
archive = data/'jump_detection'
work = Path('work_grid/ordered')
WIDTHS = {0: (60,120,300,600,900,1200,1800,2700,3600,5400,7200),
          5: (1,5,15,30,60), 15: (15,30,60,120)}
TOLERANCE = 1e-6

def minimum_slots(duration):
    seconds = {0:60,5:1,15:15}[duration]
    # The published calibration pooled all eligible markets for the long rule.
    # Scoring uses disjoint duration groups.
    where = 'TRUE' if duration==0 else f'duration={duration}'
    return f"""SELECT market,(ts//{seconds})*{seconds} AS ts,sum(p*usd) AS pv,sum(usd) AS usd,
       arg_max(p,struct_pack(ts:=ts,ordinal:=row_id)) AS last_price FROM trades
       WHERE {where} GROUP BY market,(trades.ts//{seconds})*{seconds}"""

grid_sql = """
WITH slots AS (
    SELECT market, ts//? AS slot, coalesce(sum(pv)/nullif(sum(usd),0),arg_max(last_price,ts)) AS price
    FROM min_slots GROUP BY 1,2
), moves AS (
    SELECT abs(price-lag(price) OVER (PARTITION BY market ORDER BY slot)) AS size FROM slots
), histogram AS (
    SELECT least(50,floor(100*(size+?))) AS threshold,count(*) AS jumps
    FROM moves WHERE size IS NOT NULL GROUP BY 1
)
SELECT cutoff,coalesce(sum(jumps),0)::BIGINT FROM range(5,51) r(cutoff)
LEFT JOIN histogram ON threshold>=cutoff GROUP BY cutoff ORDER BY cutoff
"""

def scan_bucket(i):
    out=work/f'part_{i:02}.csv'
    if out.exists():
        return
    src=data/'pricing_observations'/f'bucket={i}'/'*.parquet'
    # Keep the original accumulation order at price thresholds. Each of four
    # workers uses an independent single-thread connection and spill folder.
    config={"threads":1,"memory_limit":"2GB","temp_directory":str(work/f'tmp_{i:02}')}
    with duckdb.connect(config=config) as db:
        db.execute("SET enable_progress_bar=false")
        db.execute(f"""CREATE TEMP TABLE trades AS SELECT market,ts,row_id,duration,
            IF(first_token,price,1-price)::DOUBLE AS p,usd::DOUBLE AS usd FROM '{src}'
            WHERE pricing ORDER BY market,ts,row_id""")
        with out.with_suffix('.tmp').open('w',newline='') as h:
            writer=csv.writer(h)
            writer.writerow(['duration_minutes','slot_seconds','cutoff_pp','jumps'])
            for group,widths in WIDTHS.items():
                db.execute("CREATE OR REPLACE TEMP TABLE min_slots AS "+minimum_slots(group))
                for width in widths:
                    for cutoff,jumps in db.execute(grid_sql,[width,TOLERANCE]).fetchall():
                        writer.writerow([group,width,cutoff,jumps])
        out.with_suffix('.tmp').replace(out)
    print(out,flush=True)

def rebuild():
    work.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(scan_bucket,range(64)))
    db=duckdb.connect(config={"threads":4,"memory_limit":"8GB"})
    result=db.sql("""SELECT duration_minutes,slot_seconds,cutoff_pp,sum(jumps)::BIGINT AS jumps
                   FROM 'work_grid/ordered/part_*.csv' GROUP BY ALL ORDER BY ALL""").df()
    result.to_csv(work/'grid.csv',index=False)
    return result

def verify(grid):
    assert len(grid)==920
    expected=pd.read_csv(archive/'grid.csv')
    pd.testing.assert_frame_equal(grid,expected,check_dtype=False,check_exact=True)
    found=pd.concat([joint_grid(section,find).assign(duration_minutes=d)
                    for d,section in grid.groupby('duration_minutes')],ignore_index=True)
    reference=pd.read_csv(archive/'joint-candidates.csv')
    keys=['duration_minutes','slot_seconds','cutoff_pp']
    pd.testing.assert_frame_equal(found.sort_values(keys).reset_index(drop=True),
        reference.sort_values(keys).reset_index(drop=True),check_dtype=False,check_like=True)
    selected=pd.read_csv(archive/'rules.csv')
    # A reciprocal pair can also occur on a flat axis. The paper requires a
    # knee in both directions for the rule used in scoring.
    chosen=[]
    for d,section in grid.groupby('duration_minutes'):
        matrix=section.pivot(index='slot_seconds',columns='cutoff_pp',values='jumps')
        for r in found.loc[(found.duration_minutes==d)&found.selected].itertuples():
            _,kw=find(matrix.index.to_numpy(),matrix[r.cutoff_pp].to_numpy())
            _,kt=find(matrix.columns.to_numpy(),matrix.loc[r.slot_seconds].to_numpy())
            if kw=='knee' and kt=='knee':
                chosen.append((d,r.slot_seconds,r.cutoff_pp))
    assert chosen==list(selected[keys].itertuples(index=False,name=None))
    print('Admissible pairs, including flat-axis alternatives')
    print(found.loc[found.selected,keys].to_string(index=False))
    print('Rules chosen for scoring')
    print(selected.to_string(index=False))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--rebuild',action='store_true',help='Scan all pricing partitions. Use an empty work_grid directory for a fresh run.')
    args=parser.parse_args()
    verify(rebuild() if args.rebuild else pd.read_csv(archive/'grid.csv'))