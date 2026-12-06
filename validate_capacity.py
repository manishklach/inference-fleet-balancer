"""Check additive safe rates on fresh Poisson traffic using the actual router."""
import json
from math import ceil
from pathlib import Path
from random import Random
from statistics import fmean

from latency_pool import LatencyPool
from queue_replay_example import SLOT, make_day, replay


def main():
    catalog = json.loads(Path(__file__).with_name("example_accelerators.json").read_text())
    pool = LatencyPool(catalog)
    jobs = [job for slot in make_day(Random(31415)) for job in slot]
    mean_output = fmean(job[2] for job in jobs)
    index = pool.lengths.index(128)
    for counts in [(2, 0, 0, 0, 0), (1, 1, 1, 1, 1)]:
        rate = sum(n * pool.safe_rates[c][index] for n, c in zip(counts, pool.chips))
        for load in (.8, 1.0):
            values = []
            for seed in range(10):
                rng = Random(31000 + seed)
                at = 0
                arrivals = []
                while (at := at + rng.expovariate(rate * load)) < SLOT:
                    _, inp, out = rng.choice(jobs)
                    arrivals.append((at, inp, max(1, round(out * 128 / mean_output))))
                _, lags = replay([arrivals], [(0, 0, 128)], [counts], chips=pool.chips)
                # Exclude the initial minute on the same clock for each mix.
                measured = sorted(lag for job, lag in zip(arrivals, lags) if job[0] >= 60)
                values.append(measured[ceil(.95 * len(measured)) - 1])
            print(counts, f"{rate*load:.2f} req/s ({load:.0%} of additive safe rate):",
                  f"{sum(v <= 2 for v in values)}/10 pass, p95 range {min(values):.3f}-{max(values):.3f}s")


if __name__ == "__main__":
    main()
