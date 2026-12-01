#!/usr/bin/env python3
"""Merges the PostgreSQL and MongoDB benchmark results into tables and charts.

Usage (from the repo root, after both benchmarks ran on the SAME machine):
    python benchmark/run_all.py                 # 5 runs of both, then this script
    python benchmark/compare.py                 # reads and writes results/
    python benchmark/compare.py path/to/dir     # another results folder

Reads the runs in results/runs/<n>/ if present (written by run_all.py), otherwise
the single run in results/: postgres_results.csv, mongo_results.csv,
postgres_load.csv, mongo_load.csv.

Each query's value is the median over the runs of its per-run p50; error bars
span the fastest to the slowest run. Charts are overwritten on every run. They
carry no footnote (made for slides): the method is stated on the Experiments slide.

Writes:  comparison.csv           per size and query: median p50 of both, min/max, faster, ratio
         charts/query_times.png   p50 per query at the largest size
         charts/scaling.png       p50 per query vs data size (one panel per query)
         charts/slides/*.png      the same results for the slides: one shape that fills the slide
                                  under its title, no chart title, large text (query_times,
                                  scaling = Q1/Q2/Q5/Q6, writes = Q7/Q8 + load + storage)
         charts/load_storage.png  bulk load time and storage (data + indexes) per size
"""

import csv
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "results"
CHART_DIR = RESULTS_DIR / "charts"

QUERY_NAMES = {
    "Q1": "Full profile by username",
    "Q2": "Users in city with interest",
    "Q3": "Users by company",
    "Q4": "Top-5 interests per country",
    "Q5": "Full-text search",
    "Q6": "Nearby users (10 km)",
    "Q7": "Update interest + counters",
    "Q8": "Insert a full profile",
}
HEAVY = ["Q4", "Q5"]  # tens of ms: own panel, so the ~1 ms queries stay readable

# validated categorical slots 1-2 (light mode) and chart chrome
COLORS = {"postgresql": "#2a78d6", "mongodb": "#eb6834"}
LABELS = {"postgresql": "PostgreSQL", "mongodb": "MongoDB"}
SURFACE, INK, INK_2, MUTED, GRID, AXIS = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"],
    "font.size": 10,
    "figure.facecolor": SURFACE,
    "axes.facecolor": SURFACE,
    "axes.edgecolor": AXIS,
    "axes.labelcolor": INK_2,
    "axes.titlecolor": INK,
    "axes.titlesize": 11,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "axes.grid.axis": "y",
    "axes.axisbelow": True,
    "grid.color": GRID,
    "grid.linewidth": 0.8,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "xtick.labelcolor": INK_2,
    "ytick.labelcolor": INK_2,
    "legend.frameon": False,
    "savefig.dpi": 200,
    "savefig.bbox": "tight",
})


def read_csv(run_dir, name):
    path = run_dir / name
    if not path.exists():
        sys.exit(f"missing {path}: run benchmark/bench_postgres.py and benchmark/bench_mongo.py first")
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def size_label(size):
    return f"{size // 1000}K"


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def run_dirs():
    runs_root = RESULTS_DIR / "runs"
    runs = sorted((p for p in runs_root.iterdir() if p.is_dir()), key=lambda p: p.name) \
        if runs_root.exists() else []
    return runs or [RESULTS_DIR]


def load_results(dirs):
    """p50[(db, size, query)] = (median, min, max) over the runs; loads[(db, size)][field] = median."""
    samples = defaultdict(list)
    load_samples = defaultdict(lambda: defaultdict(list))
    for d in dirs:
        for name in ("postgres_results.csv", "mongo_results.csv"):
            for r in read_csv(d, name):
                samples[(r["db"], int(r["size"]), r["query"])].append(float(r["p50_ms"]))
        for name in ("postgres_load.csv", "mongo_load.csv"):
            for r in read_csv(d, name):
                for field, value in r.items():
                    if field not in ("db", "size"):
                        load_samples[(r["db"], int(r["size"]))][field].append(float(value))
    p50 = {k: (statistics.median(v), min(v), max(v)) for k, v in samples.items()}
    loads = {k: {f: statistics.median(v) for f, v in fields.items()} for k, fields in load_samples.items()}
    sizes = sorted({s for (_, s, _) in p50})
    return p50, loads, sizes


def comparison_rows(p50, sizes):
    rows = []
    for size in sizes:
        for q, name in QUERY_NAMES.items():
            pg, mg = p50.get(("postgresql", size, q)), p50.get(("mongodb", size, q))
            if pg is None or mg is None:
                continue
            faster = "postgresql" if pg[0] < mg[0] else "mongodb"
            rows.append({
                "size": size, "query": q, "name": name,
                "postgres_p50_ms": round(pg[0], 3), "postgres_min_ms": pg[1], "postgres_max_ms": pg[2],
                "mongo_p50_ms": round(mg[0], 3), "mongo_min_ms": mg[1], "mongo_max_ms": mg[2],
                "faster": faster, "ratio": round(max(pg[0], mg[0]) / min(pg[0], mg[0]), 2),
            })
    return rows


def print_tables(rows, loads, sizes, n_runs):
    for size in sizes:
        print(f"\n=== {size:,} profiles (p50 ms, median of {n_runs} run(s), range fastest-slowest) ===")
        print(f"{'':<4}{'query':<30}{'PostgreSQL':>22}{'MongoDB':>22}   faster")
        for r in (r for r in rows if r["size"] == size):
            pg = f"{r['postgres_p50_ms']:.2f} ({r['postgres_min_ms']:.2f}-{r['postgres_max_ms']:.2f})"
            mg = f"{r['mongo_p50_ms']:.2f} ({r['mongo_min_ms']:.2f}-{r['mongo_max_ms']:.2f})"
            # ratio from the medians, not from the already-rounded r['ratio'], so the text
            # matches the chart labels (1.454 -> 1.5x, not 1.45 -> 1.4x)
            ratio = (max(r["postgres_p50_ms"], r["mongo_p50_ms"])
                     / min(r["postgres_p50_ms"], r["mongo_p50_ms"]))
            print(f"{r['query']:<4}{r['name']:<30}{pg:>22}{mg:>22}   {LABELS[r['faster']]} {ratio:.1f}x")
    print(f"\n=== load and storage (median of {n_runs} run(s)) ===")
    print(f"{'size':>8}{'':2}{'load PG':>9}{'load Mongo':>12}{'storage+idx PG':>16}{'storage+idx Mongo':>19}")
    for size in sizes:
        pg, mg = loads.get(("postgresql", size)), loads.get(("mongodb", size))
        if pg and mg:
            print(f"{size:>8,}  {pg['load_s']:>7.2f} s{mg['load_s']:>10.2f} s"
                  f"{pg['storage_mb'] + pg['index_mb']:>13.1f} MB{mg['storage_mb'] + mg['index_mb']:>16.1f} MB")


def write_comparison(rows):
    path = RESULTS_DIR / "comparison.csv"
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------
def spread(stats):
    """matplotlib yerr from [(median, min, max), ...]"""
    return [[m - lo for m, lo, _ in stats], [hi - m for m, _, hi in stats]]


def grouped_bars(ax, groups, stats, width=0.38):
    """stats: {db: [(median, min, max) per group]}. Surface-colored edges leave a gap between bars."""
    xs = range(len(groups))
    for i, db in enumerate(COLORS):
        offset = (i - 0.5) * width
        ax.bar([x + offset for x in xs], [s[0] for s in stats[db]], width, color=COLORS[db],
               label=LABELS[db], edgecolor=SURFACE, linewidth=1.5,
               yerr=spread(stats[db]), error_kw={"ecolor": INK_2, "elinewidth": 1, "capsize": 3})
    ax.set_xticks(list(xs), groups)
    ax.tick_params(axis="x", length=0)


def annotate_winner(ax, groups, stats, fontsize=8.5):
    """One label per group: which database is faster (by median), and by how much."""
    for x, _ in enumerate(groups):
        pg, mg = stats["postgresql"][x][0], stats["mongodb"][x][0]
        top = max(stats["postgresql"][x][2], stats["mongodb"][x][2])
        ratio = max(pg, mg) / min(pg, mg)
        text = "tie" if ratio < 1.15 else f"{'PG' if pg < mg else 'Mongo'} {ratio:.1f}x"
        ax.annotate(text, (x, top), xytext=(0, 4), textcoords="offset points",
                    ha="center", va="bottom", fontsize=fontsize, color=INK_2)
    ax.margins(y=0.15)


def save(fig, name):
    path = CHART_DIR / name
    try:
        fig.savefig(path)
    except OSError as e:  # Windows locks a PNG that is open in an image viewer
        sys.exit(f"cannot write {path} ({e.strerror}): close it in the image viewer and rerun")
    finally:
        plt.close(fig)
    return path


def chart_query_times(p50, size):
    light = [q for q in QUERY_NAMES if q not in HEAVY]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10, 3.8), gridspec_kw={"width_ratios": [3, 1]})
    for ax, qs, title in ((ax1, light, "Single-profile reads, searches and writes"),
                          (ax2, HEAVY, "Aggregation and text search")):
        stats = {db: [p50[(db, size, q)] for q in qs] for db in COLORS}
        grouped_bars(ax, qs, stats)
        annotate_winner(ax, qs, stats)
        ax.set_title(title, loc="left")
        ax.set_ylabel("median latency (ms)")
    ax1.legend(loc="upper left", ncols=2)
    fig.suptitle(f"Query latency at {size:,} profiles (lower is better)", x=0.01, ha="left",
                 fontsize=13, color=INK)
    fig.tight_layout()
    fig.subplots_adjust(top=0.82)
    return save(fig, "query_times.png")


def chart_scaling(p50, sizes):
    fig, axes = plt.subplots(2, 4, figsize=(12, 5.6))
    labels = [size_label(s) for s in sizes]
    for ax, (q, name) in zip(axes.flat, QUERY_NAMES.items()):
        for db, color in COLORS.items():
            stats = [p50[(db, s, q)] for s in sizes]
            ax.errorbar(labels, [s[0] for s in stats], yerr=spread(stats), color=color, linewidth=2,
                        marker="o", markersize=5, markeredgecolor=SURFACE, markeredgewidth=1.5,
                        elinewidth=1, capsize=2, label=LABELS[db])
        ax.set_title(f"{q} {name}", loc="left", fontsize=9.5)
        ax.set_ylim(bottom=0)
        ax.tick_params(axis="x", length=0)
    for ax in axes[:, 0]:
        ax.set_ylabel("median latency (ms)")
    fig.suptitle("How latency grows with the data (1K, 10K, 100K profiles)", x=0.01, ha="left",
                 fontsize=13, color=INK)
    fig.tight_layout()
    fig.subplots_adjust(top=0.86)
    fig.legend(*axes.flat[0].get_legend_handles_labels(), loc="upper right", ncols=2,
               bbox_to_anchor=(0.99, 1.0))
    return save(fig, "scaling.png")


# ---------------------------------------------------------------------------
# Slide versions: one shape for all (the free area under a one-line slide title,
# about 1700 x 760 px), no chart title (the slide has one), large text for a projector
# ---------------------------------------------------------------------------
SLIDE_DIR = CHART_DIR / "slides"
SLIDE_SIZE = (13.4, 6.0)
SLIDE_RC = {"font.size": 17, "axes.titlesize": 19, "axes.labelsize": 16, "xtick.labelsize": 16,
            "ytick.labelsize": 15, "legend.fontsize": 17}
SLIDE_LABEL = 15  # winner labels above the bars
# Q1 flat on both; Q2 and Q6 lines cross (MongoDB's indexes win as data grows); Q5 PostgreSQL wins
SLIDE_QUERIES = ["Q1", "Q2", "Q5", "Q6"]


def save_slide(fig, name):
    SLIDE_DIR.mkdir(parents=True, exist_ok=True)
    return save(fig, f"slides/{name}")


def slide_bars(ax, groups, stats):
    grouped_bars(ax, groups, stats, width=0.4)
    annotate_winner(ax, groups, stats, fontsize=SLIDE_LABEL)


def slide_query_times(p50, size):
    light = [q for q in QUERY_NAMES if q not in HEAVY]
    with plt.rc_context(SLIDE_RC):
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=SLIDE_SIZE, gridspec_kw={"width_ratios": [3, 1]})
        for ax, qs, title in ((ax1, light, "Single-profile reads, searches and writes"),
                              (ax2, HEAVY, "Aggregation and text search")):
            slide_bars(ax, qs, {db: [p50[(db, size, q)] for q in qs] for db in COLORS})
            ax.set_title(title, loc="left")
            ax.set_ylabel("median latency (ms)")
        ax1.legend(loc="upper left", ncols=2)
        fig.tight_layout()
        return save_slide(fig, "query_times.png")


def slide_scaling(p50, sizes):
    labels = [size_label(s) for s in sizes]
    with plt.rc_context(SLIDE_RC):
        fig, axes = plt.subplots(2, 2, figsize=SLIDE_SIZE)
        for ax, q in zip(axes.flat, SLIDE_QUERIES):
            for db, color in COLORS.items():
                stats = [p50[(db, s, q)] for s in sizes]
                ax.errorbar(labels, [s[0] for s in stats], yerr=spread(stats), color=color,
                            linewidth=3, marker="o", markersize=9, markeredgecolor=SURFACE,
                            markeredgewidth=1.5, elinewidth=1.2, capsize=4, label=LABELS[db])
            ax.set_title(f"{q} {QUERY_NAMES[q]}", loc="left")
            ax.set_ylim(bottom=0)
            ax.tick_params(axis="x", length=0)
        for ax in axes[:, 0]:
            ax.set_ylabel("median (ms)")
        fig.tight_layout()
        fig.subplots_adjust(top=0.88, hspace=0.5)
        fig.legend(*axes.flat[0].get_legend_handles_labels(), loc="upper right", ncols=2,
                   bbox_to_anchor=(0.99, 1.02))
        return save_slide(fig, "scaling.png")


def slide_writes(p50, loads, sizes):
    """Q7/Q8 at the largest size, bulk load and storage per size."""
    size, labels = sizes[-1], [size_label(s) for s in sizes]

    def per_size(fn):  # loads hold medians only
        return {db: [(v, v, v) for v in (fn(loads[(db, s)]) for s in sizes)] for db in COLORS}

    with plt.rc_context(SLIDE_RC):
        fig, axes = plt.subplots(1, 3, figsize=SLIDE_SIZE)
        panels = [
            (["Q7", "Q8"], {db: [p50[(db, size, q)] for q in ("Q7", "Q8")] for db in COLORS},
             f"Update (Q7), insert (Q8) at {size_label(size)}", "median latency (ms)"),
            (labels, per_size(lambda r: r["load_s"]), "Bulk load", "seconds"),
            (labels, per_size(lambda r: r["storage_mb"] + r["index_mb"]), "Disk (data + indexes)", "MB"),
        ]
        for ax, (groups, stats, title, unit) in zip(axes, panels):
            slide_bars(ax, groups, stats)
            ax.set_title(title, loc="left")
            ax.set_ylabel(unit)
        axes[1].legend(loc="upper left")  # the empty corner; on Q7/Q8 it covers the labels
        fig.tight_layout()
        return save_slide(fig, "writes.png")


def chart_load_storage(loads, sizes):
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10, 3.8))
    labels = [size_label(s) for s in sizes]

    def stats_of(fn):  # median only: storage is the same in every run
        return {db: [(v, v, v) for v in (fn(loads[(db, s)]) for s in sizes)] for db in COLORS}

    load = stats_of(lambda r: r["load_s"])
    storage = stats_of(lambda r: r["storage_mb"] + r["index_mb"])
    for ax, stats, title, unit in ((ax1, load, "Bulk load time", "seconds"),
                                   (ax2, storage, "Storage on disk (data + indexes)", "MB")):
        grouped_bars(ax, labels, stats)
        annotate_winner(ax, labels, stats)
        ax.set_title(title, loc="left")
        ax.set_ylabel(unit)
        ax.set_xlabel("profiles")
    ax1.legend(loc="upper left")
    fig.suptitle("Loading and storing the profiles (lower is better)", x=0.01, ha="left",
                 fontsize=13, color=INK)
    fig.tight_layout()
    return save(fig, "load_storage.png")


def main():
    dirs = run_dirs()
    p50, loads, sizes = load_results(dirs)
    rows = comparison_rows(p50, sizes)
    if not rows:
        sys.exit("no query appears in both result files")
    print_tables(rows, loads, sizes, len(dirs))

    CHART_DIR.mkdir(parents=True, exist_ok=True)
    written = [write_comparison(rows), chart_query_times(p50, sizes[-1]),
               chart_scaling(p50, sizes), chart_load_storage(loads, sizes),
               slide_query_times(p50, sizes[-1]), slide_scaling(p50, sizes),
               slide_writes(p50, loads, sizes)]
    print("\nwrote " + ", ".join(str(p.relative_to(RESULTS_DIR)) for p in written) + f" in {RESULTS_DIR}")


if __name__ == "__main__":
    main()
