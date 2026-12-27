"""Exhaustive selection of width and threshold pairs on the jump-count grid."""
import numpy as np
import pandas as pd


def accepted_on_axis(points, counts, find):
    index, kind = find(points, counts)
    return (np.ones(len(points), dtype=bool) if kind == "flat" else points == points[index]), kind


def joint_grid(grid, find):
    counts = grid.pivot(index="slot_seconds", columns="cutoff_pp", values="jumps").sort_index().sort_index(axis=1)
    if counts.isna().any().any():
        raise ValueError("Incomplete width-threshold grid")
    return mark_candidates(counts, find)


def mark_candidates(counts, find):
    widths, thresholds = counts.index.to_numpy(), counts.columns.to_numpy()
    width_tests = [accepted_on_axis(widths, counts[t].to_numpy(), find) for t in thresholds]
    threshold_tests = [accepted_on_axis(thresholds, counts.loc[w].to_numpy(), find) for w in widths]
    return candidate_table(counts, width_tests, threshold_tests)


def candidate_table(counts, width_tests, threshold_tests):
    result = counts.stack().rename("jumps").reset_index()
    result["width_ok"] = np.column_stack([mask for mask, _ in width_tests]).ravel()
    result["threshold_ok"] = np.vstack([mask for mask, _ in threshold_tests]).ravel()
    result["selected"] = result.width_ok & result.threshold_ok
    return result


def unique_pair(candidates):
    selected = candidates.loc[candidates.selected, ["slot_seconds", "cutoff_pp"]]
    if len(selected) != 1:
        raise ValueError("Expected one jointly admissible pair; found %d" % len(selected))
    return tuple(selected.iloc[0].astype(int))
