"""Select a calibrated capacity margin and compare it with 25% on unseen seeds."""
import json
from concurrent.futures import ProcessPoolExecutor
from copy import copy
from functools import partial
from pathlib import Path
from random import Random
from statistics import mean

from accelerator_pool import PoolController
from forecast_comparison import summarize_forecast
from latency_pool import LatencyPool
from pressure_policy import evaluate, fit_forecast, longer
from queue_replay_example import SLOT, make_day
from reactive_balancer import BASE


def run(seed, margins, pool, forecast, request_rates):
    rng = Random(seed)
    starts = (1, 2, 3, 4)
    days = [longer(make_day(rng), first, 2.06, 3) for first in starts]
    windows = [(first, first + 3) for first in starts]
    results = {}
    for margin in margins:
        arm = copy(pool)
        arm.capacity_margin = margin / 100
        factory = partial(PoolController, forecast, request_rates, (1.5, 1.9, 4), arm)
        cost, p95, _ = evaluate(days, forecast, None, windows, pool=arm, controller_factory=factory)
        results[margin] = cost, p95
    return results


def select(results, margins):
    candidates = []
    for margin in margins:
        costs, p95s = zip(*(row[margin] for row in results))
        cost = mean(costs)
        worst = max(p95s)
        passes = sum(p <= 2 for p in p95s)
        print(f"| {margin}% | {passes}/{len(results)} | {worst:.4f} | ${cost:.2f} |", flush=True)
        if worst <= 2:
            candidates.append((cost, margin))
    if not candidates:
        raise ValueError("No tested margin passed every validation seed")
    return min(candidates)[1]


if __name__ == "__main__":
    catalog = json.loads(Path(__file__).with_name("example_accelerators.json").read_text())
    rng = Random(7)
    training = [make_day(rng) for _ in range(7)]
    forecast = fit_forecast(training)
    request_rates = [mean(len(day[i]) for day in training) / SLOT for i in range(len(BASE))]
    replay_seed = partial(run, pool=LatencyPool(catalog), forecast=forecast, request_rates=request_rates)
    margins = range(26)
    with ProcessPoolExecutor(max_workers=4) as workers:
        validation = list(workers.map(partial(replay_seed, margins=margins), range(301, 317)))
        chosen = select(validation, margins)
        print(f"Frozen margin: {chosen}%", flush=True)
        test = list(workers.map(partial(replay_seed, margins=sorted({25, chosen})), range(401, 437)))
    pairs = [[(45, 2.06, r[25][1] <= 2, r[chosen][1] <= 2, r[25][0], r[chosen][0])] for r in test]
    summarize_forecast(pairs, 45, 2.06)
    for margin in dict.fromkeys((25, chosen)):
        costs = [r[margin][0] for r in test]
        rng = Random(819)
        means = sorted(mean(rng.choices(costs, k=len(costs))) for _ in range(10000))
        print(f"Margin {margin}%: mean bill ${mean(costs):.2f} [${means[250]:.2f}, ${means[9750]:.2f}], "
              f"worst seed p95 {max(r[margin][1] for r in test):.4f}s")
