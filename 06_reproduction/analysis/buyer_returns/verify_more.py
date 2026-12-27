"""Rebuild options 5, 8, 11, 12 and 13 trade by trade in plain Python for a sample of jumps, and look closer at options 6 and 7."""
from collections import defaultdict
import duckdb

from compare import interval, save, show
from extract import JUMPS, ROOT
from more_options import ADJACENT, BUYS, NEAR
from scheduled_end import CATALOG, check, timing

SAMPLE = "SELECT jump_id, key, t_close, width, payout, slot_price FROM adj WHERE jump_id%997=0"
TRADES = f"SELECT p.key, p.ts, p.block, p.log, p.cash, p.shares, p.price, p.entry_ok, p.panel_ok FROM {BUYS} p WHERE key IN (SELECT key FROM ({SAMPLE})) ORDER BY ALL"
WALLET_ROWS = f"SELECT jump_id, slot, wallet, cash, shares FROM {NEAR} WHERE jump_id%997=0"

def average(rows):
    shares = sum(r[5] for r in rows)
    return sum(r[4] for r in rows)/shares if shares else None

def slots_of(rows, width):
    slots = defaultdict(list)
    for r in rows:
        slots[(r[1]//width+1)*width].append(r)
    return dict(sorted(slots.items()))

# Walk forward from the close until as many shares as in the jump slot were bought; the next slot with a purchase is the entry.
def after_same_volume(slots, close):
    goal, bought = sum(r[5] for r in slots.get(close, [])), 0
    for slot, rows in slots.items():
        if goal and slot > close and bought >= goal:
            return average(rows)
        bought += sum(r[5] for r in rows) if slot > close else 0

def by_hand(jump, trades, wallets):
    jump_id, _, close, width, _, limit = jump
    slots = slots_of([r for r in trades if r[8]], width)
    later = [slot for slot in slots if slot > close]
    cheap = [r[6] for r in trades if r[7] and close <= r[1] < close+width and r[6] <= limit]
    before = {w[2] for w in wallets if w[1] == 0}
    new = [(0, 0, 0, 0, w[3], w[4]) for w in wallets if w[1] == 1 and w[2] not in before]
    return {5: average(slots[later[0]]) if later else None, 8: average(new), 11: average([r for s in later for r in slots[s]]),
            12: after_same_volume(slots, close), 13: cheap[0] if cheap else None}

def group(rows, column):
    groups = defaultdict(list)
    for row in rows:
        groups[row[column]].append(row)
    return groups

def compare_by_hand(db):
    trades, wallets = group(db.execute(TRADES).fetchall(), 0), group(db.execute(WALLET_ROWS).fetchall(), 0)
    stored = {(o, j): g for o, j, g in db.execute(f"SELECT option, jump_id, gain FROM gains WHERE jump_id%997=0").fetchall()}
    same, total = defaultdict(int), defaultdict(int)
    for jump in db.execute(SAMPLE).fetchall():
        for option, price in by_hand(jump, trades[jump[1]], wallets[jump[0]]).items():
            gain = stored.get((option, jump[0]))
            total[option] += 1
            same[option] += (gain is None) == (price is None) and (gain is None or abs(gain-100*(jump[4]-price)) < 1e-6)
    print("by hand: option, sampled jumps, same result", [(o, total[o], same[o]) for o in sorted(total)])

BOUGHT_LATER = "(SELECT *, jump_id IN (SELECT jump_id FROM gains WHERE option=5) AS bought_later FROM gains WHERE option=7)"
FIRST = "(FROM gains JOIN timing USING (jump_id) WHERE option=6)"
FIRST_PAIRED = "(FROM gains JOIN timing USING (jump_id) WHERE option=6 AND jump_slot_gain IS NOT NULL)"

if __name__ == "__main__":
    db = duckdb.connect(config={"threads": 4, "memory_limit": "7GB", "temp_directory": f"{ROOT}/tmp/verify"})
    db.execute(JUMPS)
    db.execute(ADJACENT)
    db.execute(f"CREATE VIEW gains AS FROM '{ROOT}/out/gains.parquet'")
    show(db, "repeated trades dropped", f"SELECT count(*) FROM '{ROOT}/out/repeats.parquet'")
    compare_by_hand(db)
    save(db, "slot_price_by_later_purchase", interval(BOUGHT_LATER, "gain", "bought_later"))
    check(db)
    db.execute(f"CREATE TABLE timing AS {timing(CATALOG)}")
    save(db, "first_in_next_slot_by_end", interval(FIRST, "gain", "timing"))
    save(db, "first_in_next_slot_by_end_category", interval(FIRST, "gain", "category, timing"))
    save(db, "first_in_next_slot_change", interval(FIRST_PAIRED, "gain-jump_slot_gain", "option"))
