# Quick look at one or more buckets of test C. Usage: c_quick.py DRAWS BUCKET...
import sys
import numpy as np
counts = np.dtype([("cell", "i8", (5, 3, 4, 4, 2, 11)), ("slot", "i8", (5, 3, 4, 5, 3)), ("markets", "i8", 5), ("share", "f8", (5, 2))])
names = "trades near exact pair pair= split split= tri tri= reversal moved".split()
total = sum(np.fromfile("c/%s.bin" % b, counts)["cell"].sum(axis=(1, 2, 3, 4, 5)) for b in sys.argv[2:])
slots = sum(np.fromfile("c/%s.bin" % b, counts)["slot"][:, :, :, :, 0].sum(axis=(1, 3)) for b in sys.argv[2:])
D = int(sys.argv[1])
rows = {"observed": slice(0, 1), "same price": slice(1, 1 + D), "same size": slice(1 + D, 1 + 2 * D), "same side": slice(1 + 2 * D, 1 + 3 * D)}
for r, s in rows.items():
    t = total[s].mean(axis=0); j = slots[s].mean(axis=0)
    print(r.ljust(11), " ".join("%s %.3f%%" % (n, 100 * x / t[0]) for n, x in zip(names[1:], t[1:])), "| flagged slots: other %.2f%% jump %.2f%%" % (100 * j[0, 1] / j[0, 0], 100 * j[1:, 1].sum() / j[1:, 0].sum()))
