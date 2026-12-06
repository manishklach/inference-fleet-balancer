"""Diagnose spike misses and tune reserve with catalog fallback active."""
import argparse
import csv
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from random import Random
from statistics import fmean

from forecast_comparison import summarize_forecast
from tune_cache_margin import trained_replay


def startup_diagnostic(workers, run, misses, current, diagnose=False):
    rows = workers.map(partial(run, arms=[current], instant_start=True, diagnose=diagnose), misses)
    for seed, result in zip(misses, rows):
        row = result[current]
        print("instant startup", seed, f"{row[1]:.3f}s", flush=True)
        if diagnose and row[1] > 2:
            counts = row[2]
            print("residual requests / late / queue-dependent by phase",
                  [(counts[i, "requests"], counts[i, "late"], counts[i, "queue-dependent"]) for i in range(3)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cases = parser.add_mutually_exclusive_group()
    cases.add_argument("--reserve35", action="store_true", help="Diagnose the eight 35% reserve misses")
    cases.add_argument("--extreme", action="store_true", help="Investigate the 45-minute 2.50x stress case")
    cases.add_argument("--strong", action="store_true", help="Investigate the 45-minute 2.30x stress case")
    parser.add_argument("--output", type=Path, help="Write unrounded held-out seed records as CSV")
    args = parser.parse_args()
    archived = {}
    if args.reserve35:
        factor, margin, margins = 2.50, 35, (35, 38, 40, 45, 50, 60)
        validation, test = range(1801, 1825), range(1901, 1949)
        with Path(__file__).with_name("docs").joinpath("extreme-reserve.csv").open(newline="") as src:
            archived = {int(r["seed"]): float(r["selected_p95"]) for r in csv.DictReader(src)
                        if int(r["selected_margin"]) == margin and float(r["selected_p95"]) > 2}
        misses = sorted(archived)
    elif args.strong or args.extreme:
        if args.extreme:
            factor, margin, margins = 2.50, 30, (30, 35, 40, 45, 50, 60)
            validation, test = range(1601, 1617), range(1701, 1749)
            filename = "strong-reserve-stress.csv"
        else:
            factor, margin, margins = 2.30, 17, (17, 20, 23, 26, 30)
            validation, test = range(1301, 1317), range(1401, 1449)
            filename = "reserve-stress.csv"
        path = Path(__file__).with_name("docs") / filename
        with path.open(newline="") as src:
            metric = f"p95_{margin}"
            archived = {int(r["seed"]): float(r[metric]) for r in csv.DictReader(src)
                        if int(r["minutes"]) == 45 and float(r["factor"]) == factor and float(r[metric]) > 2}
        misses = sorted(archived)

    else:
        factor, margin, margins = 2.06, 15, (15, 17, 19, 22, 25)
        misses = (904, 907, 916, 923, 925, 929, 935)
        validation, test = range(1001, 1017), range(1101, 1137)
    current = ("catalog-max", margin)
    grid = [("catalog-max", m) for m in margins]
    run = partial(trained_replay(), hold_last=True, factor=factor)
    with ProcessPoolExecutor(max_workers=8 if archived else 4) as workers:
        rows = workers.map(partial(run, arms=[current], diagnose=True), misses)
        totals = Counter()
        for seed, row in zip(misses, rows):
            _, p95, counts = row[current]
            if archived and p95 != archived[seed]:
                raise ValueError(f'Replay differs from published p95 on seed {seed}')
            totals.update(counts)
            print(seed, round(p95, 3), "fallbacks", counts["infeasible"],
                  "late by phase", [counts[i, "late"] for i in range(3)], flush=True)
        for i in range(3):
            print("phase", i + 1, {key: totals[i, key] for key in
                  ("requests", "late", "queue-dependent", "wait", "service")}, flush=True)
        startup_diagnostic(workers, run, misses, current, diagnose=bool(archived))
        rows = list(workers.map(partial(run, arms=grid), validation))
        ranked = []
        for key in grid:
            passes = sum(row[key][1] <= 2 for row in rows)
            cost = fmean(row[key][0] for row in rows)
            print("validation", key, passes, cost, flush=True)
            ranked.append((-passes, cost, key))
        chosen = min(ranked)[2]
        rng = Random(819)
        selections = Counter()
        for _ in range(1000):
            sample = rng.choices(rows, k=len(rows))
            winner = min(grid, key=lambda k: (-sum(r[k][1] <= 2 for r in sample),
                                              fmean(r[k][0] for r in sample), k))
            selections[winner[1]] += 1
        print("Validation re-selection counts:", sorted(selections.items()), flush=True)
        print('Selected margin', chosen[1], flush=True)
        arms = list(dict.fromkeys([current, chosen]))
        rows = list(workers.map(partial(run, arms=arms), test))
    if args.output:
        with args.output.open("w", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(("seed", "baseline_margin", "baseline_cost", "baseline_p95",
                             "selected_margin", "selected_cost", "selected_p95"))
            for seed, row in zip(test, rows):
                writer.writerow((seed, margin, *row[current][:2], chosen[1], *row[chosen][:2]))
    paired = []
    for seed, row in zip(test, rows):
        a, b = row[current], row[chosen]
        print(seed, *(f"${cost:.2f} {p95:.3f}s {count['infeasible']} fallbacks"
                       for cost, p95, count in (a, b)))
        paired.append([(45, factor, a[1] <= 2, b[1] <= 2, a[0], b[0])])
    for key in arms:
        bills = [row[key][0] for row in rows]
        rng = Random(819)
        samples = sorted(fmean(rng.choices(bills, k=len(bills))) for _ in range(10000))
        print(key, "mean bill 95% CI", samples[250], samples[9750])
    summarize_forecast(paired, 45, factor)


if __name__ == "__main__":
    main()
