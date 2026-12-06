"""Print paired cost and latency across a fixed output-spike grid."""
import argparse

from pressure_policy import Controller, evaluate, fit_forecast, longer
from queue_replay_example import make_day


def sweep(spike_only=False, fine_grid=False, crossover=False):
    days = [make_day() for _ in range(15)]
    forecast = fit_forecast(days[:7])
    policies = [Controller(forecast, False), Controller(forecast, True, 2.5, 4)]
    starts = (1, 2, 3, 4)
    factors = ([i / 100 for i in range(150, 201, 5)] if fine_grid else
               (1, 1.5, 2, 2.05, 2.1, 2.15, 2.2, 2.25, 2.5, 2.75, 3, 4))
    durations = (1, 3, 4)
    if crossover:
        factors = [i / 100 for i in range(190, 196)]
        durations = (3, 4)
    for duration in durations:
        windows = [(first, first + duration) for first in starts] if spike_only else None
        for factor in factors:
            traces = [longer(day, first, factor, duration)
                      for day, first in zip(days[11:], starts)]
            rows = [evaluate(traces, forecast, policy, windows) for policy in policies]
            metrics = " | ".join(f"${cost:.2f} / {p95:.3f}" for cost, p95, _ in rows)
            if fine_grid or crossover:
                (base_cost, base_p95, _), (tuned_cost, tuned_p95, _) = rows
                passed = ("both" if base_p95 <= 2 and tuned_p95 <= 2 else
                          "tuned only" if tuned_p95 <= 2 else
                          "input only" if base_p95 <= 2 else "neither")
                metrics += f" | ${tuned_cost - base_cost:.2f} | {passed}"
            print(f"| {duration * 15} | {factor:g} | {metrics} |", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spike-only', action='store_true', help='Score arrivals in spike slots only')
    grids = parser.add_mutually_exclusive_group()
    grids.add_argument('--crossover', action='store_true', help='Test 1.90x to 1.95x for 45 and 60 minutes')
    grids.add_argument('--fine-grid', action='store_true', help='Test 1.50x to 2.00x in 0.05x steps')
    args = parser.parse_args()
    sweep(args.spike_only, args.fine_grid, args.crossover)
