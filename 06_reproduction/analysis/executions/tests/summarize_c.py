"""Turn test C's counts into one table: observed, average of the 99 shuffles, and the middle 95% of the shuffles. Usage: summarize_c.py DRAWS BUCKET..."""
import sys
import numpy as np, pandas as pd
D = int(sys.argv[1])
COUNTS = np.dtype([("cell", "i8", (5, 3, 4, 4, 2, 11)), ("slot", "i8", (5, 3, 4, 5, 3)), ("markets", "i8", 5), ("share", "f8", (5, 2))])
CATS = {"All markets": [0, 1, 2, 3, 4], "5/15-min crypto": [0], "Other crypto": [1], "Sports and esports": [2], "Other, incl. politics": [3, 4], "Politics and elections": [4]}
SLOTS = {"all slots": [0, 1, 2], "non-jump slots": [0], "jump slots": [1, 2], "adjacent-slot jumps": [1], "jumps after a gap": [2]}
TIMES = {"all": [0, 1, 2, 3], "before scheduled end": [0], "at scheduled end": [1], "after scheduled end": [2]}
POPS = {"all": ([0, 1, 2, 3], [0, 1]), "without 0.02 shares": ([1, 2, 3], [0, 1]), "without the dominant 0.02 wallet": ([0, 1, 2, 3], [0]), "5 shares": ([1], [0, 1]), "10 shares": ([2], [0, 1])}
RULES = ["same slot, side, size and price", "same slot, side and size", "same slot and side"]
KINDS = [("any circular return", "1%"), ("any circular return", "exact"), ("two trades", "1%"), ("two trades", "exact"), ("split return", "1%"), ("split return", "exact"), ("triangle", "1%"), ("triangle", "exact"), ("next equal-size trade of the pair reverses", "exact")]
data = np.stack([np.fromfile("c/%s.bin" % b, COUNTS) for b in sys.argv[2:]])
cell, slot, markets, share = (data[k].sum(axis=0) for k in ("cell", "slot", "markets", "share"))


def pick(x, *axes):
    for axis, keep in enumerate(axes, 1): x = np.take(x, keep, axis=axis)
    return x.sum(axis=tuple(range(1, len(axes) + 1)))


def rows(key, part, whole):
    "part: observed count followed by 3 x D shuffled counts."
    if not whole: return
    pct = 100 * part / whole
    for r, rule in enumerate(RULES):
        s = pct[1 + r * D: 1 + (r + 1) * D]; low, high = np.percentile(s, [2.5, 97.5])
        yield {**key, "shuffled_within": rule, "total": whole, "observed_pct": pct[0], "shuffled_pct": s.mean(), "shuffled_low": low, "shuffled_high": high, "excess_pp": pct[0] - s.mean(), "excess_low": pct[0] - high, "excess_high": pct[0] - low,
               "shuffled_over_observed": s.mean() / pct[0] if pct[0] else np.nan, "shuffles_at_or_above_observed": int((s >= pct[0]).sum())}


def table():
    for (c, cats), (sl, slots), (t, times), (p, (sizes, dusts)) in ((a, b, e, f) for a in CATS.items() for b in SLOTS.items() for e in TIMES.items() for f in POPS.items()):
        key = {"markets_group": c, "slots": sl, "timing": t, "population": p}
        n = pick(cell, cats, slots, times, sizes, dusts)
        for k, (kind, closure) in enumerate(KINDS): yield from rows({**key, "unit": "trades", "kind": kind, "closure": closure}, n[:, 1 + k], n[0, 0])
        yield from rows({**key, "unit": "trades", "kind": "maker changed by the shuffle", "closure": ""}, n[:, 10], n[0, 0])
        s = np.take(pick(slot, cats, slots, times), list(POPS).index(p), axis=1)
        for k, closure in ((1, "1%"), (2, "exact")): yield from rows({**key, "unit": "slots", "kind": "slot with a circular return", "closure": closure}, s[:, k], s[0, 0])
        if (sl, t, p) == ("all slots", "all", "all"):
            for k, closure in enumerate(("1%", "exact")): yield from rows({**key, "unit": "each market once", "kind": "any circular return", "closure": closure}, share[:, cats, k].sum(axis=1), markets[0, cats].sum())


pd.DataFrame(table()).round(5).to_csv("results/c_shuffled.csv.gz", index=False)
