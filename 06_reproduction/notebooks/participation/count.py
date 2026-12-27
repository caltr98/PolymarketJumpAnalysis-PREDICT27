"""Rebuild one row per scored jump from the frozen scores and extension fills."""
import argparse
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("records", type=Path, help="directory with jumps_frozen.parquet")
parser.add_argument("extension", type=Path, help="directory with trades_final.parquet")
parser.add_argument("output", type=Path, help="destination .parquet file")
args = parser.parse_args()
db = duckdb.connect(config={"threads": 4, "memory_limit": "8GB"})
db.read_parquet(str(args.records / "jumps_frozen.parquet")).create_view("frozen")
db.read_parquet(str(args.extension / "trades_final.parquet")).create_view("source_rows")
db.execute("""CREATE VIEW fills AS SELECT *, try_cast(market_id AS BIGINT) AS market, timestamp AS ts
    FROM source_rows WHERE archive_source='nov_extension'""")
db.execute((HERE / "count.sql").read_text(encoding="utf-8-sig"))
print(db.sql("SELECT current_setting('threads') AS threads").fetchall(), flush=True)
audit = db.sql("""
    SELECT count(*) AS jumps, count(DISTINCT jump_id) AS unique_jumps,
           count(DISTINCT market) AS markets, sum(fills) AS pricing_fills,
           count_if(rebuilt_price IS NULL) AS missing_price, count_if(dollars=0) AS last_fill_slots,
           count_if(wallet_count IS DISTINCT FROM takers) AS wallet_mismatches,
           count_if(positive_takers<1 OR positive_takers>wallet_count) AS invalid_counts,
           max(abs(rebuilt_price-p_close)) AS max_price_error,
           max(abs(rebuilt_change-abs(p_close-y_pre))) AS max_change_error
    FROM counts
""")
print(audit, flush=True)
jumps, unique_jumps, markets, fills, missing_price, last_fill_slots, wallet_mismatches, bad, price_error, change_error = audit.fetchone()
assert jumps == unique_jumps == 515_403 and markets == 276_557
assert missing_price == wallet_mismatches == bad == 0
assert price_error <= 1e-12 and change_error <= 1e-12
db.table("counts").write_parquet(str(args.output), compression="zstd")
