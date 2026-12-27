"""Turn the sums of tests A and B into tables. 95% intervals treat each market as one cluster. Usage: summarize_ab.py BUCKET..."""
import sys
import numpy as np, pandas as pd
CATS = {"All markets": [0, 1, 2, 3, 4], "5/15-min crypto": [0], "Other crypto": [1], "Sports and esports": [2], "Other, incl. politics": [3, 4], "Politics and elections": [4]}
POPS = ["all", "without 0.02 shares", "without the dominant 0.02 wallet", "5 shares", "10 shares"]
BINS = ["same transaction", "same block", "up to 1 s", "1-2 s", "2-5 s", "5-10 s", "10-30 s", "30-60 s", "1-5 min", "5 min-1 h", "1 h-1 day", "over 1 day"]
VIEWS = ["all", "non-jump slot", "adjacent-slot jump", "jump after a gap", "any jump", "before scheduled end", "at scheduled end", "after scheduled end", "order-hash period"] + BINS + ["each wallet pair once"]
ROLES = [(c, o) for c in ("maker", "taker") for o in ("maker", "taker")]
MEASURES = ["same maker", "same maker, taker's very next trade", "next equal-size trade reverses", "whole orders: one maker each, same", "whole orders: one maker each, different", "whole orders: several makers", "whole orders: at least one maker in common"] \
    + ["FIFO %s: same counterparty, closed as %s, opened as %s" % (w, c, o) for w in ("shares", "closing trades") for c, o in ROLES]
TOLS = ["exact price", "within 1 pp", "within 2 pp", "within 5 pp", "within 10 pp", "within 20 pp", "any price"]
WINDOWS = ["last 5", "last 10", "last 25", "last 50", "same slot (retrospective)"]
SPECS = [(w, t, "trades") for w in WINDOWS for t in TOLS] + [(w, t, "shares") for w in WINDOWS for t in TOLS] + [(w + ", full window only", t, "trades") for w in WINDOWS[:4] for t in TOLS]
G, X, O, E, XX, XO, XE, OO, OE, EE, RO, RE, ROO, ROE, REE = range(15)


def load(kind, specs):
    return sum(np.fromfile("ab/%s.%s.bin" % (b, kind)).reshape(5, 5, 22, specs, 15) for b in sys.argv[1:])


def margin(square, base, n):
    "Half-width of the interval of a ratio of two sums over n markets."
    return 1.96 * np.sqrt(np.maximum(square, 0) * n / np.maximum(n - 1, 1)) / base


def mean_margin(total, squares, n):
    return 1.96 * np.sqrt(np.maximum(squares / n - (total / n) ** 2, 0) / np.maximum(n - 1, 1))


def rate(s):
    r = s[O] / s[X]
    h = margin(s[OO] - 2 * r * s[XO] + r * r * s[XX], s[X], s[G])
    return {"observed_pct": 100 * r, "low": 100 * (r - h), "high": 100 * (r + h)}


def compare(s):
    r, e = s[O] / s[X], s[E] / s[X]; d = r - e; R = s[O] / s[E] if s[E] else np.nan
    h = margin(s[OO] - 2 * s[OE] + s[EE] - 2 * d * (s[XO] - s[XE]) + d * d * s[XX], s[X], s[G])
    k = margin(s[OO] - 2 * R * s[OE] + R * R * s[EE], s[E], s[G]) if s[E] else np.nan
    m = (s[RO] - s[RE]) / s[G]; mh = mean_margin(s[RO] - s[RE], s[ROO] - 2 * s[ROE] + s[REE], s[G])
    return {"expected_pct": 100 * e, "difference_pp": 100 * d, "difference_low": 100 * (d - h), "difference_high": 100 * (d + h), "ratio": R, "ratio_low": R - k, "ratio_high": R + k,
            "each_market_once_observed_pct": 100 * s[RO] / s[G], "each_market_once_expected_pct": 100 * s[RE] / s[G], "each_market_once_difference_low": 100 * (m - mh), "each_market_once_difference_high": 100 * (m + mh)}


def cells(data):
    for c, parts in CATS.items():
        total = data[parts].sum(axis=0)
        for p, v, s in np.ndindex(total.shape[:3]):
            if total[p, v, s, X] > 0: yield {"markets_group": c, "population": POPS[p], "view": VIEWS[v]}, (p, v, s), total


def table_a(a):
    for key, (p, v, s), total in cells(a):
        t = total[p, v, s]; h = mean_margin(t[RO], t[ROO], t[G])
        yield {**key, "measure": MEASURES[s], "comparisons": t[X], "markets": int(t[G]), **rate(t), "each_market_once_pct": 100 * t[RO] / t[G], "each_market_once_low": 100 * (t[RO] / t[G] - h), "each_market_once_high": 100 * (t[RO] / t[G] + h)}


def table_b(a, b):
    whole = {c: a[parts].sum(axis=0) for c, parts in CATS.items()}
    for key, (p, v, s), total in cells(b):
        t = total[p, v, s]; n = whole[key["markets_group"]][p, v, 0, X]
        yield {**key, "window": SPECS[s][0], "price": SPECS[s][1], "share_of": SPECS[s][2], "comparisons": t[X], "missing": n - t[X], "missing_pct": 100 * (1 - t[X] / n), "markets": int(t[G]), **rate(t), **compare(t)}


a, b = load("a", 15), load("b", 98)
pd.DataFrame(table_a(a)).round(5).to_csv("results/a_same_maker.csv", index=False)
pd.DataFrame(table_b(a, b)).round(5).to_csv("results/b_expected.csv.gz", index=False)
