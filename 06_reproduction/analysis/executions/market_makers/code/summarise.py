"""Count reversals and marked trades that involve a market maker, for every approved threshold. Usage: summarise.py GROUP (0 to 31), then summarise.py merge
A criterion is a true/false test per row. For each one we add up rows, shares and dollars, by size, category and slot type."""
import os
import sys

import duckdb

import classify

BREADTH, ACTIVITY, FRACTION = (1, 2, 5, 10, 25, 50, 100), (1, 5, 10, 25, 100), (50, 75, 90, 95)
SOURCES = {"reversals": ("reversal_rows", "same_maker", "close_ts", "true"), "marked_trades": ("execution_rows", "true", "ts", "true"), "marked_exact": ("execution_rows", "true", "ts", "exact")}
JOINED = """CREATE OR REPLACE TEMP VIEW rows AS SELECT r.*, r.shares = 0.02 AS tiny, {maker} AS one_maker, a.wallet IS NOT NULL AS rebate_close, {open} AS rebate_open, w.wallet IS NOT NULL AS rebate_ever, q.wallet IS NOT NULL AS reward_ever, k.wallet IS NOT NULL AS asked, p.wallet IS NOT NULL AS payout_asked
FROM read_parquet('{folder}/{group}.parquet') r
LEFT JOIN rebated a ON (a.wallet, a.market, a.day) = (r.maker, r.market, r.{ts} // 86400) {join}
LEFT JOIN rebate_wallets w ON w.wallet = r.maker LEFT JOIN reward_wallets q ON q.wallet = r.maker
LEFT JOIN asked k ON (k.wallet, k.day) = (r.maker, r.{ts} // 86400) LEFT JOIN payout_asked p ON p.wallet = r.maker WHERE {where}"""


def both_sides(column, wallets=0, trades=1):
    names = ("up_wallets", "down_wallets", wallets) if wallets else ("up_n", "down_n", trades)
    return f"least({column}.{names[0]}, {column}.{names[1]}) >= {names[2]}"


def behaviour():
    tests = {"same_maker": "true"}
    for column, label in (("m", "whole period"), ("m_pre", "before")):
        tests.update({f"{label}: {k}+ other wallets on each side": both_sides(column, wallets=k) for k in BREADTH})
        tests.update({f"{label}: {n}+ passive trades on each side": both_sides(column, trades=n) for n in ACTIVITY})
    for unit in ("n", "shares"):
        tests.update({f"whole period: maker in {p}%+ of outside {'trades' if unit == 'n' else 'shares'}": f"m.maker_{unit} >= {p / 100}" for p in FRACTION})
        tests.update({f"whole period: both sides and maker in {p}%+ of outside {'trades' if unit == 'n' else 'shares'}": f"{both_sides('m')} AND m.maker_{unit} >= {p / 100}" for p in FRACTION})
    return tests


def incentives():
    paid = {"rebate, same market, closing day": "rebate_close", "rebate, same market, both days": "rebate_close AND rebate_open", "any rebate since 28 April": "rebate_ever", "any liquidity reward since 28 April": "reward_ever"}
    sided = {"both sides": both_sides("m"), "both sides before": both_sides("m_pre"), "10+ other wallets on each side": both_sides("m", wallets=10), "10+ other wallets on each side before": both_sides("m_pre", wallets=10)}
    known = {"closing day: rebate record asked": "asked", "closing day: asked, no rebate in this market": "asked AND NOT rebate_close", "payouts of the wallet asked": "payout_asked"}
    return {**known, **paid, **{f"{p} + {s}": f"{x} AND {y}" for p, x in paid.items() for s, y in sided.items()}}


def tests():
    single = {name: f"one_maker AND {test}" for name, test in {**behaviour(), **incentives()}.items()}
    pair = {}
    for column, label in (("", "whole period"), ("_pre", "before")):
        one, two = both_sides("m" + column), both_sides("t" + column)
        pair.update({f"{label}: either wallet on both sides": f"({one} OR {two})", f"{label}: both wallets on both sides": f"({one} AND {two})", f"{label}: neither wallet on both sides": f"NOT ({one} OR {two})"})
    return {**single, **pair}


def view(db, source, group):
    folder, maker, ts, where = SOURCES[source]; reversal = source == "reversals"
    join = "LEFT JOIN rebated o ON (o.wallet, o.market, o.day) = (r.maker, r.market, r.open_ts // 86400)" if reversal else ""
    db.execute(JOINED.format(folder=folder, group=group, maker=maker, ts=ts, where=where, join=join, open="o.wallet IS NOT NULL" if reversal else "a.wallet IS NOT NULL"))


def count(db, source, group):
    view(db, source, group)
    sums = ", ".join(f"count(*) FILTER (c{i}) AS n{i}, coalesce(sum(shares) FILTER (c{i}), 0) AS s{i}, coalesce(sum(usd) FILTER (c{i}), 0) AS u{i}" for i in range(len(tests())))
    flags = ", ".join(f"coalesce({test}, false) AS c{i}" for i, test in enumerate(tests().values()))
    db.execute(f"CREATE OR REPLACE TEMP TABLE sums AS SELECT tiny, category, jump_slot, count(*) AS n, sum(shares) AS s, sum(usd) AS u, {sums} FROM (SELECT tiny, category, jump_slot, shares, usd, {flags} FROM rows) GROUP BY ALL")
    return [(source, name, *row) for i, name in enumerate(tests()) for row in db.execute(f"SELECT tiny, category, jump_slot, n, s, u, n{i}, s{i}, u{i} FROM sums").fetchall()]


def pairs(db, group):
    # Per wallet pair: reversals and how many pass. Pairs meet again in other groups, so the shares are formed in merge().
    view(db, "reversals", group); chosen = {k: tests()[k] for k in PAIR_TESTS}
    flags = ", ".join(f"count(*) FILTER ({test}) AS p{i}" for i, test in enumerate(chosen.values()))
    db.execute(f"COPY (SELECT least(maker, taker) AS a, greatest(maker, taker) AS b, tiny, count(*) AS n, {flags} FROM rows GROUP BY ALL) TO 'summary/pairs_{group}.parquet' (FORMAT PARQUET)")


def executions(db, group):
    # A trade can close one reversal and open the next. Here each trade counts once, and passes when any of its reversals does.
    view(db, "reversals", group); chosen = {k: tests()[k] for k in PAIR_TESTS}
    flags = ", ".join(f"bool_or(coalesce({test}, false)) AS p{i}" for i, test in enumerate(chosen.values()))
    legs = f"SELECT market, unnest([open_ord, close_ord]) AS ord, * EXCLUDE (market, open_ord, close_ord) FROM rows"
    db.execute(f"COPY (SELECT tiny, count(*) AS n, {', '.join(f'count(*) FILTER (p{i}) AS p{i}' for i in range(len(chosen)))} FROM (SELECT market, ord, tiny, {flags} FROM ({legs}) GROUP BY ALL) GROUP BY ALL) TO 'summary/executions_{group}.parquet' (FORMAT PARQUET)")


PAIR_TESTS = ["same_maker", "whole period: 1+ other wallets on each side", "before: 1+ other wallets on each side", "whole period: 10+ other wallets on each side", "before: 10+ other wallets on each side",
              "rebate, same market, closing day", "rebate, same market, closing day + both sides", "rebate, same market, closing day + both sides before", "whole period: neither wallet on both sides"]


def main(group):
    db = classify.connect(f"sum{group}"); db.execute("ATTACH 'incentives.duckdb' AS i (READ_ONLY)")
    [db.execute(f"CREATE TEMP VIEW {name} AS SELECT * FROM i.{name}") for name in ("rebated", "rebate_wallets", "reward_wallets", "asked", "payout_asked")]
    rows = [row for source in SOURCES for row in count(db, source, group)]
    db.execute("CREATE TEMP TABLE out (source VARCHAR, criterion VARCHAR, tiny BOOL, category VARCHAR, jump_slot BOOL, n BIGINT, shares DOUBLE, usd DOUBLE, pass_n BIGINT, pass_shares DOUBLE, pass_usd DOUBLE)")
    db.executemany("INSERT INTO out VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    pairs(db, group); executions(db, group); db.execute(f"COPY out TO 'summary/counts_{group}.parquet' (FORMAT PARQUET)"); print(group, len(rows), flush=True)


if __name__ == "__main__":
    os.makedirs("summary", exist_ok=True)
    main(int(sys.argv[1]))
