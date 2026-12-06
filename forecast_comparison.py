"""Paired summaries for the forecast-controller replay."""
from random import Random
from statistics import fmean
from math import sqrt


def wilson(p, n):
    z = 1.959963984540054
    scale = 1 + z**2 / n
    center = (p + z**2 / (2 * n)) / scale
    radius = z * sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / scale
    return max(0, center - radius), min(1, center + radius)


def summarize_forecast(batches, duration, factor):
    # Reduce each seed to a paired record before resampling entire seeds.
    records = []
    recovered = lost = 0
    for batch in batches:
        selected = [r for r in batch if r[0] == duration and (factor is None or r[1] == factor)]
        current = fmean(r[2] for r in selected)
        forecast = fmean(r[3] for r in selected)
        records.append((current, forecast, forecast - current, fmean(r[5] - r[4] for r in selected)))
        recovered += sum(r[3] and not r[2] for r in selected)
        lost += sum(r[2] and not r[3] for r in selected)
    estimates = [fmean(column) for column in zip(*records)]
    rng = Random(819)
    samples = [[], [], [], []]
    for _ in range(10000):
        draw = rng.choices(records, k=len(records))
        for values, column in zip(samples, zip(*draw)):
            values.append(fmean(column))
    intervals = []
    for values in samples:
        values.sort()
        intervals.append((values[250], values[9750]))
    if factor is not None:
        intervals[:2] = [wilson(p, len(records)) for p in estimates[:2]]
    metrics = []
    for i, (value, (low, high)) in enumerate(zip(estimates, intervals)):
        if i < 2:
            metrics.append(f"{value:.1%} [{low:.1%}, {high:.1%}]")
        elif i == 2:
            metrics.append(f"{100*value:+.1f} [{100*low:+.1f}, {100*high:+.1f}]")
        else:
            metrics.append(f"{value:+.2f} [{low:+.2f}, {high:+.2f}]")
    rows = [r for batch in batches for r in batch if r[0] == duration and (factor is None or r[1] == factor)]
    bills = f"${fmean(r[4] for r in rows):.2f} / ${fmean(r[5] for r in rows):.2f}"
    label = f"{factor:.2f}x" if factor is not None else "all"
    print(f"| {duration} min, {label} | " + " | ".join(metrics[:3]) +
          f" | {recovered} / {lost} | {bills} | {metrics[3]} |")


def report_forecast(batches, factors):
    for duration in (45, 60):
        for factor in [f / 100 for f in factors] + [None]:
            summarize_forecast(batches, duration, factor)
