"""Run from the dataset root using DuckDB 1.5.0. Input order is significant."""
from pathlib import Path
import duckdb

def connection():
    con = duckdb.connect()
    con.execute("SET threads=4; SET memory_limit='8GB'; SET preserve_insertion_order=false")
    con.execute("SET enable_progress_bar=false")
    return con

def prepare():
    db = connection()
    db.execute("""CREATE TEMP TABLE eligible AS
        SELECT id::BIGINT AS market, verified_outcome::TINYINT AS outcome, category AS cat,
          CASE WHEN regexp_matches(tags, '(?i)(^|;)[[:space:]]*5m[[:space:]]*(;|$)') THEN 5
               WHEN regexp_matches(tags, '(?i)(^|;)[[:space:]]*15m[[:space:]]*(;|$)') THEN 15
               ELSE 0 END::TINYINT AS duration
        FROM '00_november/markets_final.parquet' WHERE verified_outcome IN (0,1)""")
    assert db.sql('SELECT count(*), count(DISTINCT market) FROM eligible').fetchone() == (5779675,5779675)
    db.execute("""COPY eligible TO '01_consolidated_data/verified_markets.parquet' (FORMAT PARQUET, COMPRESSION ZSTD)""")
    print("Verified markets written", flush=True)
    # The recovered fills entered the network reconstruction only. The side and
    # raw price are retained so the buyer's entry is in units of the token bought.
    db.execute("""COPY (
        SELECT m.market, m.duration, m.outcome, t.timestamp::BIGINT AS ts,
          t.file_row_number AS row_id, block_number AS block, log_index AS log,
          hash(taker) AS wallet, taker IS NOT NULL AS pricing,
          nonusdc_side='token1' AS first_token, price, usd_amount AS usd,
          coalesce(maker_direction='SELL' AND isfinite(token_amount) AND token_amount>=1
                   AND usd_amount>0, false) AS entry_ok,
          m.market%64 AS bucket
        FROM read_parquet('00_november/trades_final.parquet',file_row_number=true) t
        JOIN eligible m ON try_cast(t.market_id AS BIGINT)=m.market
        WHERE archive_source<>'recovered' AND nonusdc_side IN ('token1','token2')
          AND timestamp<=1795823999 AND block_number<=98079014 AND price BETWEEN 0 AND 1
          AND isfinite(usd_amount) AND usd_amount>=0
    ) TO '02_processed_data/pricing_observations' (FORMAT parquet, PARTITION_BY (bucket),
        COMPRESSION ZSTD, ROW_GROUP_SIZE 32768)""")
    counts = db.sql("""SELECT count(*),count(*) FILTER(WHERE pricing) FROM
        '02_processed_data/pricing_observations/*/*.parquet'""").fetchone()
    print("Rows, pricing rows",counts,flush=True)
    if counts[1] != 1354803033:
        raise ValueError("Check pricing observations against the frozen census")

if __name__ == '__main__':
    prepare()
