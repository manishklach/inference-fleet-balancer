"""Choose forecast triggers on days 8-9, then evaluate on independent test seeds."""
import argparse
import json
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from itertools import product
from random import Random
from statistics import mean

from demand_forecast import ForecastController
from forecast_comparison import report_forecast
from pressure_policy import evaluate, fit_forecast, longer
from queue_replay_example import SLOT, make_day
from reactive_balancer import add_burst
from seed_sweep import run_seed


def validation_score(thresholds):
    rng = Random(7)
    train = [make_day(rng) for _ in range(7)]
    days = [make_day(rng) for _ in range(2)]
    forecast = fit_forecast(train)
    rates = [mean(len(day[i]) for day in train) / SLOT for i in range(len(forecast))]
    policy = ForecastController(forecast, rates, thresholds)
    scenarios = [(days, None), ([add_burst(day, 2+i, 1.5, 41+i) for i, day in enumerate(days)], None)]
    for duration, factor in product((3, 4), (1.98, 2.02, 2.06)):
        traces = [longer(day, 2+i, factor, duration) for i, day in enumerate(days)]
        windows = [(2+i, 2+i+duration) for i in range(len(days))]
        scenarios.append((traces, windows))
    scores = [evaluate(traces, forecast, policy, windows) for traces, windows in scenarios]
    return (-sum(p95 <= 2 for _, p95, _ in scores), sum(c for c, _, _ in scores),
            max(p95 for _, p95, _ in scores), thresholds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, help="Apply validation-selected triggers to a named accelerator pool on test")
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_text(encoding="utf-8-sig")) if args.catalog else None
    grid = product((1.3, 1.5), (1.5, 1.9, 2.5), (2, 4))
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = sorted(pool.map(validation_score, grid))
        for neg_passes, cost, worst, settings in results:
            print(f"Validation {settings}: {-neg_passes}/8 passes, ${cost:.2f}, worst {worst:.3f}s", flush=True)
        thresholds = results[0][-1]
        factors = range(198, 207, 2)
        batches = list(pool.map(partial(run_seed, factors=factors, compare_forecast=True,
                                        thresholds=thresholds, catalog=catalog), range(101, 137)))
    report_forecast(batches, factors)
