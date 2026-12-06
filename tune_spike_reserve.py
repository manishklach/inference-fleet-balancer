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
    args = parser.parse_args()
    archived = {}
    if args.reserve35:
        factor, margin, margins = 2.50, 35, (35, 38, 40, 45, 50, 60)
        validation, test = range(1801, 1825), range(1901, 1949)
        archive = Path(__file__).with_name("docs") / "extreme-reserve-results.txt"
        for line in archive.read_text().splitlines():
            fields = line.split()
            if len(fields) == 9 and fields[0].isdigit() and fields[-1] == "fallbacks":
                p95 = float(fields[6].removesuffix("s"))
                if p95 > 2:
                    archived[int(fields[0])] = p95
        misses = sorted(archived)
        if len(misses) != 8:
            raise ValueError("Expected eight archived misses")
    elif args.strong or args.extreme:
        if args.extreme:
            factor, margin, margins = 2.50, 30, (30, 35, 40, 45, 50, 60)
            validation, test = range(1601, 1617), range(1701, 1749)
            filename, expected = "strong-reserve-stress.csv", 23
        else:
            factor, margin, margins = 2.30, 17, (17, 20, 23, 26, 30)
            validation, test = range(1301, 1317), range(1401, 1449)
            filename, expected = "reserve-stress.csv", 16
        path = Path(__file__).with_name("docs") / filename
        with path.open(newline="") as src:
            metric = f"p95_{margin}"
            archived = {int(r["seed"]): float(r[metric]) for r in csv.DictReader(src)
                        if int(r["minutes"]) == 45 and float(r["factor"]) == factor and float(r[metric]) > 2}
        misses = sorted(archived)
        if len(misses) != expected:
            raise ValueError(f"Expected {expected} published misses")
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
            published_precision = round(p95, 3) if args.reserve35 else p95
            if archived and published_precision != archived[seed]:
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
        print('Selected margin', chosen[1], flush=True)
        arms = list(dict.fromkeys([current, chosen]))
        rows = list(workers.map(partial(run, arms=arms), test))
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
