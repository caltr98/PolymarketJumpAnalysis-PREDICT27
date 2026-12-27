"""Split the returns by when the jump slot closed: before, at or after the market's scheduled end."""
import duckdb

from compare import ENTRIES, OPTIONS, SAME, SLOT_GAINS, interval, save, show
from extract import JUMPS, ROOT

CATALOG = "(SELECT try_cast(id AS BIGINT) AS market, end_date FROM '00_november/markets_final.parquet')"
LOCAL = f"'{ROOT}/inputs/scheduled-ends.parquet'"
PUBLISHED = [(1, 1877142), (2, 121621), (3, 721289)]

# 1 before, 2 at (same second), 3 after: the sign rule of paper/rebuild_summaries.ipynb.
def timing(source):
    return f"""SELECT jump_id, 2+sign(j.t_close-epoch(e.end_date))::INT AS timing
      FROM jumps j LEFT JOIN {source} e ON j.market=e.market"""

def counts(db, source):
    return db.execute(f"SELECT timing, count(*) FROM ({timing(source)}) GROUP BY 1 ORDER BY 1").fetchall()

def check(db):
    catalog, local = counts(db, CATALOG), counts(db, LOCAL)
    print("markets_final:", catalog, "\nscheduled-ends:", local)
    assert catalog == PUBLISHED, "markets_final does not give the published totals"

def label(db, table):
    db.execute(f"CREATE TABLE {table}_timed AS SELECT t.*, x.timing FROM {table} t JOIN timing x USING (jump_id)")

def split(db, table, value, name):
    save(db, f"{name}_by_end", interval(f"{table}_timed", value, "adjacent, option, timing, moment"))
    save(db, f"{name}_by_end_category", interval(f"{table}_timed", value, "adjacent, option, category, timing, moment"))

if __name__ == "__main__":
    db = duckdb.connect(config={"threads": 4, "memory_limit": "7GB", "temp_directory": f"{ROOT}/tmp"})
    db.execute(JUMPS)
    check(db)
    db.execute(f"CREATE TABLE timing AS {timing(CATALOG)}")
    show(db, "jumps: category, timing, all, adjacent", "SELECT category, timing, count(*), count_if(t_close-t_pre=width) FROM jumps JOIN timing USING (jump_id) GROUP BY 1,2 ORDER BY 1,2")
    for query in (ENTRIES, SLOT_GAINS, OPTIONS, SAME):
        db.execute(query)
    label(db, "same")
    label(db, "options")
    split(db, "same", "gain", "same_jumps")
    split(db, "same", "change", "same_jumps_change")
    split(db, "options", "gain", "own_jumps")
