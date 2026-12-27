"""Summaries and charts of the settings grid. Nothing is selected: every combination counts once.

Usage: summarise_grid.py RESULTS_FOLDER"""
import os
import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

FOLDER = sys.argv[1]
BRIER = {"threshold_shift": ("Jump threshold", 0), "smallest_non_jump": ("Smallest non-jump", 0), "after_empty_slots": ("Moves after empty slots", "kept"),
         "price_bin_cents": ("Starting-price groups", 10), "matched_on": ("Matched on", "price+type+date"), "weight": ("Weight", "move")}
CIRCULAR = {"threshold_shift": ("Jump threshold", 0), "slots_matched_on": ("Slots matched on", "trades, 5 groups"), "closure": ("Closure rule", "within 1%"),
            "comparison_period": ("Comparison period", "any time"), "comparison_slots": ("Comparison slots", "all non-jump slots"), "weight": ("Weight", "jump")}
UNITS = {"threshold_shift": "{:+d} points", "smallest_non_jump": "at least {} points", "price_bin_cents": "{} cents"}
plt.rcParams.update({"font.size": 12, "pdf.fonttype": 42, "axes.spines.top": False, "axes.spines.right": False})


def base_rows(grid, settings):
    """Combinations that differ from the previous run in at most one setting."""
    differs = sum((grid[k] != base).astype(int) for k, (_, base) in settings.items())
    return grid[differs == 0].iloc[0], grid[differs == 1]


def changed(row, settings):
    key = next(k for k, (_, base) in settings.items() if row[k] != base)
    return settings[key][0], UNITS.get(key, "{}").format(row[key])


def overview(grid, settings):
    base, _ = base_rows(grid, settings); gap = grid.gap_points
    print(f"combinations {len(grid)}, missing {gap.isna().sum()}, positive {(gap > 0).sum()}")
    print(f"previous settings {base.gap_points:.2f} (95% {base.gap_points-1.96*base.gap_se:.2f} to {base.gap_points+1.96*base.gap_se:.2f}); lowest {gap.min():.2f}, middle {gap.median():.2f}, highest {gap.max():.2f}")
    for name, row in [("lowest", grid.loc[gap.idxmin()]), ("highest", grid.loc[gap.idxmax()])]: print(name, {k: row[k] for k in settings}, round(row.gap_points, 2), "coverage %.3f" % (row.jumps / (row.jumps + row.jumps_without_match)))


def effects(grid, settings):
    """Mean result at each value of a setting, over all values of the other settings."""
    for key, (label, _) in settings.items():
        means = grid.groupby(key, sort=False).gap_points.mean(); print(f"{label}: spread {means.max()-means.min():.2f} |", ", ".join(f"{k}: {v:.2f}" for k, v in means.items()))


def one_change(grid, settings):
    base, near = base_rows(grid, settings)
    rows = [("Previous settings", "", base)] + [(*changed(r, settings), r) for _, r in near.iterrows()]
    table = pd.DataFrame([{"setting": a, "value": b, "gap": r.gap_points, "low": r.gap_points - 1.96 * r.gap_se, "high": r.gap_points + 1.96 * r.gap_se, "jump": r.iloc[jump_column(grid)], "non_jump": r.iloc[jump_column(grid) + 1],
                           "jumps": r.jumps, "without": r.jumps_without_match} for a, b, r in rows])
    order = ["Previous settings"] + [v[0] for v in settings.values()]; return table.sort_values("setting", key=lambda s: s.map(order.index), kind="stable")


def jump_column(grid):
    return next(i for i, c in enumerate(grid.columns) if c in ("jump_improved_pct", "jump_pct"))


def chart(grid, settings, name, xlabel):
    table = one_change(grid, settings); y = np.arange(len(table))[::-1]
    fig, (top, ax) = plt.subplots(2, 1, figsize=(8.2, 2.1 + .3 * len(table)), sharex=True, height_ratios=[1.5, .3 * len(table)], layout="constrained")
    top.hist(grid.gap_points, bins=60, color="#a9c6da"); top.set(yticks=[], title=f"All {len(grid):,} combinations"); top.spines["left"].set_visible(False)
    ax.errorbar(table.gap, y, xerr=[table.gap - table.low, table.high - table.gap], fmt="o", color="#397eaa", ms=5, capsize=2); ax.plot(table.gap.iloc[0], y[0], "o", color="#cb7026", ms=8)
    for a in (top, ax): a.axvline(table.gap.iloc[0], color="#cb7026", lw=1, ls="--"); a.axvline(0, color="#444", lw=.8)
    ax.set_yticks(y, [f"{s}: {v}" if v else s for s, v in zip(table.setting, table.value)]); ax.set(xlabel=xlabel, title="One setting changed at a time")
    for kind in ("png", "pdf"): fig.savefig(f"{FOLDER}/{name}.{kind}", dpi=130)


def report(file, settings, name, xlabel):
    grid = pd.read_csv(f"{FOLDER}/{file}.csv"); print("\n#####", file, len(grid)); every = grid[grid.category == "All"].reset_index(drop=True)
    overview(every, settings); effects(every, settings)
    for category, part in grid[grid.category != "All"].groupby("category"): print(f"{category}: {part.gap_points.min():.2f} to {part.gap_points.max():.2f}, positive {(part.gap_points > 0).sum()} of {part.gap_points.notna().sum()}")
    one_change(every, settings).to_csv(f"{FOLDER}/{name}_one_change.csv", index=False, float_format="%.4f"); print(one_change(every, settings).round(2).to_string(index=False)); chart(every, settings, name, xlabel)


if __name__ == "__main__":
    if os.path.exists(f"{FOLDER}/brier_grid.csv"): report("brier_grid", BRIER, "brier_settings", "Jumps minus non-jumps, improving moves (points)")
    report("circular_grid", CIRCULAR, "circular_settings", "Jump minus non-jump slots, circular returns (points)")
