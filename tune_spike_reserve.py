"""Diagnose the seven common misses and tune reserve with catalog fallback active."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from random import Random
from statistics import fmean

from forecast_comparison import summarize_forecast
from tune_cache_margin import trained_replay


def startup_diagnostic(run, misses, current):
    for seed in misses:
        row = run(seed, arms=[current], instant_start=True)[current]
        print("instant startup", seed, f"{row[1]:.3f}s", flush=True)


def main():
    current = ("catalog-max", 15)
    grid = [("catalog-max", margin) for margin in (15, 17, 19, 22, 25)]
    misses = (904, 907, 916, 923, 925, 929, 935)
    run = partial(trained_replay(), hold_last=True)
    with ProcessPoolExecutor(max_workers=4) as workers:
        rows = workers.map(partial(run, arms=[current], diagnose=True), misses)
        totals = Counter()
        for seed, row in zip(misses, rows):
            _, p95, counts = row[current]
            totals.update(counts)
            print(seed, round(p95, 3), "fallbacks", counts["infeasible"],
                  "late by phase", [counts[i, "late"] for i in range(3)], flush=True)
        for i in range(3):
            print("phase", i + 1, {key: totals[i, key] for key in
                  ("requests", "late", "queue-dependent", "wait", "service")}, flush=True)
        startup_diagnostic(run, misses, current)
        rows = list(workers.map(partial(run, arms=grid), range(1001, 1017)))
        ranked = []
        for key in grid:
            passes = sum(row[key][1] <= 2 for row in rows)
            cost = fmean(row[key][0] for row in rows)
            print("validation", key, passes, cost, flush=True)
            ranked.append((-passes, cost, key))
        chosen = min(ranked)[2]
        arms = list(dict.fromkeys([current, chosen]))
        rows = list(workers.map(partial(run, arms=arms), range(1101, 1137)))
    paired = []
    for seed, row in enumerate(rows, 1101):
        a, b = row[current], row[chosen]
        print(seed, *(f"${cost:.2f} {p95:.3f}s {count['infeasible']} fallbacks"
                       for cost, p95, count in (a, b)))
        paired.append([(45, 2.06, a[1] <= 2, b[1] <= 2, a[0], b[0])])
    for key in arms:
        bills = [row[key][0] for row in rows]
        rng = Random(819)
        samples = sorted(fmean(rng.choices(bills, k=len(bills))) for _ in range(10000))
        print(key, "mean bill 95% CI", samples[250], samples[9750])
    summarize_forecast(paired, 45, 2.06)


if __name__ == "__main__":
    main()
