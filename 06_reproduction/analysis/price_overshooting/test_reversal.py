"""Test reversal.py on made-up markets.

1. Known answer: jumps give back 25% of the move and smaller moves nothing.
2. Same numbers when every estimate is computed again from single moves, without the program's sums.
3. Same errors when whole markets, or whole events, are drawn again 300 times.

Usage: test_reversal.py EMPTY_FOLDER"""
import csv
import os
import sys

import duckdb
import numpy as np

import reversal

THRESHOLD = {5: 0.16, 60: 0.19, 1800: 0.17}
KINDS = [(0, 1800), (1, 1800), (2, 1800), (3, 5), (3, 60)]
TOO_FAR = {0: 0.3, 1: 0.0, 2: 0.1, 3: -0.1}
SLOT_COLUMNS = "market BIGINT, width INTEGER, t_close BIGINT, category VARCHAR, is_jump BOOLEAN, price DOUBLE, pricing_rows BIGINT"


def next_chance(rng, now):
    """Up or down by the same amount, so earlier chances say nothing more about the result."""
    size = rng.uniform(0.2, 0.5) if rng.random() < 0.3 else rng.uniform(0, 0.1)
    return now + rng.choice([-1, 1]) * min(size, 0.95 * min(now, 1 - now))


def random_path(rng, slots, too_far):
    """Prices that pass every true change by a fixed share, and stay unchanged in some slots."""
    chances = [rng.uniform(0.1, 0.9)]
    for _ in range(slots - 1):
        chances.append(next_chance(rng, chances[-1]))
    prices = np.clip(chances + too_far * np.diff(chances, prepend=chances[0]), 0.01, 0.99)
    return np.where(rng.random(slots) < 0.1, np.roll(prices, 1), prices), chances[-1]


def slot_rows(rng, market, category, width, prices):
    closes = np.cumsum(1 + rng.binomial(1, 0.3, len(prices)) * rng.integers(1, 5, len(prices))) * width
    jumps = np.abs(np.diff(prices, prepend=prices[0])) >= THRESHOLD[width] - 1e-6
    trades = rng.choice([1, 2, 4, 5, 12, 13, 49, 50, 90], len(prices))
    name = reversal.CATEGORIES[category]
    return [[market, width, int(t), name, bool(j), float(p), int(n)] for t, j, p, n in zip(closes, jumps, prices, trades)]


def random_market(rng, market):
    category, width = KINDS[market % 5]
    prices, chance = random_path(rng, rng.integers(2, 40), TOO_FAR[category])
    return slot_rows(rng, market, category, width, prices), int(rng.random() < chance)


def two_slot_market(rng, market):
    """One move. A jump gives back 25% of the move on average, a smaller move gives back nothing."""
    size, direction = rng.uniform(0.19, 0.5) if market % 2 else rng.uniform(0.005, 0.155), rng.choice([-1, 1])
    old = rng.uniform(0.01, 0.99 - size) if direction > 0 else rng.uniform(0.01 + size, 0.99)
    chance = old + direction * size * (0.75 if market % 2 else 1)
    return slot_rows(rng, market, *KINDS[market % 5], np.array([old, old + direction * size])), int(rng.random() < chance)


def write_parquet(folder, name, columns, rows):
    with open(f"{folder}/{name}.csv", "w", newline="") as file:
        csv.writer(file).writerows(rows)
    names = "{" + ", ".join("'%s': '%s'" % tuple(c.split()) for c in columns.split(", ")) + "}"
    duckdb.execute(f"COPY (SELECT * FROM read_csv('{folder}/{name}.csv', header=false, columns={names})) TO '{folder}/{name}.parquet'")


def make_study(folder, rng, make_market, markets):
    """Write the three input files. Two markets in a row share one event, and the scheduled date is a random slot close."""
    os.makedirs(folder)
    made = [make_market(rng, market) for market in range(markets)]
    write_parquet(folder, "part_000", SLOT_COLUMNS, [row for rows, _ in made for row in rows])
    write_parquet(folder, "activity", "market BIGINT, outcome INTEGER", [[m, result] for m, (_, result) in enumerate(made)])
    return made, write_catalogue(folder, rng, made)


def write_catalogue(folder, rng, made):
    ends = [rows[rng.integers(len(rows))][2] for rows, _ in made]
    write_parquet(folder, "ends", "id VARCHAR, seconds BIGINT, event_id VARCHAR", [[m, end, "e%d" % (m // 2)] for m, end in enumerate(ends)])
    duckdb.execute(f"COPY (SELECT id, to_timestamp(seconds) AS end_date, event_id FROM '{folder}/ends.parquet') TO '{folder}/catalogue.parquet'")
    return ends


def run_program(folder):
    os.makedirs(folder + "/results")
    reversal.main(folder, folder + "/activity.parquet", folder + "/catalogue.parquet", folder + "/results", 2)
    with open(folder + "/results/reversal.csv") as file:
        return list(csv.DictReader(file))


class SingleMoves:
    """Every slot and every move of the made-up markets, followed one by one."""

    def __init__(self, made, ends):
        self.moves, self.slots = [], []
        for (rows, result), end in zip(made, ends):
            self.follow(rows, result, end)
        self.moves, self.slots = np.array(self.moves), np.array(self.slots)

    def follow(self, rows, result, end):
        code = reversal.CATEGORIES.index(rows[0][3])
        for earlier, later in zip([None] + rows, rows):
            band = code * 10 + np.searchsorted(np.linspace(0, 1, 11)[1:-1], later[5])
            self.slots.append([later[0], band, result - later[5]])
            self.add_move(earlier, later, result, end, code, band)

    def add_move(self, earlier, later, result, end, code, band):
        if earlier is None or abs(later[5] - earlier[5]) <= 1e-6:
            return
        start = earlier[5] if later[5] > earlier[5] else 1 - earlier[5]
        self.moves.append([later[0], band, code, later[1], np.sign(later[2] - end), int(10 * (start + 1e-6)), later[2] - earlier[2] > later[1],
                           np.searchsorted([1, 4, 12, 49], later[6]), later[4], later[5] - earlier[5], result - later[5], start])

    def chosen(self, category, split, group):
        column = {"previous_slot": 6, "trades_in_slot": 7, "starting_price": 5}.get(split)
        rows = np.full(len(self.moves), True) if category is None else self.moves[:, 2] == category
        rows &= self.moves[:, 11] <= 1 - np.vectorize(THRESHOLD.get)(self.moves[:, 3]) + 1e-6
        return self.moves[rows if column is None else rows & (self.moves[:, column] == group)]

    def usual(self, copies):
        """Average of (final result - price) over the slots of each price band."""
        market, band = self.slots[:, 0].astype(int), self.slots[:, 1].astype(int)
        totals = np.bincount(band, copies[market] * self.slots[:, 2], 40)
        return totals / np.maximum(np.bincount(band, copies[market], 40), 1)

    def estimates(self, moves, copies, net):
        """Slope and share for jumps, then for smaller moves with the jumps' mix. Copies count the draws of each market."""
        strata = np.unique(moves[:, 2:6], axis=0, return_inverse=True)[1].ravel()
        drawn, is_jump = copies[moves[:, 0].astype(int)], moves[:, 8] == 1
        jumps, smaller = np.bincount(strata, drawn * is_jump), np.bincount(strata, drawn * ~is_jump)
        remaining = moves[:, 10] - (self.usual(copies)[moves[:, 1].astype(int)] if net else 0)
        return fit(moves, remaining, drawn * is_jump) + fit(moves, remaining, drawn * ~is_jump * (jumps / np.maximum(smaller, 1))[strata])


def fit(moves, remaining, weights):
    used, change = weights > 0, moves[:, 9]
    line = np.polyfit(change[used], remaining[used], 1, w=np.sqrt(weights[used]))
    return [line[0], 1 + np.sum(weights * np.sign(change) * remaining) / np.sum(weights * np.abs(change))]


def usable(moves):
    """A slope needs a few jumps and a few smaller moves."""
    return len(moves) > 0 and moves[:, 8].sum() > 5 and (moves[:, 8] == 0).sum() > 5


def check_values(single, table):
    """Every group with enough made-up moves, both measures, with and without the usual error."""
    copies = np.ones(int(single.slots[:, 0].max()) + 1)
    groups = [group for group in reversal.GROUPS if usable(single.chosen(*group))]
    largest = max(compare(single, table, copies, group, net) for group in groups for net in reversal.LEVEL)
    print("%d groups, largest difference from single moves %.1e" % (len(groups), largest))
    assert largest < 1e-8


def compare(single, table, copies, group, net):
    values = single.estimates(single.chosen(*group), copies, net)
    rows = [find(table, *group, measure, net) for measure in ("slope", "share_backed")]
    written = [float(row[kind]) for kind in ("jump", "smaller") for row in rows]
    return max(abs(a - b) for a, b in zip(values, written))


def find(table, category, split, group, measure, net):
    name = "All" if category is None else reversal.CATEGORIES[category]
    wanted = [name, split, reversal.SPLITS[split][group], measure, reversal.LEVEL[net]]
    return next(row for row in table if [row[k] for k in ("category", "split", "group", "measure", "price_level")] == wanted)


def redraw(rng, single, moves, net, markets, by_event):
    """Spread of the estimates when whole markets or whole events are drawn again."""
    size = 2 if by_event else 1
    draws = [np.repeat(np.bincount(rng.integers(markets // size, size=markets // size), minlength=markets // size), size) for _ in range(300)]
    values = np.array([single.estimates(moves, copies, net) for copies in draws])
    return np.column_stack((values, values[:, :2] - values[:, 2:])).std(axis=0, ddof=1)


def check_errors(rng, single, table, group, net, markets, by_event):
    spread = redraw(rng, single, single.chosen(*group), net, markets, by_event)
    rows, end = [find(table, *group, measure, net) for measure in ("slope", "share_backed")], "_event_high" if by_event else "_high"
    written = [(float(row[kind + end]) - float(row[kind])) / reversal.Z95 for kind in ("jump", "smaller", "difference") for row in rows]
    print(group, reversal.LEVEL[net], "by event" if by_event else "by market", "written / redrawn", np.round(np.array(written) / spread, 2))
    assert np.all(np.abs(np.array(written) / spread - 1) < 0.2)


def check_known_answer(folder, rng):
    make_study(folder, rng, two_slot_market, 60000)
    table = run_program(folder)
    slope, share = (find(table, None, "all", 0, measure, "") for measure in ("slope", "share_backed"))
    print("known answer: jumps %s, smaller moves %s" % tuple([round(float(row[kind]), 4) for row in (slope, share)] for kind in ("jump", "smaller")))
    assert all(inside(*pair) for pair in ((slope, "jump", -0.25), (slope, "smaller", 0), (share, "jump", 0.75), (share, "smaller", 1)))


def inside(row, kind, truth):
    """Within twice the 95% margin, so that a correct program almost never fails."""
    return abs(float(row[kind]) - truth) < 2 * (float(row[kind + "_high"]) - float(row[kind]))


def check_single_moves(folder, rng, markets):
    single = SingleMoves(*make_study(folder, rng, random_market, markets))
    table = run_program(folder)
    check_values(single, table)
    for group, net, by_event in (((None, "all", 0), "", False), ((0, "all", 0), "_net", False), ((0, "previous_slot", 1), "", False), ((3, "all", 0), "_net", True)):
        check_errors(rng, single, table, group, net, markets, by_event)


if __name__ == "__main__":
    generator = np.random.default_rng(20261224)
    check_known_answer(sys.argv[1] + "/known", generator)
    check_single_moves(sys.argv[1] + "/random", generator, 3000)
    print("test passed")
