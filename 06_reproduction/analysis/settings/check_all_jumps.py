"""Recompute the comparison that covers every jump in SQL, with its standard errors. Usage: check_all_jumps.py RESULTS_FOLDER [every]"""
import csv
import sys
import duckdb

FOLDER, EVERY = sys.argv[1], sys.argv[2:] == ["every"]
TYPE = "CASE WHEN width=5 THEN 'five' WHEN width=60 THEN 'fifteen' ELSE category END"
GROUPS = "CASE WHEN pricing_rows=1 THEN 0 WHEN pricing_rows<5 THEN 1 WHEN pricing_rows<13 THEN 2 WHEN pricing_rows<50 THEN 3 ELSE 4 END"
CELLS = f"""CREATE TABLE c AS WITH a AS (SELECT s.*, k.circular_return::INT AS hit, lag(price) OVER (PARTITION BY s.market ORDER BY t_close) AS pre, sum(pricing_rows) OVER (PARTITION BY s.market) AS life
    FROM read_parquet({{slots}}, union_by_name=true) s POSITIONAL JOIN read_parquet({{marks}}) k)
SELECT market, category, {TYPE} AS type, {GROUPS} AS grp, CASE WHEN life<10 THEN 0 WHEN life<30 THEN 1 WHEN life<100 THEN 2 WHEN life<300 THEN 3 WHEN life<1000 THEN 4 ELSE 5 END AS size, count(*) FILTER (is_jump) AS j, coalesce(sum(hit) FILTER (is_jump), 0) AS jh, count(*) FILTER (NOT is_jump) AS n, coalesce(sum(hit) FILTER (NOT is_jump), 0) AS nh
FROM a WHERE pre IS NOT NULL AND hit IS NOT NULL GROUP BY ALL"""
USE = {"own market": ("n>0", "FALSE"), "other markets": ("FALSE", "n=0"), "all jumps": ("n>0", "n=0"), "check: matched jumps, other markets": ("FALSE", "n>0")}
GAP = """WITH d AS (SELECT * REPLACE ({size} AS size) FROM c),
 p AS (SELECT type, grp, size, sum(nh)/nullif(sum(n),0) AS rate, sum(n) AS pn, sum(j) FILTER ({pooled}) AS pj FROM d GROUP BY 1,2,3),
 x AS (SELECT d.*, rate, coalesce(pj,0)/nullif(pn,0) AS weight, ({own}) AS o, ({pooled}) AND pn>0 AS q FROM d JOIN p USING (type, grp, size)),
 m AS (SELECT market, sum(j) FILTER (o OR q) AS j, sum(jh) FILTER (o OR q) AS jh, sum(CASE WHEN o THEN j*nh/n WHEN q THEN j*rate END) AS control, coalesce(sum(weight*(nh-n*rate)),0) AS part FROM x WHERE {scope} GROUP BY 1),
 t AS (SELECT sum(j) AS tj, sum(jh) AS th, sum(control) AS tc FROM m),
 e AS (SELECT coalesce(jh,0)-coalesce(control,0)-part-coalesce(j,0)*(th-tc)/tj AS share, tj, th, tc FROM m, t)
SELECT any_value(tj), 100*any_value(th/tj), 100*any_value(tc/tj), 100*sqrt(sum(share^2)*count_if(share<>0)/(count_if(share<>0)-1))/any_value(tj) FROM e"""


def load(db):
    names = lambda folder, extra: [f"in/{folder}/part_{n:03}.parquet" for n in range(512)] + ([f"in/{extra}/part_000.parquet"] if EVERY else [])
    db.execute(CELLS.format(slots=names("slots", "added_slots"), marks=names("marks_parts", "added_marks")))


def check(db, row, size):
    own, pooled = USE[row["comparison"]]
    scope = "TRUE" if row["category"] == "All" else f"category='{row['category']}'"
    found = db.execute(GAP.format(size=size, own=own, pooled=pooled, scope=scope)).fetchone()
    worst = max(abs(float(a) - float(row[k])) for a, k in zip(found, ("jumps", "jump_pct", "non_jump_pct", "gap_se")))
    print("sql agrees" if worst < 1e-7 else "DIFFERENT", row["comparison"], "|", row["category"], [round(float(v), 4) for v in found], "largest difference %.1e" % worst, flush=True)
    return worst < 1e-7


if __name__ == "__main__":
    connection = duckdb.connect(config={"threads": 4, "memory_limit": "8GB"})
    load(connection)
    results = [check(connection, row, size) for name, size in (("all_jumps", "0"), ("all_jumps_by_size", "size")) for row in csv.DictReader(open(f"{FOLDER}/{name}.csv"))]
    assert all(results) and len(results) == 40
    print("all rows agree")
