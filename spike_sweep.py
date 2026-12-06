"""Print paired cost and latency across a fixed output-spike grid."""
from pressure_policy import Controller, evaluate, fit_forecast, longer
from queue_replay_example import make_day


def sweep():
    days = [make_day() for _ in range(15)]
    forecast = fit_forecast(days[:7])
    policies = [Controller(forecast, False), Controller(forecast, True, 2.5, 4)]
    for duration in (1, 3, 4):
        for factor in (1, 1.5, 2, 2.05, 2.1, 2.15, 2.2, 2.25, 2.5, 2.75, 3, 4):
            traces = [longer(day, first, factor, duration)
                      for day, first in zip(days[11:], (1, 2, 3, 4))]
            rows = [evaluate(traces, forecast, policy) for policy in policies]
            metrics = " | ".join(f"${cost:.2f} / {p95:.3f}" for cost, p95, _ in rows)
            print(f"| {duration * 15} | {factor:g} | {metrics} |", flush=True)


if __name__ == "__main__":
    sweep()
