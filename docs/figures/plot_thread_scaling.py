"""Render the README comparison from measured complete-study trials."""
import json
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.ticker import ScalarFormatter

directory = Path(__file__).resolve().parent
fig, ax = plt.subplots(figsize=(8, 4.1), layout="constrained")
for filename, label, color, marker in [
    ("thread-scaling.json", "Ryzen 3 5300U · Windows", "#126073", "o"),
    ("ec2-thread-scaling.json", "Sydney c7i.2xlarge · Linux", "#aa4f18", "s"),
]:
    data = json.loads((directory.parent / filename).read_text())
    threads = sorted(map(int, data["medians_seconds"]))
    baseline = data["medians_seconds"]["1"]
    speedups = [data["speedup_by_threads"][str(t)] for t in threads]
    ax.plot(threads, speedups, color=color, marker=marker, linewidth=2, label=label)
    for t in threads:
        trials = [baseline / row["seconds"] for row in data["trials"] if row["threads"] == t]
        ax.vlines(t, min(trials), max(trials), color=color, linewidth=3, alpha=0.4)
ax.axvspan(8, 36, color="#677789", alpha=0.09)
ax.set_xscale("log", base=2)
ax.set(xlabel="C++ worker threads", ylabel="Speedup vs. same host at one thread",
       xticks=[1, 2, 4, 8, 16, 32], xlim=(0.86, 36), ylim=(0, None),
       title="Full reserve study · median speedup and observed run range")
ax.xaxis.set_major_formatter(ScalarFormatter())
ax.grid(axis="y", alpha=0.2)
ax.spines[["top", "right"]].set_visible(False)
ax.legend(loc="lower right", frameon=False)
fig.savefig(directory / "thread-scaling.png", dpi=180)
