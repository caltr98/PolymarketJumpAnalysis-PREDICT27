"""Quick look at tests A and B. Usage: ab_quick.py BUCKET..."""
import sys
import numpy as np
A = ["same maker", "same maker, strictly next trade", "next equal size reverses", "orders: one same maker", "orders: different makers", "orders: several makers", "orders: share a maker"] + ["fifo %s, closed as %s, opened as %s" % (w, c, o) for w in ("shares", "events") for c in ("maker", "taker") for o in ("maker", "taker")]
nB = 98
load = lambda kind, n: sum(np.fromfile("ab/%s.%s.bin" % (k, kind)).reshape(5, 5, 22, n, 15) for k in sys.argv[1:]).sum(axis=0)
a, b = load("a", 15), load("b", nB)
for s, name in enumerate(A): print("%-52s n %12.0f  %6.2f%%  (no 0.02: %6.2f%%)" % (name, a[0, 0, s, 1], 100 * a[0, 0, s, 2] / a[0, 0, s, 1], 100 * a[1, 0, s, 2] / a[1, 0, s, 1]))
tol = "exact 1pp 2pp 5pp 10pp 20pp any".split()
for w, name in enumerate(["last 5", "last 10", "last 25", "last 50", "slot"]):
    for part, label in ((0, "count"), (35, "volume")):
        print(name, label, " ".join("%s %.1f/%.1f(%.0f%%)" % (tol[t], 100 * c[2] / c[1], 100 * c[3] / c[1], 100 * c[1] / a[0, 0, 0, 1]) for t in range(7) for c in [b[0, 0, part + w * 7 + t]]))
