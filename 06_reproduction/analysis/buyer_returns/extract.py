"""Pull the purchases of rising tokens from the trade file once, then feed the matcher and the slot sums."""
import sys
import duckdb

ROOT = "04_additional_analyses/buyer_returns"
EXCHANGES = ("'0x4bfb41d5b3570defd03c39a9a4d8debd8b8982e','0xc5d563a36ae78145c45a50134d48a1215220f80a',"
             "'0xe111180000d2663c0091e4f400237545b87b996b','0xe2222d279d744050d28e00520010520000310f59'")
JUMPS = f"""CREATE VIEW jumps AS SELECT *, 2*market+(p_close<=y_pre)::BIGINT AS key,
  CASE WHEN p_close>y_pre THEN outcome ELSE 1-outcome END AS payout FROM '{ROOT}/inputs/jumps_slim.parquet'"""

# Recovered trades were added after the published run, so they stay out.
# entry_ok: rule of followup/entry_io.py. panel_ok: rule of buyers/buyers.py (Table 3, Panel A).
PURCHASES = f"""COPY (
  SELECT 2*try_cast(market_id AS BIGINT)+(nonusdc_side='token2')::BIGINT AS key, timestamp AS ts, block_number AS block,
    log_index AS log, file_row_number AS row_id, hash(block_number, lower(taker)) AS order_id, price,
    round(usd_amount*1e6)::BIGINT AS cash, round(token_amount*1e6)::BIGINT AS shares, token_amount>=1 AS entry_ok,
    lower(maker)<>lower(taker) AND lower(taker) NOT IN ({EXCHANGES}) AND maker ILIKE '0x%' AND length(maker)=42
      AND taker ILIKE '0x%' AND length(taker)=42 AS panel_ok
  FROM read_parquet('00_november/trades_final.parquet', file_row_number=true)
  WHERE maker_direction='SELL' AND archive_source<>'recovered' AND nonusdc_side IN ('token1','token2')
    AND isfinite(token_amount) AND token_amount>0 AND isfinite(usd_amount) AND usd_amount>0
    AND price BETWEEN 0 AND 1 AND block_number<=98079014 AND timestamp<=1795823999
    AND 2*try_cast(market_id AS BIGINT)+(nonusdc_side='token2')::BIGINT IN (SELECT key FROM jumps)
) TO '{ROOT}/out/purchases' (FORMAT PARQUET, FILE_SIZE_BYTES '1GB')"""

STARTS = f"""COPY (SELECT DISTINCT key, t_close+wait FROM jumps CROSS JOIN (VALUES (0),(60),(3600),(86400)) d(wait))
  TO '{ROOT}/out/starts.csv' (FORMAT CSV, HEADER false)"""

STREAM = f"""COPY (SELECT key, ts, block, log, row_id, order_id, price FROM '{ROOT}/out/purchases/*.parquet' WHERE entry_ok)
  TO '/dev/stdout' (FORMAT CSV, HEADER false, USE_TMP_FILE false)"""

# slot 0 is the jump slot, slot 1 the one right after it. A log that appears twice counts once.
SLOTS = f"""COPY (
  WITH slots AS (SELECT jump_id, key, width, slot, t_close+slot*width AS slot_close FROM jumps CROSS JOIN (VALUES (0),(1)) s(slot)),
  fills AS (SELECT s.jump_id, s.slot, p.* FROM '{ROOT}/out/purchases/*.parquet' p
    JOIN slots s ON p.key=s.key AND (p.ts//s.width+1)*s.width=s.slot_close WHERE p.panel_ok
    QUALIFY row_number() OVER (PARTITION BY s.jump_id, s.slot, p.block, p.log ORDER BY p.row_id)=1)
  SELECT jump_id, slot, sum(cash)::BIGINT AS cash, sum(shares)::BIGINT AS shares, count(*) AS fills FROM fills GROUP BY ALL
) TO '{ROOT}/out/slot_sums.parquet' (FORMAT PARQUET)"""

if __name__ == "__main__":
    step, threads = sys.argv[1], int(sys.argv[2])
    db = duckdb.connect(config={"threads": threads, "memory_limit": "4GB", "temp_directory": f"{ROOT}/tmp",
                                "preserve_insertion_order": False})
    db.execute(JUMPS)
    db.execute({"purchases": PURCHASES, "starts": STARTS, "stream": STREAM, "slots": SLOTS}[step])
