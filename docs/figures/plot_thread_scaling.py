"""Render the README scaling figure from measured full-study trials."""
import json
from pathlib import Path

import matplotlib.pyplot as plt

directory = Path(__file__).resolve().parent
data = json.loads((directory.parent / "thread-scaling.json").read_text())
threads = sorted(map(int, data["medians_seconds"]))
baseline = data["medians_seconds"]["1"]
speedups = [data["speedup_by_threads"][str(t)] for t in threads]

fig, ax = plt.subplots(figsize=(7.4, 3.7), layout="constrained")
ax.plot(threads, speedups, color="#126073", marker="o", linewidth=2, label="Median speedup")
for t, speed in zip(threads, speedups):
    trials = [baseline / row["seconds"] for row in data["trials"] if row["threads"] == t]
    ax.vlines(t, min(trials), max(trials), color="#126073", linewidth=3, alpha=0.45,
              label="Range across four runs" if t == 1 else None)
    ax.annotate(f"{speed:.2f}×", (t, max(trials)), xytext=(0, 7), textcoords="offset points",
                ha="center", fontweight="bold")
ax.set(xlabel="C++ worker threads", ylabel="Speedup vs. one thread", xticks=threads,
       ylim=(0, max(baseline / r["seconds"] for r in data["trials"]) * 1.24),
       xlim=(0.5, 8.5), title="Full reserve study on a four-core Ryzen 3 5300U")
ax.grid(axis="y", alpha=0.2)
ax.spines[["top", "right"]].set_visible(False)
ax.legend(loc="lower right", frameon=False)
fig.savefig(directory / "thread-scaling.png", dpi=180)
