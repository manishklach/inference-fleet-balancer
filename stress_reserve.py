"""Paired stress test of frozen cache-aware capacity margins."""
import argparse
import csv
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from itertools import product
from pathlib import Path
from random import Random
from statistics import fmean
from tempfile import NamedTemporaryFile

from forecast_comparison import summarize_forecast
from tune_cache_margin import trained_replay

DURATIONS = (45, 60)
FACTORS = (1.95, 2.06, 2.16, 2.30)
SEEDS = range(1201, 1249)


def evaluate(case, run, arms):
    duration, factor, seed = case
    result = run(seed, arms, hold_last=True, spike_slots=duration // 15, factor=factor)
    return (duration, factor, seed, *(value for arm in arms for value in result[arm][:2]))


def report(path, margins, factors, seeds):
    low, high = margins
    batches = {seed: [] for seed in seeds}
    expected = set(product(DURATIONS, factors, seeds))
    with path.open(newline="") as src:
        for row in csv.DictReader(src):
            case = int(row["minutes"]), float(row["factor"]), int(row["seed"])
            expected.remove(case)
            minutes, factor, seed = case
            batches[seed].append((minutes, factor, float(row[f"p95_{low}"]) <= 2,
                                  float(row[f"p95_{high}"]) <= 2, float(row[f"cost{low}"]), float(row[f"cost{high}"])))
    if expected:
        raise ValueError(f"Missing {len(expected)} paired stress-test records")
    for minutes, factor in product(DURATIONS, factors):
        summarize_forecast(list(batches.values()), minutes, factor)
        records = [r for batch in batches.values() for r in batch if r[:2] == (minutes, factor)]
        if margins == (17, 30):
            added_passes = sum(high_pass - low_pass for _, _, low_pass, high_pass, _, _ in records)
            premium = sum(high_cost - low_cost for _, _, _, _, low_cost, high_cost in records)
            if added_passes > 0:
                print(f"Cost per net additional passing trace: ${premium / added_passes:.2f}")
            else:
                print("No net additional passes in this cohort")
        for margin, index in zip(margins, (4, 5)):
            bills = [r[index] for r in records]
            rng = Random(819)
            draws = sorted(fmean(rng.choices(bills, k=len(bills))) for _ in range(10000))
            print(f"{margin}% mean bill 95% CI: ${draws[250]:.2f} to ${draws[9750]:.2f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-only", action="store_true", help="Summarize the committed seed results")
    parser.add_argument("--strong", action="store_true", help="Compare frozen 17% and 30% margins on fresh seeds")
    args = parser.parse_args()
    margins = (17, 30) if args.strong else (15, 17)
    arms = tuple(("catalog-max", margin) for margin in margins)
    factors = (*FACTORS, 2.50) if args.strong else FACTORS
    seeds = range(1501, 1549) if args.strong else SEEDS
    path = Path(__file__).with_name("docs") / ("strong-reserve-stress.csv" if args.strong else "reserve-stress.csv")
    if not args.report_only:
        cases = product(DURATIONS, factors, seeds)
        run = trained_replay()
        with NamedTemporaryFile(mode="w", newline="", dir=path.parent, delete=False) as out:
            temporary = Path(out.name)
        try:
            with ProcessPoolExecutor(max_workers=8) as workers, temporary.open("w", newline="") as out:
                writer = csv.writer(out)
                writer.writerow(("minutes", "factor", "seed", *(col for m in margins for col in (f"cost{m}", f"p95_{m}"))))
                writer.writerows(workers.map(partial(evaluate, run=run, arms=arms), cases))
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    report(path, margins, factors, seeds)


if __name__ == "__main__":
    main()
