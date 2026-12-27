"""How much of a price move is reversed at settlement, for jumps and for smaller moves.

Test of Moskowitz (2021), equation 5 of the working paper: regress (final result - new price) on
(new price - old price). A slope of -0.20 means that 20% of the move was reversed at settlement.
Prices are those of the first token of each market, in dollars per share. README.md lists the definitions.

Usage: reversal.py SLOTS_FOLDER ACTIVITY_FILE MARKETS_FILE OUTPUT_FOLDER THREADS"""
import csv
import sys
from glob import glob

import duckdb
import numpy as np

Z95 = 1.959963984540054
STRATA = 4 * 3 * 3 * 11
JUMP, SMALLER = "jump", "smaller"
CATEGORIES = ["Non-sports, non-crypto", "Sports & esports", "Crypto (excl. 5/15 min)", "5/15-min crypto"]
SPLITS = {
    "all": ["all"],
    "previous_slot": ["had trades", "empty"],
    "trades_in_slot": ["1", "2-4", "5-12", "13-49", "50+"],
    "starting_price": ["0-10", "10-20", "20-30", "30-40", "40-50", "50-60", "60-70", "70-80", "80 and above"],
}
GROUPS = [(c, split, g) for c in (None, 0, 1, 2, 3) for split, names in SPLITS.items() for g in range(len(names))]
LEVEL = {"": "as published", "_net": "usual error removed"}

# Right-closed price bands of the paper's November version: up to 10 cents is band 0, above 90 cents is band 9.
EDGES = enumerate(np.linspace(0, 1, 11)[1:-1])
BAND = "CASE " + " ".join("WHEN price <= CAST('%.17g' AS DOUBLE) THEN %d" % (edge, i) for i, edge in EDGES) + " ELSE 9 END"
CATEGORY = "CASE category " + " ".join("WHEN '%s' THEN %d" % (name, i) for i, name in enumerate(CATEGORIES)) + " ELSE error('category') END::INTEGER"

# Markets without an event identifier count as their own event. A missing scheduled date stops the run.
MARKETS = """CREATE TABLE markets AS
SELECT market, outcome, coalesce(end_date, error('no scheduled date')) AS end_date, row_number() OVER (ORDER BY market) - 1 AS position, dense_rank() OVER (ORDER BY event) - 1 AS event
FROM (SELECT a.market, a.outcome, m.end_date, coalesce(nullif(m.event_id, ''), 'market ' || a.market) AS event
      FROM '{activity}' a LEFT JOIN (SELECT try_cast(id AS BIGINT) AS market, end_date, event_id FROM '{markets}') m USING (market))"""

# The usual error is the average of (final result - price) over all non-empty slots at the same price.
USUAL_BY_MARKET = f"""CREATE TABLE usual_by_market AS
SELECT position, {CATEGORY} * 10 + {BAND} AS band, count(*) AS slots, sum(outcome - price) AS remaining
FROM read_parquet('{{slots}}/part_*.parquet') JOIN markets USING (market) GROUP BY ALL"""
USUAL = "CREATE TABLE usual AS SELECT band, sum(slots) AS slots, sum(remaining) / sum(slots) AS usual FROM usual_by_market GROUP BY band"
SURPRISE = """CREATE TABLE surprise AS
SELECT position, band, (m.remaining - m.slots * usual) / u.slots AS surprise FROM usual_by_market m JOIN usual u USING (band)"""

# A stratum joins category, slot width, slot close before, at or after the scheduled date, and starting price.
# Starting price 10 marks starts from which no jump is possible.
MOVES = f"""CREATE OR REPLACE TEMP TABLE moves AS
WITH slots AS (
  SELECT *, lag(price) OVER w AS old_price, t_close - lag(t_close) OVER w AS step
  FROM read_parquet({{files}}) WINDOW w AS (PARTITION BY market ORDER BY t_close)),
priced AS (
  SELECT *, price - old_price AS change, outcome - price AS remaining, sign(price - old_price) AS direction,
         CASE WHEN price > old_price THEN old_price ELSE 1 - old_price END AS start_price,
         CASE width WHEN 5 THEN 0.16 WHEN 60 THEN 0.19 ELSE 0.17 END AS threshold,
         {CATEGORY} AS category_code, CASE width WHEN 5 THEN 0 WHEN 60 THEN 1 ELSE 2 END AS width_code,
         sign(t_close - epoch(end_date))::INTEGER + 1 AS stage
  FROM slots JOIN markets USING (market) WHERE abs(price - old_price) > 1e-6),
grouped AS (
  SELECT *, CASE WHEN start_price > 1 - threshold + 1e-6 THEN 10 ELSE floor(10 * (start_price + 1e-6)) END::INTEGER AS starting_price
  FROM priced)
SELECT position, category_code * 10 + {BAND} AS band, ((category_code * 3 + width_code) * 3 + stage) * 11 + starting_price AS stratum,
       starting_price, (step > width)::INTEGER AS previous_slot,
       CASE WHEN pricing_rows = 1 THEN 0 WHEN pricing_rows <= 4 THEN 1 WHEN pricing_rows <= 12 THEN 2 WHEN pricing_rows <= 49 THEN 3 ELSE 4 END AS trades_in_slot,
       is_jump, change, remaining, direction, start_price
FROM grouped"""

# "gain" is the win minus the new price of the token whose price rose. "_net" leaves out the usual error.
SUMS = """SELECT {key}, stratum, starting_price, previous_slot, trades_in_slot, is_jump, count(*)::DOUBLE AS n,
       sum(direction) AS direction, sum(start_price) AS start_price, sum(abs(change)) AS rise,
       sum(change) AS change, sum(change * change) AS change_squared, sum(remaining) AS remaining,
       sum(change * remaining) AS change_remaining, sum(direction * remaining) AS gain,
       sum(remaining - usual) AS remaining_net, sum(change * (remaining - usual)) AS change_remaining_net,
       sum(direction * (remaining - usual)) AS gain_net
FROM moves JOIN usual USING (band) WHERE starting_price < 10 GROUP BY ALL"""


def add_rows(db, table, query):
    db.execute(f"CREATE TABLE IF NOT EXISTS {table} AS {query} LIMIT 0")
    db.execute(f"INSERT INTO {table} {query}")


def add_moves(db, files):
    """Every market lies in one file, so each batch of files can be summed on its own."""
    db.execute(MOVES.format(files=files))
    add_rows(db, "parts", SUMS.format(key="position"))
    add_rows(db, "cells", SUMS.format(key="band"))


def build(db, slots, activity, markets):
    for statement in (MARKETS.format(activity=activity, markets=markets), USUAL_BY_MARKET.format(slots=slots), USUAL, SURPRISE):
        db.execute(statement)
    files = sorted(glob(slots + "/part_*.parquet"))
    for first in range(0, len(files), 32):
        add_moves(db, files[first:first + 32])


def read_table(db, table):
    return db.execute("SELECT * FROM " + table).fetchnumpy()


class Study:
    """Sums per market (parts), the same sums per price band (cells), and each market's share in the usual errors."""

    def __init__(self, db):
        self.parts, self.cells, self.surprise = (read_table(db, name) for name in ("parts", "cells", "surprise"))
        self.event = read_table(db, "(SELECT event FROM markets ORDER BY position)")["event"]


def select(table, category, split, group):
    """Keep the rows of one category (None for all) and of one group of the split."""
    rows = np.full(len(table["n"]), True) if category is None else table["stratum"] // 99 == category
    if split != "all":
        rows &= table[split] == group
    return table if rows.all() else {name: column[rows] for name, column in table.items()}


def combine(table, effect):
    return sum(weight * table[name] for name, weight in effect.items())


def slope(mean, net):
    """Slope of (final result - new price) on (new price - old price), and one move's effect on it."""
    spread = mean["change_squared"] - mean["change"] ** 2
    value = (mean["change_remaining" + net] - mean["change"] * mean["remaining" + net]) / spread
    return value, slope_effect(mean["change"], mean["remaining" + net], value, spread, net)


def slope_effect(centre, remaining, value, spread, net):
    """(change - its mean) * (remaining - intercept - slope * change) / spread, written as weights on the sums."""
    intercept = remaining - value * centre
    effect = {"change_remaining" + net: 1, "change_squared": -value, "change": value * centre - intercept,
              "remaining" + net: -centre, "n": centre * intercept}
    return {name: weight / spread for name, weight in effect.items()}


def share_backed(mean, net):
    """(Win share - old price) / (new price - old price) for the token whose price rose, and one move's effect on it."""
    beyond = mean["gain" + net] / mean["rise"]
    return 1 + beyond, {"gain" + net: 1 / mean["rise"], "rise": -beyond / mean["rise"]}


class Comparison:
    """The jumps of one group, and the smaller moves weighted to the jumps' mix of strata."""

    def __init__(self, study, category, split, group):
        self.study = study
        self.parts, self.cells = (select(table, category, split, group) for table in (study.parts, study.cells))
        self.jumps, self.smaller = self.count(True), self.count(False)
        self.matched = np.where(self.smaller > 0, self.jumps, 0)

    def count(self, is_jump):
        return np.bincount(self.cells["stratum"], self.cells["n"] * (self.cells["is_jump"] == is_jump), STRATA)

    def smaller_weight(self):
        """Weight of one smaller move in each stratum: the stratum's share of the jumps, spread over its smaller moves."""
        share = self.matched / self.matched.sum()
        return np.divide(share, self.smaller, out=np.zeros(STRATA), where=self.smaller > 0)

    def weights(self, table, kind):
        if kind == JUMP:
            return np.where(table["is_jump"], 1 / self.jumps.sum(), 0)
        return np.where(table["is_jump"], 0, self.smaller_weight()[table["stratum"]])

    def means(self, kind):
        weights = self.weights(self.cells, kind)
        return {name: np.sum(weights * column) for name, column in self.cells.items()}

    def stratum_means(self, effect):
        smaller = combine(self.cells, effect) * ~self.cells["is_jump"]
        totals = np.bincount(self.cells["stratum"], smaller, STRATA)
        return np.divide(totals, self.smaller, out=np.zeros(STRATA), where=self.smaller > 0)

    def mix_effects(self, effect):
        """Markets also change the jumps' mix and each stratum's mean, as in the finished comparison."""
        stratum, is_jump = self.parts["stratum"], self.parts["is_jump"]
        weight = np.where(is_jump, 1 / self.matched.sum(), -self.smaller_weight()[stratum])
        return self.parts["n"] * weight * self.stratum_means(effect)[stratum]

    def move_effects(self, kind, effect):
        effects = self.weights(self.parts, kind) * combine(self.parts, effect)
        if kind == SMALLER:
            effects += self.mix_effects(effect)
        return np.bincount(self.parts["position"], effects, len(self.study.event))

    def usual_effects(self, kind, effect):
        """The usual errors are averages over slots, so a market moves the estimate through them as well."""
        cells, surprise = self.cells, self.study.surprise
        columns = {"remaining_net": "n", "change_remaining_net": "change", "gain_net": "direction"}
        exposure = sum(effect.get(name, 0) * cells[column] for name, column in columns.items())
        by_band = np.bincount(cells["band"], self.weights(cells, kind) * exposure, 40)
        return np.bincount(surprise["position"], by_band[surprise["band"]] * surprise["surprise"], len(self.study.event))

    def effects(self, kind, effect, net):
        """Each market's effect on one estimate. Their squares give the clustered error."""
        moves = self.move_effects(kind, effect)
        return moves - self.usual_effects(kind, effect) if net else moves

    def interval(self, value, effects):
        """Value, 95% interval clustered by market, and 95% interval clustered by event."""
        by_event = np.bincount(self.study.event, effects)
        margins = [Z95 * clustered_error(e) for e in (effects, by_event)]
        return [value] + [value + side * margin for margin in margins for side in (-1, 1)]

    def estimate(self, measure, net):
        (jump, jump_effect), (smaller, smaller_effect) = (measure(self.means(kind), net) for kind in (JUMP, SMALLER))
        of_jumps, of_smaller = self.effects(JUMP, jump_effect, net), self.effects(SMALLER, smaller_effect, net)
        pairs = (jump, of_jumps), (smaller, of_smaller), (jump - smaller, of_jumps - of_smaller)
        return [number for pair in pairs for number in self.interval(*pair)]

    def prices(self, kind):
        """Average old price, new price and win share of the token whose price rose."""
        mean = self.means(kind)
        new_price = mean["start_price"] + mean["rise"]
        return [mean["start_price"], new_price, new_price + mean["gain"]]

    def facts(self):
        counts = self.jumps.sum(), self.smaller[self.jumps > 0].sum(), self.jumps.sum() - self.matched.sum()
        return [int(count) for count in counts] + self.prices(JUMP) + self.prices(SMALLER)


def clustered_error(effects):
    clusters = np.count_nonzero(effects)
    return np.sqrt(np.sum(effects ** 2) * clusters / (clusters - 1))


def rows_of(study, category, split, group):
    comparison = Comparison(study, category, split, group)
    label = ["All" if category is None else CATEGORIES[category], split, SPLITS[split][group]]
    facts = comparison.facts()
    return [label + [measure.__name__, LEVEL[net]] + facts + comparison.estimate(measure, net)
            for measure in (slope, share_backed) for net in LEVEL]


def header():
    names = ["category", "split", "group", "measure", "price_level", "jumps", "smaller_moves", "jumps_without_match"]
    names += [f"{kind}_{price}" for kind in (JUMP, SMALLER) for price in ("old_price", "new_price", "win_share")]
    ends = ["", "_low", "_high", "_event_low", "_event_high"]
    return names + [who + end for who in (JUMP, SMALLER, "difference") for end in ends]


def write_results(study, path):
    with open(path, "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(header())
        for category, split, group in GROUPS:
            writer.writerows(rows_of(study, category, split, group))


def main(slots, activity, markets, output, threads):
    db = duckdb.connect(output + "/work.duckdb", config={"threads": int(threads), "memory_limit": "4GB"})
    build(db, slots, activity, markets)
    study = Study(db)
    db.close()
    write_results(study, output + "/reversal.csv")


if __name__ == "__main__":
    main(*sys.argv[1:])
