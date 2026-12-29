"""Recompute the README's DFT numbers and redraw its charts.

    pip install matplotlib
    python docs/make_charts.py
"""
import pathlib
import sys
from concurrent.futures import ProcessPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ATG_SSF import atpg, dft, testpoints  # noqa: E402
from ATG_SSF.netlist import load  # noqa: E402

CIRCUITS = {"s420": "iscas89", "s953": "iscas89", "s1196": "iscas89",
            "s5378": "iscas89", "c2670": "iscas85", "c7552": "iscas85"}
LINES = ["s420", "s953", "c2670"]
COUNTS = [16, 32, 64, 128, 256, 512, 1024, 2048, 4096]

INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"


def measure(name):
    circuit = load(ROOT / "benchmarks" / CIRCUITS[name] / f"{name}.bench")
    curve, total = dft.coverage_curve(circuit, COUNTS)
    _, history = testpoints.insert(circuit, 1024, observe=8, control=4)
    report = atpg.run(circuit, "dalg", 1000, 1024)
    testable = total - report.count("redundant") - report.count("aborted")
    percent = {n: 100 * hit / total for n, hit in curve}
    return name, percent, 100 * (total - history[-1]) / total, 100 * testable / total


def style(plt):
    plt.rcParams.update({"font.size": 11, "text.color": INK, "axes.labelcolor": MUTED,
                         "xtick.color": MUTED, "ytick.color": MUTED, "axes.edgecolor": GRID,
                         "svg.fonttype": "path", "svg.hashsalt": "atg"})


def clean(axes, grid):
    for side in ("top", "right", "left", "bottom"):
        axes.spines[side].set_visible(False)
    axes.grid(axis=grid, color=GRID, linewidth=0.8)
    axes.set_axisbelow(True)
    axes.tick_params(length=0)


def coverage_chart(plt, results):
    figure, axes = plt.subplots(figsize=(8, 4.4))
    for name, colour in zip(LINES, [BLUE, ORANGE, AQUA]):
        values = [results[name][0][n] for n in COUNTS]
        axes.plot(COUNTS, values, color=colour, linewidth=2, marker="o", markersize=5, label=name)
    ends = sorted((results[n][0][COUNTS[-1]], n) for n in LINES)
    placed = -100
    for value, name in ends:                        # keep the end labels apart
        placed = max(value, placed + 3.4)
        axes.annotate(name, (COUNTS[-1], placed), xytext=(9, 0), textcoords="offset points",
                      va="center", color=INK)
    axes.set_xscale("log", base=2)
    axes.set_xticks(COUNTS, [f"{n:,}" for n in COUNTS])
    axes.minorticks_off()
    axes.set_ylim(35, 100)
    axes.set_xlabel("pseudo-random tests applied")
    axes.set_ylabel("stuck-at coverage (%)")
    axes.set_title("LFSR coverage levels off well short of 100% on some circuits",
                   loc="left", fontsize=12, color=INK)
    axes.legend(frameon=False, loc="lower right")
    clean(axes, "y")
    return figure


def testpoint_chart(plt, results):
    figure, axes = plt.subplots(figsize=(8, 4.4))
    names = list(CIRCUITS)
    series = [("1,024 tests", BLUE, "o", lambda r: r[0][1024]),
              ("4,096 tests", ORANGE, "s", lambda r: r[0][4096]),
              ("1,024 tests + test points", AQUA, "D", lambda r: r[1])]
    for row, name in enumerate(names):
        values = [get(results[name]) for *_, get in series]
        axes.plot([min(values), max(values)], [row, row], color=GRID, linewidth=2, zorder=1)
        axes.plot([results[name][2]], [row], marker="|", markersize=18, color=MUTED,
                  linestyle="none", label="testable, no test points" if row == 0 else None)
    for (label, colour, marker, get), nudge in zip(series, [-0.16, 0.16, 0]):    # near-equal values stay visible
        axes.plot([get(results[n]) for n in names], [row + nudge for row in range(len(names))], marker=marker,
                  linestyle="none", markersize=9, color=colour, markeredgecolor="white",
                  markeredgewidth=1.5, label=label, zorder=3)
    axes.set_yticks(range(len(names)), names)
    axes.invert_yaxis()
    axes.set_xlim(83, 100.8)
    axes.set_xlabel("stuck-at coverage (%)")
    axes.set_title("Test points against simply running more tests", loc="left", fontsize=12, color=INK)
    axes.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.45, -0.16), ncol=2)
    clean(axes, "x")
    return figure


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    with ProcessPoolExecutor() as pool:
        results = {name: rest for name, *rest in pool.map(measure, CIRCUITS)}
    style(plt)
    out = ROOT / "docs" / "img"
    out.mkdir(parents=True, exist_ok=True)
    for name, chart in [("coverage", coverage_chart), ("testpoints", testpoint_chart)]:
        chart(plt, results).savefig(out / f"{name}.png", dpi=160, bbox_inches="tight")
    print("| Circuit | 1,024 tests | 4,096 tests | 1,024 + test points | Testable |")
    print("|---|---|---|---|---|")
    for name, (percent, points, testable) in results.items():
        print(f"| {name} | {percent[1024]:.2f} | {percent[4096]:.2f} | {points:.2f} | {testable:.2f} |")


if __name__ == "__main__":
    main()
