"""Print paired cost and latency across a fixed output-spike grid."""
import argparse

from pressure_policy import Controller, evaluate, fit_forecast, longer
from queue_replay_example import make_day


def sweep(spike_only=False):
    days = [make_day() for _ in range(15)]
    forecast = fit_forecast(days[:7])
    policies = [Controller(forecast, False), Controller(forecast, True, 2.5, 4)]
    starts = (1, 2, 3, 4)
    for duration in (1, 3, 4):
        windows = [(first, first + duration) for first in starts] if spike_only else None
        for factor in (1, 1.5, 2, 2.05, 2.1, 2.15, 2.2, 2.25, 2.5, 2.75, 3, 4):
            traces = [longer(day, first, factor, duration)
                      for day, first in zip(days[11:], starts)]
            rows = [evaluate(traces, forecast, policy, windows) for policy in policies]
            metrics = " | ".join(f"${cost:.2f} / {p95:.3f}" for cost, p95, _ in rows)
            print(f"| {duration * 15} | {factor:g} | {metrics} |", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spike-only', action='store_true', help='Score arrivals in spike slots only')
    sweep(parser.parse_args().spike_only)
