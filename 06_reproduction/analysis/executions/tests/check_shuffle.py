"""Separate check of the detector and the shuffles, by brute force over every pair and triple of trades, on the smaller of the 300 check markets."""
import collections, csv, itertools, sys
LIMIT = int(sys.argv[1])
data = collections.defaultdict(list)
for r in csv.DictReader(open("dump.csv")):
    data[int(r["market"]), int(r["rule"])].append({k: int(v) for k, v in r.items()})


def flow(t):
    "Wallet that loses exposure to the first outcome, wallet that gains it."
    return (t["taker"], t["maker"]) if t["up"] else (t["maker"], t["taker"])


def closes(trades, exact):
    net = collections.Counter()
    for t in trades:
        a, b = flow(t); net[a] -= t["q"]; net[b] += t["q"]
    worst = max(abs(v) for v in net.values())
    return worst == 0 if exact else 100 * len(trades) * worst <= sum(t["q"] for t in trades)


def token_changes(t):
    "Outcome tokens per wallet: (wallet, token) -> change of sign."
    a, b = flow(t)
    return {0: {(a, 1): -1, (b, 1): 1}, 1: {(a, 2): 1, (b, 2): -1}, 2: {(a, 2): 1, (b, 1): 1}, 3: {(a, 1): -1, (b, 2): -1}}.get(t["kind"])


def follows_token(trades):
    "Tokens come back in time order: everybody ends flat, and only the first sender may start from tokens held before."
    now, low = collections.Counter(), collections.Counter()
    for t in trades:
        change = token_changes(t)
        if change is None: return False
        for k, v in change.items(): now[k] += v; low[k] = min(low[k], now[k])
    kinds = [t["kind"] for t in trades]
    orderly = not set(kinds) & {2, 3} or (kinds[0] == 2 and kinds[1] < 2 and kinds[2] == 3)
    return orderly and not any(now.values()) and sum(v < 0 for v in low.values()) <= 1


def members(trades, exact):
    found, pairs = set(), set()
    for a, b in itertools.combinations(trades, 2):
        if {a["maker"], a["taker"]} == {b["maker"], b["taker"]} and closes((a, b), exact): pairs.add((a["i"], b["i"])); found |= {a["i"], b["i"]}
    for c in itertools.combinations(trades, 3):
        wallets = {w for t in c for w in flow(t)}
        if len(wallets) > 3 or not closes(c, exact) or any((x["i"], y["i"]) in pairs for x, y in itertools.combinations(c, 2)): continue
        if len(wallets) == 2 or follows_token(c): found |= {t["i"] for t in c}
    return found


tested = collections.Counter(); wrong = 0
for (market, rule), t in data.items():
    base = data[market, -1]
    fixed = [lambda x: (x["end"], x["up"], x["q"], x["price"]), lambda x: (x["end"], x["up"], x["q"]), lambda x: (x["end"], x["up"])]
    if rule >= 0:
        before, after = collections.defaultdict(list), collections.defaultdict(list)
        for x in t: before[fixed[rule](x)].append(x["original"]); after[fixed[rule](x)].append(x["maker"])
        assert all(sorted(before[k]) == sorted(after[k]) for k in before) and not any(x["maker"] == x["taker"] for x in t)
        tested["shuffles"] += 1; tested["moved"] += sum(x["maker"] != x["original"] for x in t)
    if len(t) > LIMIT: continue
    exact, near = members(t, True), members(t, False)
    for x in t:
        want = (x["i"] in exact or x["i"] in near, x["i"] in exact); got = (bool(x["mark"] & 127), bool(x["mark"] & 0b1010101))
        tested["trades", rule] += 1; tested["returns", rule] += want[0]; wrong += want != got
print("checked", dict(tested), "disagreements", wrong)
