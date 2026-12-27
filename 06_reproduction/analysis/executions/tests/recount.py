"""Separate recount of tests A and B on the 300 check markets. Plain loops, no code shared with the C++ program."""
import collections, csv, sys
import numpy as np
from recount_types import FILL
WINDOWS, TOL = (5, 10, 25, 50), (0, 10000, 20000, 50000, 100000, 200000, 10**9)
data = np.fromfile("sample.bin", FILL)
A, B = collections.Counter(), {}


def test_a(market, f):
    last_size, last_any = {}, {}
    for j, x in enumerate(f):
        i = last_size.get((x.t, x.q))
        if i is not None:
            A["next equal"] += 1
            if f[i].up != x.up: A["reversals"] += 1; A["same"] += f[i].m == x.m; yield i, j
        i = last_any.get(x.t)
        if i is not None and f[i].up != x.up and f[i].q == x.q: A["strict"] += 1; A["strict same"] += f[i].m == x.m
        last_size[x.t, x.q] = last_any[x.t] = j


def orders(f):
    fills = collections.OrderedDict()
    for x in f:
        if x.bl >= 94968833 and x.th: fills.setdefault((x.t, x.th), []).append(x)
    last = {}
    for (t, _), v in fills.items():
        size, makers = sum(x.q for x in v), {x.m for x in v}
        before = last.get((t, size))
        if before and before[0] != v[0].up:
            A["orders"] += 1; A["orders share"] += bool(before[1] & makers)
            if len(makers) == len(before[1]) == 1: A["orders same"] += makers == before[1]
            else: A["orders several"] += 1
        last[t, size] = (v[0].up, makers)


def fifo(f):
    books = collections.defaultdict(collections.deque)
    for x in f:
        for owner, other, role, sign in ((x.m, x.t, "maker", 1 if x.up else -1), (x.t, x.m, "taker", -1 if x.up else 1)):
            book, left, done = books[owner], x.q, collections.Counter()
            while left and book and book[0][0] * sign < 0:
                size, who, opened = book.popleft(); part = min(left, abs(size)); left -= part
                done[opened] += part; done[opened, "same"] += part * (who == other)
                if part < abs(size): book.appendleft([size + sign * part, who, opened])
            if left: book.append([sign * left, other, role])
            for opened in ("maker", "taker"):
                if done[opened]:
                    A["fifo", role, opened, "shares"] += done[opened]; A["fifo", role, opened, "same"] += done[opened, "same"]
                    A["fifo", role, opened, "events"] += 1; A["fifo", role, opened, "rate"] += done[opened, "same"] / done[opened]


def share(found, maker, volume):
    weight = [x.q if volume else 1 for x in found]
    return sum(w for w, x in zip(weight, found) if x.m == maker) / sum(weight) if found else -1


def test_b(f, i, j):
    first, x = f[i], f[j]; price = round(x.price * 1e6); out = []
    side = [(k, y, abs(round(y.price * 1e6) - price)) for k, y in enumerate(f) if y.up == x.up and y.t != x.t]
    past = [[y for k, y, gap in side if k < j and gap <= tol] for tol in TOL]
    sets = [p[-w:] for w in WINDOWS for p in past] + [[y for k, y, gap in side if y.end == x.end and gap <= tol] for tol in TOL]
    out = [share(s, first.m, v) for v in (False, True) for s in sets]
    return out + [share(s, first.m, False) if len(s) == w else -1 for w, block in zip(WINDOWS, range(4)) for s in sets[7 * block:7 * block + 7]]


for market in np.unique(data["market"]):
    f = list(np.rec.array(data[data["market"] == market]))
    pairs = list(test_a(market, f)); orders(f); fifo(f)
    if len(f) <= int(sys.argv[1]): B.update({(int(market), i, j): test_b(f, i, j) for i, j in pairs})
    else: B.update({(int(market), i, j): test_b(f, i, j) for i, j in pairs[::max(1, len(pairs) // 20)]})

ours = np.fromfile("ab/sample.a.bin").reshape(5, 5, 22, 15, 15).sum(axis=0)[0, 0]
want = [("reversals", 0, 1), ("same", 0, 2), ("strict", 1, 1), ("strict same", 1, 2), ("next equal", 2, 1), ("reversals", 2, 2), ("orders", 3, 1), ("orders same", 3, 2), ("orders several", 5, 2), ("orders share", 6, 2)]
for r, role in enumerate(("maker", "taker")):
    for o, opened in enumerate(("maker", "taker")):
        k = 7 + 2 * r + o
        want += [(("fifo", role, opened, n), k + 4 * (n in ("events", "rate")), 1 + (n in ("same", "rate"))) for n in ("shares", "same", "events", "rate")]
for name, spec, col in want:
    mine = A[name] / (1e6 if name[0] == "fifo" and name[3] in ("shares", "same") else 1)
    print("%-45s %14.4f %14.4f %s" % (name, mine, ours[spec, col], "ok" if abs(mine - ours[spec, col]) < 1e-6 * max(1, mine) else "DIFFERENT"))
rows = {(int(r[0]), int(r[1]), int(r[2])): [float(v) for v in r[4:]] for r in csv.reader(open("ab/sample_sample.csv"))}
gap = [max(abs(a - b) for a, b in zip(v, rows[k])) for k, v in B.items()]
print("test B: %d of %d reversals recounted, 98 estimates each, largest gap %.2g" % (len(gap), len(rows), max(gap)))
