"""Compare routing and cache-aware forecasting with the same tuning budget."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from statistics import mean

from forecast_comparison import summarize_forecast
from tune_cache_margin import trained_replay


def select(rows, arms):
    """Maximize validation passes among deployable margins, then minimize bill."""
    candidates = []
    for arm in arms:
        records = [row[arm] for row in rows]
        if any(record is None for record in records):
            continue
        passes = sum(p95 <= 2 for _, p95, _ in records)
        bill = mean(cost for cost, _, _ in records)
        candidates.append((-passes, bill, arm))
    if not candidates:
        raise ValueError("No margin deployable on every validation trace")
    return min(candidates)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fallback", action="store_true",
                        help="Compare holding the fleet with requesting all available capacity")
    args = parser.parse_args()
    run = trained_replay()
    names = ("routing", "both")
    grid = [(name, margin) for name in names for margin in (0, 1, 5, 10, 15, 20)]
    with ProcessPoolExecutor(max_workers=4) as workers:
        if args.fallback:
            winners = [("both", 15), ("catalog-max", 15)]
            seeds = range(901, 937)
        else:
            validation = list(workers.map(partial(run, arms=grid), range(601, 613)))
            winners = []
            for name in names:
                score, cost, arm = select(validation, [arm for arm in grid if arm[0] == name])
                print(f"{arm}: {-score}/12 validation passes, ${cost:.2f}", flush=True)
                winners.append(arm)
            seeds = range(801, 837)
        print("Per-seed columns:", *winners, flush=True)
        test = list(workers.map(partial(run, arms=winners, hold_last=True), seeds))
    pairs = []
    for seed, row in zip(seeds, test):
        a, b = (row[arm] for arm in winners)
        print(f"{seed}: " + " | ".join(f"${cost:.2f}, {lag:.3f}s, {counts['infeasible']} fallbacks"
                                      for cost, lag, counts in (a, b)))
        pairs.append([(45, 2.06, a[1] <= 2, b[1] <= 2, a[0], b[0])])
    summarize_forecast(pairs, 45, 2.06)


if __name__ == "__main__":
    main()
