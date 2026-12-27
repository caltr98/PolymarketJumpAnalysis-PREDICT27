"""Recount random markets in plain Python from the original trade archive. Usage: recount.py [MARKETS]
Compares reversals, same maker, both sides (whole period and before), other-wallet counts and maker fraction with reversal_rows."""
import collections
import random
import sys

import duckdb

N = int(sys.argv[1]) if len(sys.argv) > 1 else 60
db = duckdb.connect(config={"threads": 4, "memory_limit": "32GB"}); db.execute("SET enable_progress_bar=false")
found = [r[0] for r in db.execute("SELECT DISTINCT market FROM read_parquet('reversal_rows/*.parquet') ORDER BY 1").fetchall()]
markets = random.Random(20261225).sample(found, N); names = ",".join(f"'{m}'" for m in markets)
trades = db.execute(f"""SELECT market_id::INT, block_number, log_index, lower(maker), lower(taker), round(token_amount, 6), (maker_direction = 'BUY') = (nonusdc_side = 'token1')
  FROM read_parquet('../../00_november/trades_final.parquet') WHERE block_number BETWEEN 86126080 AND 98079014 AND timestamp >= 1777374000 AND market_id IN ({names}) ORDER BY 2, 3""").fetchall()


def look(history, wallet, other):
    mine = [t for t in history if wallet in t[3:5] and other not in t[3:5]]; passive = [t for t in mine if t[3] == wallet]
    others = [len({t[4] for t in passive if t[6] == up}) for up in (True, False)]
    return min(others), len(passive), len(mine)


def recount(history):
    last, out = {}, []
    for i, t in enumerate(history):
        key, gainer = (frozenset(t[3:5]), t[5]), t[3] if t[6] else t[4]
        if key in last and last[key][0] != gainer:
            j = last[key][1]; whole, before = look(history, *t[3:5]), look(history[:j], *t[3:5])
            out.append((t[1] * 1000000 + t[2], history[j][3] == t[3], whole[0], before[0], whole[1], whole[2]))
        last[key] = (gainer, i)
    return out


by_market = collections.defaultdict(list)
for t in trades: by_market[t[0]].append(t)
mine = {(m, r[0]): r[1:] for m, h in by_market.items() for r in recount(h)}
saved = {(r[0], r[1]): r[2:] for r in db.execute(f"""SELECT market, close_ord, same_maker, least(m.up_wallets, m.down_wallets), least(m_pre.up_wallets, m_pre.down_wallets), m.up_n + m.down_n, m.maker_n
  FROM read_parquet('reversal_rows/*.parquet') WHERE market IN ({','.join(map(str, markets))})""").fetchall()}
assert set(mine) == set(saved), (len(mine), len(saved))
for key, (same, whole, before, passive, everything) in mine.items():
    got = saved[key]; assert got[:4] == (same, whole, before, passive), (key, got, mine[key]); assert (got[4] is None) == (everything == 0) and (everything == 0 or abs(got[4] - passive / everything) < 1e-5), (key, got)
print(N, "markets,", len(trades), "trades,", len(mine), "reversals: every value agrees")
