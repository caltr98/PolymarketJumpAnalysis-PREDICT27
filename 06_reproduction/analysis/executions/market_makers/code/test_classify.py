"""Compare classify.sql with a slow direct count on made-up trades."""
import collections
import random

import duckdb

import classify

COLUMNS = "market INT, category VARCHAR, ord UBIGINT, ts BIGINT, maker UBIGINT, taker UBIGINT, shares DOUBLE, usd DOUBLE, maker_up BOOL, circular BOOL, exact BOOL, jump_slot BOOL"


def trade(i):
    maker, taker = random.sample(range(1, 8), 2)
    return (random.randrange(4), "x", i + 1, i, maker, taker, random.choice([0.02, 5.0, 10.0]), 1.0, random.random() < .5, random.random() < .4, False, False)


def outside(trades, market, wallet, other):
    mine = [t for t in trades if t[0] == market and wallet in t[4:6] and other not in t[4:6]]
    return mine, [t for t in mine if t[4] == wallet]


def counts(passive):
    sides = [[t for t in passive if t[8] == up] for up in (True, False)]
    return [len(s) for s in sides] + [len({t[5] for t in s}) for s in sides]


def spread(passive, size):
    totals = collections.Counter()
    for t in passive: totals[t[5]] += size(t)
    everything = sum(totals.values())
    return (max(totals.values()) / everything, sum(v * v for v in totals.values()) / everything ** 2) if totals else (None, None)


def ratios(mine, passive, wallet):
    one, shares = (lambda t: 1), (lambda t: t[6])
    if not mine: return [None] * 7
    net = sum(t[6] if (t[8] == (t[4] == wallet)) else -t[6] for t in mine)
    top_n, hhi_n = spread(passive, one); top_s, hhi_s = spread(passive, shares)
    return [len(passive) / len(mine), sum(map(shares, passive)) / sum(map(shares, mine)), top_n, top_s, hhi_n, hhi_s, abs(net) / sum(map(shares, mine))]


def expected(trades, market, wallet, other, before):
    mine, passive = outside(trades, market, wallet, other)
    return counts([t for t in passive if t[2] < before]), counts(passive) + ratios(mine, passive, wallet)


def direct_reversals(trades):
    last, found = {}, []
    for t in trades:
        key, gainer = (t[0], frozenset(t[4:6]), t[6]), t[4] if t[8] else t[5]
        if key in last and last[key][0] != gainer: found.append((last[key][1], t))
        last[key] = (gainer, t)
    return found


def same(got, want):
    assert len(got) == len(want) and all((a is None) == (b is None) and (a is None or abs(a - b) < 1e-5) for a, b in zip(got, want)), (got, want)


def check(trades, row, t, before):
    for wallet, other, pre, full in ((t[4], t[5], row[0], row[2]), (t[5], t[4], row[1], row[3])):
        want_pre, want_full = expected(trades, t[0], wallet, other, before)
        same(list(pre.values()), want_pre); same(list(full.values()), want_full)


random.seed(20261225)
for n in (60, 400, 900):
    trades, db = [trade(i) for i in range(n)], duckdb.connect()
    db.execute(f"CREATE TABLE base ({COLUMNS})"); db.executemany("INSERT INTO base VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", trades); classify.classify(db)
    got = {r[0]: r[1:] for r in db.execute("SELECT close_ord, m_pre, t_pre, m, t, open_ord, same_maker FROM reversal_rows").fetchall()}
    want = direct_reversals(trades); assert set(got) == {t[2] for _, t in want} and len(got) == len(want)
    for first, t in want: check(trades, got[t[2]], t, first[2]); assert got[t[2]][4:] == (first[2], first[4] == t[4])
    executions = {r[0]: r[1:] for r in db.execute("SELECT ord, m_pre, t_pre, m, t FROM execution_rows").fetchall()}
    flagged = [t for t in trades if t[9]]; assert set(executions) == {t[2] for t in flagged}
    for t in flagged: check(trades, executions[t[2]], t, t[2])
    print(n, "trades:", len(want), "reversals and", len(flagged), "marked trades agree")
