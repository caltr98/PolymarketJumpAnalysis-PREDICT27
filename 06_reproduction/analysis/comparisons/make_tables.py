"""Turn the two result files into the Markdown tables for the repository.

Usage: make_tables.py RESULTS_FOLDER"""
import sys
from pathlib import Path
import duckdb

CATEGORIES = ["All", "Non-sports, non-crypto", "Sports & esports", "Crypto (excl. 5/15 min)", "5/15-min crypto"]
METRICS = {"brier_before": "Mean Brier before", "brier_after": "Mean Brier after", "brier_change": "Mean change",
           "improved_share": "Moves that improve", "old_price": "Rising token, old price (cents)",
           "new_price": "Rising token, new price (cents)", "win_share_minus_new_price": "Win share minus new price (points)"}


def number(metric, value):
    if metric.startswith("brier"):
        return "%.4f" % value
    return "%.2f%s" % (100 * value, "%" if metric == "improved_share" else "")


def interval(metric, value, low, high):
    return "%s [%s, %s]" % tuple(number(metric, v).rstrip("%") for v in (value, low, high))


def brier_rows(db, category):
    rows = db.execute("SELECT metric, comparison, jump, non_jump, difference, difference_low95, difference_high95 FROM brier WHERE category = ?", [category]).fetchall()
    found = {(r[0], r[1]): r[2:] for r in rows}
    for metric, label in METRICS.items():
        raw, matched = found[metric, "raw"], found[metric, "matched"]
        yield "| %s | %s | %s | %s | %s |" % (label, number(metric, raw[0]), number(metric, raw[1]), number(metric, matched[1]), interval(metric, *matched[2:]))


def brier_table(db):
    lines = ["# Jumps and price moves below the jump threshold", ""]
    for category in CATEGORIES:
        counts = db.execute("SELECT max(jumps), max(non_jumps), min(non_jumps), max(jumps_without_match) FROM brier WHERE category = ?", [category]).fetchone()
        lines += ["## " + category, "", "%s jumps, %s non-jumps (%s in the matched comparison), %s jumps without a match." % tuple(f"{n:,}" for n in counts), "",
                  "| | Jumps | Non-jumps, raw | Non-jumps, matched | Jumps minus matched non-jumps (shares and prices in points) [95% interval] |", "|---|---:|---:|---:|---:|"]
        lines += [*brier_rows(db, category), ""]
    return "\n".join(lines)


LABELS = {"same_market_published": "Published: all same-market non-jump slots", "same_market_same_trades": "Same market, same number of trades",
          "nearest_published": "Published: nearest non-jump slot", "nearest_without_shared_returns": "Nearest, without pairs sharing one return"}
CIRCULAR = """SELECT comparison, trades_in_slot, jumps, jumps_without_match, jump_pct, non_jump_pct, gap_points, gap_low95, gap_high95,
       mean_trades_jump, mean_trades_non_jump FROM circular WHERE category = ?"""


def circular_table(db):
    lines = ["# Circular returns in slots with similar numbers of trades", ""]
    for category in CATEGORIES:
        lines += ["## " + category, "", "| Comparison | Trades in slot | Jumps | Jumps without a match | Jump slots | Non-jump slots | Gap, points [95% interval] | Mean trades, jump / non-jump |", "|---|---|---:|---:|---:|---:|---:|---:|"]
        lines += ["| %s | %s | %s | %s | %.2f%% | %.2f%% | %.2f [%.2f, %.2f] | %.1f / %.1f |" % (LABELS[r[0]], r[1], f"{r[2]:,}", f"{r[3]:,}", *r[4:]) for r in db.execute(CIRCULAR, [category]).fetchall()] + [""]
    return "\n".join(lines)


def main(folder):
    db = duckdb.connect()
    db.read_csv(str(folder / "brier_comparison.csv")).create_view("brier")
    db.read_csv(str(folder / "circular_by_trades.csv"), dtype={"trades_in_slot": "VARCHAR"}).create_view("circular")
    (folder / "brier_table.md").write_text(brier_table(db), encoding="utf-8")
    (folder / "circular_table.md").write_text(circular_table(db), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
