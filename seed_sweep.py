"""Repeat the spike-only crossover on independent test traces."""
from concurrent.futures import ProcessPoolExecutor
from random import Random
from statistics import mean

from pressure_policy import Controller, evaluate, fit_forecast, longer
from queue_replay_example import make_day


def run_seed(seed):
    training_rng = Random(7)
    forecast = fit_forecast([make_day(training_rng) for _ in range(7)])
    policies = [Controller(forecast, False), Controller(forecast, True, 2.5, 4)]
    test_rng = Random(seed)
    days = [make_day(test_rng) for _ in range(4)]
    starts = (1, 2, 3, 4)
    rows = []
    for slots in (3, 4):
        windows = [(first, first + slots) for first in starts]
        for hundredths in range(190, 196):
            factor = hundredths / 100
            traces = [longer(day, first, factor, slots) for day, first in zip(days, starts)]
            base, tuned = [evaluate(traces, forecast, policy, windows) for policy in policies]
            rows.append((slots * 15, factor, base[1] > 2, tuned[1] <= 2, tuned[0] - base[0]))
    return rows


def summarize(label, rows):
    misses = [r for r in rows if r[2]]
    wins = [r for r in misses if r[3]]
    win_cost = f"${mean(r[4] for r in wins):.2f}" if wins else "—"
    rate = f"{len(wins) / len(misses):.0%}" if misses else "—"
    print(f"| {label} | {len(rows)} | {len(misses)} | {len(wins)} | {rate} | "
          f"${mean(r[4] for r in rows):.2f} | {win_cost} |")


if __name__ == "__main__":
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = [row for batch in pool.map(run_seed, range(101, 113)) for row in batch]
    for duration in (45, 60):
        group = [r for r in results if r[0] == duration]
        for factor in sorted({r[1] for r in group}):
            summarize(f"{duration} min, {factor:.2f}×", [r for r in group if r[1] == factor])
        summarize(f"{duration} min subtotal", group)
    summarize("All", results)
