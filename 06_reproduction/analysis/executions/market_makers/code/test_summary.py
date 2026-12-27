"""Run classification, summary and merge on made-up trades and incentives, and compare with counts made directly from the rows."""
import os
import random
import tempfile

import duckdb

import classify
import merge
import summarise
import test_classify as made

os.chdir(tempfile.mkdtemp()); [os.makedirs(f) for f in ("reversal_rows", "execution_rows", "summary")]; random.seed(7); rebated = {(w, m, 0) for w in range(1, 8) for m in range(8) if random.random() < .5}
for group in (0, 1):
    db = duckdb.connect(); trades = [(t[0] + 4 * group, random.choice("AB"), *t[2:11], random.random() < .5) for t in map(made.trade, range(700))]
    db.execute(f"CREATE TABLE base ({made.COLUMNS})"); db.executemany("INSERT INTO base VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", trades); classify.classify(db)
    [classify.save(db, t, group) for t in ("reversal_rows", "execution_rows")]
db = duckdb.connect("incentives.duckdb"); db.execute("CREATE TABLE rebated (wallet UBIGINT, market INT, day BIGINT); CREATE TABLE rebate_wallets (wallet UBIGINT); CREATE TABLE reward_wallets (wallet UBIGINT); CREATE TABLE asked AS SELECT w::UBIGINT AS wallet, 0::BIGINT AS day FROM range(1, 6) x(w); CREATE TABLE payout_asked AS SELECT w::UBIGINT AS wallet FROM range(1, 4) x(w); INSERT INTO rebate_wallets VALUES (1), (2); INSERT INTO reward_wallets VALUES (3)")
db.executemany("INSERT INTO rebated VALUES (?,?,?)", list(rebated)); db.close(); [summarise.main(g) for g in (0, 1)]; merge.main()
db = duckdb.connect(); rows = db.execute("SELECT market, category, jump_slot, maker, taker, same_maker, shares, usd, m_pre, m, t FROM 'reversal_rows/*.parquet'").fetchall()
two = lambda x, k=1: min(x["up_wallets"], x["down_wallets"]) >= k
want = {"same_maker": lambda r: r[5], "before: 2+ other wallets on each side": lambda r: r[5] and two(r[8], 2), "whole period: 5+ passive trades on each side": lambda r: r[5] and min(r[9]["up_n"], r[9]["down_n"]) >= 5,
        "whole period: both sides and maker in 50%+ of outside shares": lambda r: r[5] and two(r[9]) and r[9]["maker_shares"] >= .5 - 1e-9, "rebate, same market, both days + both sides before": lambda r: r[5] and (r[3], r[0], 0) in rebated and two(r[8]),
        "closing day: asked, no rebate in this market": lambda r: r[5] and r[3] < 6 and (r[3], r[0], 0) not in rebated, "payouts of the wallet asked": lambda r: r[5] and r[3] < 4,
        "any liquidity reward since 28 April": lambda r: r[5] and r[3] == 3, "whole period: neither wallet on both sides": lambda r: not two(r[9]) and not two(r[10])}
size = {"all": lambda r: True, "without 0.02": lambda r: r[6] != .02, "only 0.02": lambda r: r[6] == .02}; checked = 0
for name, test in want.items():
    for s, keep in size.items():
        for category in ("All", "A", "B"):
            for slots, jump in (("all", None), ("jump", True), ("other", False)):
                mine = [r for r in rows if keep(r) and category in ("All", r[1]) and jump in (None, r[2])]; good = [r for r in mine if test(r)]
                got = db.execute("SELECT rows, passing, pct_of_shares FROM 'market_makers.csv' WHERE source = 'reversals' AND (criterion, size, category, slots) = (?, ?, ?, ?)", [name, s, category, slots]).fetchall()
                assert len(got) == 1 and got[0][:2] == (len(mine), len(good)) and abs(got[0][2] - 100 * sum(r[6] for r in good) / sum(r[6] for r in mine)) < 1e-6, (name, s, category, slots, got, len(mine), len(good)); checked += 1
pairs = {}
for r in rows: pairs.setdefault(frozenset(r[3:5]), []).append(want["same_maker"](r))
got = db.execute("SELECT n, pct FROM 'equal_weight.csv' WHERE each_counts_once = 'wallet pair' AND criterion = 'same_maker' AND size = 'all'").fetchone()
assert got[0] == len(pairs) and abs(got[1] - 100 * sum(sum(v) / len(v) for v in pairs.values()) / len(pairs)) < 1e-6
print(checked, "summary cells and the wallet-pair average agree")
