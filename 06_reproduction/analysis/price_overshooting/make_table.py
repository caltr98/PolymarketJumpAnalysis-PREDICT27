"""Turn reversal.csv into the Markdown table for the repository.

Usage: make_table.py RESULTS_FOLDER"""
import csv
import sys

NAMES = {"all": "All moves", "had trades": "Previous slot had trades", "empty": "Previous slot empty", "80 and above": "80 or more"}
SPLITS = {"all": "%s", "previous_slot": "%s", "trades_in_slot": "Trades in the slot: %s", "starting_price": "Starting price: %s cents"}
HEAD = ["", "Jumps", "Old price (cents)", "New price (cents)", "Won (%)", "Reversed at settlement, jumps (%)", "Reversed, smaller moves (%)",
        "Jumps minus smaller moves (points)", "Reversed, jumps, usual error removed (%)", "Rise backed by wins, jumps (%)"]
INTRO = """# How much of a price move is reversed at settlement

Reversed at settlement: the share of a price move that the final result takes back, estimated by regression. A negative value means that the price did not go far enough.
Rise backed by wins: the plain average. 100% means that the new price was right on average, and less means that it went too far.
Prices and wins are those of the token whose price rose. Smaller moves are weighted to the jumps' mix of starting price, timing and market type.
Brackets give 95% intervals clustered by market.
"""


def read(path):
    with open(path) as file:
        rows = list(csv.DictReader(file))
    return {(r["category"], r["split"], r["group"], r["measure"], r["price_level"]): r for r in rows}


def number(value):
    """One decimal, and never "-0.0"."""
    return "%.1f" % (round(100 * value, 1) + 0)


def percent(row, kind, sign):
    """A slope of -0.20 means that 20% of the move was reversed, so slopes change sign here."""
    low, high = sorted(sign * float(row[kind + end]) for end in ("_low", "_high"))
    return "%s [%s, %s]" % (number(sign * float(row[kind])), number(low), number(high))


def cells(found, key):
    slope, net, share = (found[key + rest] for rest in (("slope", "as published"), ("slope", "usual error removed"), ("share_backed", "as published")))
    prices = [number(float(slope["jump_" + name])) for name in ("old_price", "new_price", "win_share")]
    reversed_ = [percent(slope, kind, -1) for kind in ("jump", "smaller", "difference")]
    return [f"{int(slope['jumps']):,}"] + prices + reversed_ + [percent(net, "jump", -1), percent(share, "jump", 1)]


def label(split, group):
    return SPLITS[split] % NAMES.get(group, group)


def section(found, category):
    keys = [key[:3] for key in found if key[0] == category and key[3:] == ("slope", "as published")]
    lines = ["| %s |" % " | ".join([label(*key[1:])] + cells(found, key)) for key in keys]
    return ["## " + category, "", "| %s |" % " | ".join(HEAD), "|---|" + "---:|" * (len(HEAD) - 1)] + lines + [""]


def main(folder):
    found = read(folder + "/reversal.csv")
    lines = [INTRO] + [line for category in dict.fromkeys(key[0] for key in found) for line in section(found, category)]
    with open(folder + "/reversal_table.md", "w", encoding="utf-8", newline="\n") as file:
        file.write("\n".join(lines))


if __name__ == "__main__":
    main(*sys.argv[1:])
