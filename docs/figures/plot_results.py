"""Rebuild the README figures: python docs/figures/plot_results.py (matplotlib)."""
import ast
import csv
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter

HERE = Path(__file__).resolve().parent
DOCS = HERE.parent
BLUE, ORANGE = "#126782", "#ac4c18"


def style(ax):
    ax.spines[["right", "top"]].set_visible(False)
    ax.grid(axis="y", alpha=.2)
    ax.set_axisbelow(True)


def reserve_sweep():
    with (DOCS / "strong-reserve-stress.csv").open(newline="") as src:
        rows = list(csv.DictReader(src))
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.7), sharey=True, layout="constrained")
    for ax, minutes in zip(axes, ("45", "60")):
        cohort = [r for r in rows if r["minutes"] == minutes]
        factors = sorted({float(r["factor"]) for r in cohort})
        for margin, color, marker in [(17, BLUE, "o"), (30, ORANGE, "s")]:
            rates = []
            for factor in factors:
                cases = [r for r in cohort if float(r["factor"]) == factor]
                rates.append(sum(float(r[f"p95_{margin}"]) <= 2 for r in cases) / len(cases))
            ax.plot(factors, rates, marker=marker, color=color, label=f"{margin}% reserve",
                    fillstyle="none" if margin == 30 else "full", markersize=8)
        style(ax)
        ax.set(title=f"{minutes}-minute spike", xlabel="Output-length multiplier", ylim=(-.04, 1.08))
        ax.set_xticks(factors)
        ax.yaxis.set_major_formatter(PercentFormatter(1))
    axes[0].set_ylabel("Traces meeting 2s spike p95")
    axes[0].legend(loc="lower left", frameon=False)
    fig.savefig(HERE / "reserve-sweep.png", dpi=160)
    plt.close(fig)


def missed_phases():
    phases = [ast.literal_eval(line[line.index("{"):]) for line in
              (DOCS / "reserve35-results.txt").read_text().splitlines() if line.startswith("phase ")]
    queue = [p["queue-dependent"] / p["requests"] for p in phases]
    service = [(p["late"] - p["queue-dependent"]) / p["requests"] for p in phases]
    fig, ax = plt.subplots(figsize=(7.5, 3.2), layout="constrained")
    labels = ["First 15 min", "Minutes 15–30", "Minutes 30–45"]
    ax.barh(labels, queue, color=BLUE, label="Queue pushed latency over 2s")
    ax.barh(labels, service, left=queue, color=ORANGE, label="Service alone exceeded 2s")
    ax.invert_yaxis()
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_xlabel("Late arrivals as a share of all arrivals in that phase")
    ax.set_title("Eight missed traces at 35% reserve")
    ax.legend(loc="upper center", bbox_to_anchor=(.5, -.24), ncol=2, frameon=False, fontsize=9)
    ax.spines[["right", "top"]].set_visible(False)
    fig.savefig(HERE / "missed-phases.png", dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    reserve_sweep()
    missed_phases()
