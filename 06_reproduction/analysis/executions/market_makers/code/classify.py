"""Classify the wallets of circular returns in one of 32 market groups. Usage: classify.py BUCKET (run in the task folder)"""
import os
import sys
import time

import duckdb

WAITS = "04_additional_analyses/order_execution/full"
COUNTS = ["up_n", "down_n", "up_wallets", "down_wallets"]
RATIOS = ["maker_n", "maker_shares", "top_n", "top_shares", "hhi_n", "hhi_shares", "imbalance"]
BASE = """CREATE TEMP TABLE base AS
SELECT f.market, f.category, f.block_number * 1000000 + f.log_index AS ord, s.ts, f.maker, f.taker, round(f.shares, 6) AS shares,
       f.shares * f.price AS usd, s.maker_up, f.circular, f.exact, f.jump_slot
FROM read_parquet('{waits}/bucket={b}/*.parquet') f JOIN read_parquet('sides/bucket={b}/*.parquet') s USING (block_number, log_index)"""


def struct(names):
    return "struct_pack(" + ", ".join(f"{name} := {name}" for name in names) + ")"


def classify(db):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "classify.sql")
    db.execute(open(path).read().replace("{PRE}", struct(COUNTS)).replace("{ALL}", struct(COUNTS + RATIOS)))


def connect(name):
    db = duckdb.connect(config={"threads": 4, "memory_limit": "32GB", "temp_directory": f"tmp_{name}"})
    db.execute("SET enable_progress_bar=false; SET preserve_insertion_order=false")
    return db


def save(db, table, bucket):
    db.execute(f"COPY {table} TO '{table}/{bucket}.parquet.part' (FORMAT PARQUET, COMPRESSION ZSTD)")
    os.replace(f"{table}/{bucket}.parquet.part", f"{table}/{bucket}.parquet")
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def main(bucket):
    start, db = time.time(), connect(bucket)
    db.execute(BASE.format(waits=WAITS, b=bucket))
    classify(db)
    rows = [save(db, table, bucket) for table in ("reversal_rows", "execution_rows")]
    print(bucket, db.execute("SELECT count(*), count(*) FILTER (circular), count(*) FILTER (exact) FROM base").fetchone(), rows, f"{time.time() - start:.0f} s", flush=True)


if __name__ == "__main__":
    [os.makedirs(folder, exist_ok=True) for folder in ("reversal_rows", "execution_rows")]
    main(int(sys.argv[1]))
