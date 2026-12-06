"""Repeat the spike-only crossover on independent test traces."""
import argparse
from functools import partial
from concurrent.futures import ProcessPoolExecutor
from math import sqrt
from random import Random
from statistics import mean

from pressure_policy import Controller, evaluate, fit_forecast, longer
from queue_replay_example import make_day


def run_seed(seed, factors, compare_forecast=False, thresholds=(1.5, 2.5, 4), catalog=None, latency_pool=None):
    training_rng = Random(7)
    training = [make_day(training_rng) for _ in range(7)]
    forecast = fit_forecast(training)
    policies = [Controller(forecast, False), Controller(forecast, True, 2.5, 4)]
    if compare_forecast:
        from demand_forecast import ForecastController
        from queue_replay_example import SLOT
        request_rates = [mean(len(day[i]) for day in training) / SLOT for i in range(len(forecast))]
        policies = [policies[1], ForecastController(forecast, request_rates, thresholds)]
    if catalog is not None:
        from accelerator_pool import AcceleratorPool, PoolController, TunedPoolController
        pool = AcceleratorPool(catalog)
        factories = (partial(TunedPoolController, forecast, pool),
                     partial(PoolController, forecast, request_rates, thresholds, pool))
    test_rng = Random(seed)
    days = [make_day(test_rng) for _ in range(4)]
    starts = (1, 2, 3, 4)
    rows = []
    for slots in (3, 4):
        windows = [(first, first + slots) for first in starts]
        for hundredths in factors:
            factor = hundredths / 100
            traces = [longer(day, first, factor, slots) for day, first in zip(days, starts)]
            if latency_pool is not None:
                base, tuned = [evaluate(traces, forecast, None, windows, pool=arm,
                                        controller_factory=partial(PoolController, forecast, request_rates, thresholds, arm))
                               for arm in (pool, latency_pool)]
            elif catalog is None:
                base, tuned = [evaluate(traces, forecast, policy, windows) for policy in policies]
            else:
                base, tuned = [evaluate(traces, forecast, None, windows, pool=pool, controller_factory=f)
                               for f in factories]
            if compare_forecast:
                rows.append((slots * 15, factor, base[1] <= 2, tuned[1] <= 2, base[0], tuned[0]))
            else:
                rows.append((slots * 15, factor, base[1] > 2, tuned[1] <= 2, tuned[0] - base[0]))
    return rows


def summarize(label, rows, strong):
    misses = [r for r in rows if r[2]]
    wins = [r for r in misses if r[3]]
    win_cost = f"${mean(r[4] for r in wins):.2f}" if wins else "—"
    rate = f"{len(wins) / len(misses):.0%}" if misses else "—"
    passes = f"{sum(r[3] for r in rows)} | " if strong else ""
    print(f"| {label} | {len(rows)} | {len(misses)} | {passes}{len(wins)} | {rate} | "
          f"${mean(r[4] for r in rows):.2f} | {win_cost} |")


def conditional_interval(batches, pooled):
    # Each batch is one independent seed. Scenarios within a seed are paired.
    counts = [(sum(r[2] and r[3] for r in batch), sum(r[2] for r in batch))
              for batch in batches]
    wins, misses = map(sum, zip(*counts))
    if not misses:
        return "undefined"
    if not pooled:
        z = 1.959963984540054
        p = wins / misses
        denom = 1 + z*z / misses
        center = (p + z*z / (2*misses)) / denom
        radius = z * sqrt(p*(1-p)/misses + z*z/(4*misses**2)) / denom
        low, high = max(0, center-radius), min(1, center+radius)
    else:
        rng = Random(819)
        ratios = []
        for _ in range(10000):
            w, m = map(sum, zip(*rng.choices(counts, k=len(counts))))
            if m:
                ratios.append(w/m)
        ratios.sort()
        low, high = ratios[int(.025*len(ratios))], ratios[int(.975*len(ratios))]
    return f"{wins}/{misses} ({wins/misses:.1%}; {low:.1%}–{high:.1%})"


def report_intervals(batches, factors):
    for duration in (45, 60):
        for factor in [f / 100 for f in factors] + [None]:
            selected = [[r for r in batch if r[0] == duration and (factor is None or r[1] == factor)]
                        for batch in batches]
            rows = [r for batch in selected for r in batch]
            wins = [r for r in rows if r[2] and r[3]]
            premium = f"${mean(r[4] for r in wins):.2f}" if wins else "—"
            label = "all strengths" if factor is None else f"{factor:.2f}×"
            print(f"| {duration} min, {label} | {len(rows)} | {conditional_interval(selected, factor is None)} | "
                  f"${mean(r[4] for r in rows):.2f} | {premium} |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--confidence", action="store_true", help="36 seeds, five crossover strengths and 95% intervals")
    modes.add_argument("--forecast", action="store_true", help="Compare forecast control with tuned on 36 seeds")
    modes.add_argument("--strong", action="store_true", help="Sweep stronger output spikes")
    args = parser.parse_args()
    strong = args.strong
    factors = (196, 198, 200, 202, 204, 206, 208, 210, 215, 220, 230, 250, 300) if strong else range(190, 196)
    seeds = range(101, 113)
    if args.confidence or args.forecast:
        seeds = range(101, 137)
        factors = range(198, 207, 2)
    with ProcessPoolExecutor(max_workers=4) as pool:
        batches = list(pool.map(partial(run_seed, factors=factors, compare_forecast=args.forecast), seeds))
    if args.forecast:
        from forecast_comparison import report_forecast
        report_forecast(batches, factors)
        raise SystemExit(0)
    if args.confidence:
        report_intervals(batches, factors)
        raise SystemExit(0)
    results = [row for batch in batches for row in batch]
    for duration in (45, 60):
        group = [r for r in results if r[0] == duration]
        for factor in sorted({r[1] for r in group}):
            summarize(f"{duration} min, {factor:.2f}×", [r for r in group if r[1] == factor], strong)
        summarize(f"{duration} min subtotal", group, strong)
    summarize("All", results, strong)
