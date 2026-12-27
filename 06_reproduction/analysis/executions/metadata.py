from native import *
src='../camera_ready_moves_20261224/in'
def buildmeta():
    write(f"""select m.market,width,coalesce(epoch(e.end_date),-1)::bigint from '{base}/marks/markets.parquet' m
        left join '{src}/ends_final.parquet' e using(market) order by market""",Path('meta.bin'),'i4,i4,i8')
    write(f"""with s as (select market,t_close,width,lag(t_close) over (partition by market order by t_close) prev
        from '{src}/slots/part_*.parquet') select j.market,j.t_close from '{base}/marks/jumps.parquet' j join s using(market,t_close)
        where t_close-prev=width""",Path('adjacent.bin'),'i4,i4')
if __name__=='__main__':
    buildmeta()
    log('adjacent',Path('adjacent.bin').stat().st_size//8)
    log(db.sql(f"select count(*),count(distinct (market,t_close)) from '{base}/marks/jumps.parquet'").fetchall())
    log('meta',Path('meta.bin').stat().st_size//16)

