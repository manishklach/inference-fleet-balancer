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

ARMS = (("catalog-max", 15), ("catalog-max", 17))
DURATIONS = (45, 60)
FACTORS = (1.95, 2.06, 2.16, 2.30)
SEEDS = range(1201, 1249)


def evaluate(case, run):
    duration, factor, seed = case
    result = run(seed, ARMS, hold_last=True, spike_slots=duration // 15, factor=factor)
    return (duration, factor, seed, *(value for arm in ARMS for value in result[arm][:2]))


def report(path):
    batches = {seed: [] for seed in SEEDS}
    expected = set(product(DURATIONS, FACTORS, SEEDS))
    with path.open(newline="") as src:
        for row in csv.DictReader(src):
            case = int(row["minutes"]), float(row["factor"]), int(row["seed"])
            expected.remove(case)
            minutes, factor, seed = case
            batches[seed].append((minutes, factor, float(row["p95_15"]) <= 2,
                                  float(row["p95_17"]) <= 2, float(row["cost15"]), float(row["cost17"])))
    if expected:
        raise ValueError(f"Missing {len(expected)} paired stress-test records")
    for minutes, factor in product(DURATIONS, FACTORS):
        summarize_forecast(list(batches.values()), minutes, factor)
        records = [r for batch in batches.values() for r in batch if r[:2] == (minutes, factor)]
        for margin, index in ((15, 4), (17, 5)):
            bills = [r[index] for r in records]
            rng = Random(819)
            draws = sorted(fmean(rng.choices(bills, k=len(bills))) for _ in range(10000))
            print(f"{margin}% mean bill 95% CI: ${draws[250]:.2f} to ${draws[9750]:.2f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-only", action="store_true", help="Summarize the committed seed results")
    args = parser.parse_args()
    path = Path(__file__).with_name("docs") / "reserve-stress.csv"
    if not args.report_only:
        cases = product(DURATIONS, FACTORS, SEEDS)
        run = trained_replay()
        with NamedTemporaryFile(mode="w", newline="", dir=path.parent, delete=False) as out:
            temporary = Path(out.name)
        try:
            with ProcessPoolExecutor(max_workers=8) as workers, temporary.open("w", newline="") as out:
                writer = csv.writer(out)
                writer.writerow(("minutes", "factor", "seed", "cost15", "p95_15", "cost17", "p95_17"))
                writer.writerows(workers.map(partial(evaluate, run=run), cases))
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    report(path)


if __name__ == "__main__":
    main()
