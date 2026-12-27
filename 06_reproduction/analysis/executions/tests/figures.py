"""One PDF per figure, text at least 12 pt. Colours follow the paper: blue for observed, orange for expected or shuffled."""
import sys
import matplotlib as mpl; mpl.use("Agg")
import matplotlib.pyplot as plt, pandas as pd
OUT, BLUE, ORANGE, INK = "../results/", "#0072B2", "#D55E00", "#444444"
mpl.rcParams.update({"pdf.fonttype": 42, "font.family": "DejaVu Sans", "font.size": 12, "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": INK, "axes.axisbelow": True})
CATS = ["All markets", "5/15-min crypto", "Other crypto", "Sports and esports", "Other, incl. politics", "Politics and elections"]


def save(fig, name):
    fig.savefig(OUT + name + ".pdf", bbox_inches="tight"); fig.savefig(OUT + name + ".png", dpi=110, bbox_inches="tight"); plt.close(fig)


def pairs(rows, labels, xlabel, name, second):
    "Horizontal: observed and expected share on one line per row."
    fig, ax = plt.subplots(figsize=(7.5, 0.42 * len(rows) + 1.3)); y = range(len(rows))[::-1]
    ax.hlines(y, rows.expected_pct, rows.observed_pct, color="#bfc6c8", lw=2)
    ax.scatter(rows.expected_pct, y, s=60, marker="s", color=ORANGE, label=second, zorder=3)
    ax.scatter(rows.observed_pct, y, s=60, color=BLUE, label="Observed", zorder=3)
    ax.hlines(y, rows.low, rows.high, color=BLUE, lw=4, alpha=.45)
    ax.set_yticks(list(y), labels); ax.set_xlim(0, None); ax.set_xlabel(xlabel); ax.grid(axis="x", color="#dce4e7")
    ax.legend(loc="lower center", bbox_to_anchor=(.4, 1), ncol=2, frameon=False); save(fig, name)


def figures_ab():
    b = pd.read_csv(OUT + "b_expected.csv.gz"); b = b[(b.share_of == "trades") & (b.population == "all")]
    main = b[(b.window == "last 50") & (b.price == "within 1 pp")]; label = "Taker reversals facing the same maker (%)"
    cats = main[main["view"] == "all"].set_index("markets_group").loc[CATS]
    pairs(cats, CATS, label, "observed-vs-expected-by-category", "Expected from the maker's recent share")
    times = ["same block", "up to 1 s", "1-2 s", "2-5 s", "5-10 s", "10-30 s", "30-60 s", "1-5 min", "5 min-1 h", "1 h-1 day", "over 1 day"]
    rows = main[main.markets_group == "All markets"].set_index("view").loc[times]
    pairs(rows, [t[0].upper() + t[1:] for t in times], label, "observed-vs-expected-by-time", "Expected from the maker's recent share")


def bars(c, groups, column, ylabel, name):
    rules = ["same slot, side, size and price", "same slot, side and size", "same slot and side"]; shades = [ORANGE, "#E8935A", "#F4C6A8"]
    fig, ax = plt.subplots(figsize=(8.5, 4.2)); w = .2
    for g, group in enumerate(groups):
        r = c[c[column] == group].set_index("shuffled_within").loc[rules]
        values = [r.observed_pct.iloc[0]] + list(r.shuffled_pct)
        for k, (v, colour) in enumerate(zip(values, [BLUE] + shades)):
            ax.bar(g + (k - 1.5) * w, v, w * .9, color=colour, label=(["Observed"] + ["Makers shuffled within " + x for x in rules])[k] if g == 0 else None)
            ax.text(g + (k - 1.5) * w, v, "%.1f" % v, ha="center", va="bottom")
    ax.set_xticks(range(len(groups)), [g[0].upper() + g[1:] for g in groups]); ax.set_ylabel(ylabel)
    ax.legend(loc="lower center", bbox_to_anchor=(.5, 1), ncol=1, frameon=False); save(fig, name)


def figures_c():
    c = pd.read_csv(OUT + "c_shuffled.csv.gz"); c = c[(c.timing == "all") & (c.population == "all") & (c.closure != "exact") & (c.markets_group == "All markets")]
    bars(c[(c.unit == "slots")], ["non-jump slots", "adjacent-slot jumps", "jumps after a gap"], "slots", "Slots with a circular return (%)", "slots-observed-vs-shuffled")
    bars(c[(c.unit == "trades") & (c.slots == "all slots")], ["any circular return", "two trades", "split return"], "kind", "Trades in a circular return (%)", "trades-observed-vs-shuffled")


for part in sys.argv[1:]: {"ab": figures_ab, "c": figures_c}[part]()
