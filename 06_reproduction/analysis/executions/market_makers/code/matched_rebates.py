"""Join existing wallet-day rebate files to markets. No API calls."""
from matched_io import dst

def union_files(kind):
    files=sorted((dst/'rebates').glob('asked_*.parquet'))
    inputs=[f'rebates/{kind}_*.parquet']+[str(s).replace('asked_',kind+'_') for s in files]
    return f'read_parquet({inputs})'

def join_tables(db):
    db.execute(f"create temp table asked as select wallet,day from {union_files('asked')}")
    assert db.sql("select count(*)=count(distinct (wallet,day)) from asked").fetchone()[0]
    db.execute(f"""create temp table paid as select distinct wallet,day,try_cast(id as integer) as market
        from {union_files('rows')} r join '../../00_november/markets_final.parquet' m on r.condition_id=lower(m.condition_id)
        semi join 'comparison/maker_days.parquet' j using(wallet,day) where r.usd>0""")

def coverage(db):
    db.execute(f"create temp view checked as select * from {union_files('asked')}")
    assert db.sql(f"select sum(markets)=(select count(*) from {union_files('rows')}) from checked").fetchone()[0]
    report=db.sql("""select count(*) as maker_days,count(c.wallet) as checked,count(*)-count(c.wallet) as unknown,
        sum(executions)::bigint as fills,sum(executions) filter(c.wallet is not null)::bigint as fills_covered
        from 'comparison/maker_days.parquet' m left join checked c using(wallet,day)""").df()
    report.to_csv(dst/'tables/coverage.csv',index=False)
    print(report.to_string(index=False),flush=True)
