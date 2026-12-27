"""Print the headline table from market_makers.csv. Usage: table.py [FOLDER] [SOURCE] [CATEGORY] [SLOTS]"""
import csv
import sys

folder, source, category, slots = (sys.argv[1:] + [".", "reversals", "All", "all"][len(sys.argv) - 1:])
SIZES = ("all", "without 0.02", "only 0.02")
ROWS = [("Same maker on both legs", "same_maker"),
        ("... who also supplies both sides to other wallets", "whole period: 1+ other wallets on each side"),
        ("... already before the opening trade", "before: 1+ other wallets on each side"),
        ("... to 10 or more other wallets on each side", "whole period: 10+ other wallets on each side"),
        ("... to 100 or more other wallets on each side", "whole period: 100+ other wallets on each side"),
        ("... and was paid a rebate in that market that day", "rebate, same market, closing day"),
        ("... and rebate + both sides", "rebate, same market, closing day + both sides"),
        ("... and rebate + both sides before the opening trade", "rebate, same market, closing day + both sides before"),
        ("... and was ever paid a liquidity reward", "any liquidity reward since 28 April"),
        ("... and liquidity reward + both sides", "any liquidity reward since 28 April + both sides"),
        ("Neither wallet supplies both sides to others", "whole period: neither wallet on both sides"),
        ("Coverage: rebate record asked", "closing day: rebate record asked"),
        ("Coverage: payouts asked", "payouts of the wallet asked")]
with open(f"{folder}/market_makers.csv") as f:
    cells = {(r["criterion"], r["size"]): r for r in csv.DictReader(f) if (r["source"], r["category"], r["slots"]) == (source, category, slots)}
print(f"{source}, {category}, {slots} slots\n\n| Share of rows | " + " | ".join(SIZES) + " |\n|---|---:|---:|---:|")
print("| Rows | " + " | ".join(f"{int(cells['same_maker', s]['rows']):,}" for s in SIZES) + " |")
for label, name in ROWS: print(f"| {label} | " + " | ".join(f"{float(cells[name, s]['pct']):.2f}%" for s in SIZES) + " |")
