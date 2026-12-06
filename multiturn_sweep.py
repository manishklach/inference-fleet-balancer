"""Paired 2x2 replay on open-loop, append-only multi-turn sessions."""
import json
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from math import ceil
from pathlib import Path
from random import Random
from statistics import mean

from accelerator_pool import CacheForecastController, PoolController
from forecast_comparison import summarize_forecast, wilson
from latency_pool import LatencyPool
from prefix_cache import PrefixCache
from pressure_policy import fit_forecast
from queue_replay_example import SLOT, replay
from reactive_balancer import BASE


def sessions(rng, first=None, spike_slots=3, factor=2.06):
    day = [[] for _ in BASE]
    session = 0
    for slot, frequency in enumerate((1, 1.25, 1.75, 2.25, 2, 1.5, 1.25, 1)):
        start = rng.expovariate(frequency)
        while start < SLOT:
            at = slot * SLOT + start
            prefix = 0
            for turn in range(rng.randint(3, 5)):
                index = int(at // SLOT)
                if index >= len(day):
                    break
                new_tokens = max(1, round(rng.lognormvariate(6.6 if not turn else 4.9, .45)))
                inp = prefix + new_tokens
                out = max(1, round(rng.lognormvariate(4.15 + .08 * index, .8)))
                if first is not None and first <= index < first + spike_slots:
                    out = round(out * factor)
                day[index].append((at % SLOT, inp, out, session, prefix))
                prefix = inp + out
                at += rng.uniform(25, 70)
            session += 1
            start += rng.expovariate(frequency)
    return [sorted(slot) for slot in day]


MODES = ((False, False), (True, False), (False, True), (True, True))
LABELS = ("baseline", "forecast only", "routing only", "both")


def run(seed, forecast, request_rates, pool):
    rng = Random(seed)
    traces = [(sessions(rng, first), first) for first in (1, 2, 3, 4)]
    initial = [pool.allocate((n+1, t), seasonal[:2]) for (n, t), seasonal in zip(BASE, forecast)]
    results = []
    for use_forecast, use_routing in MODES:
        controller = CacheForecastController if use_forecast else PoolController
        times, full_times = [], []
        cost = raw = saved = 0
        for day, first in traces:
            policy = controller(forecast, request_rates, (1.5, 1.9, 4), pool)
            cache = PrefixCache(use_routing)
            bill, latency = replay(day, forecast, initial, policy, pool.chips, cache=cache)
            left = sum(map(len, day[:first]))
            count = sum(map(len, day[first:first+3]))
            times.extend(latency[left:left+count])
            full_times.extend(latency)
            cost += bill
            raw += cache.raw
            saved += cache.saved
        times.sort()
        full_times.sort()
        results.append((cost, times[ceil(.95 * len(times)) - 1], saved / raw,
                        full_times[ceil(.95 * len(full_times)) - 1]))
    return results


if __name__ == "__main__":
    catalog = json.loads(Path(__file__).with_name("example_accelerators.json").read_text())
    rng = Random(7)
    train = [sessions(rng) for _ in range(7)]
    forecast = fit_forecast(train)
    rates = [mean(len(day[i]) for day in train) / SLOT for i in range(len(BASE))]
    pool = LatencyPool(catalog, capacity_margin=.01, training_jobs=[j for day in train for slot in day for j in slot])
    with ProcessPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(partial(run, forecast=forecast, request_rates=rates, pool=pool),
                                   range(501, 537)))
    for i, name in enumerate(LABELS):
        costs = [row[i][0] for row in results]
        rng = Random(819)
        boot = sorted(mean(rng.choices(costs, k=len(costs))) for _ in range(10000))
        print(name, f"mean bill ${mean(costs):.2f} [${boot[250]:.2f}, ${boot[9750]:.2f}],",
              f"mean cached input fraction {mean(r[i][2] for r in results):.1%}")
        full_pass = sum(row[i][3] <= 2 for row in results)
        low, high = wilson(full_pass / len(results), len(results))
        print(f"Mean seed p95, spike / whole: {mean(r[i][1] for r in results):.3f}s / "
              f"{mean(r[i][3] for r in results):.3f}s; whole-window passes {full_pass}/{len(results)} "
              f"[{low:.1%}, {high:.1%}]")
        paired = [[(45, 2.06, row[0][1] <= 2, row[i][1] <= 2, row[0][0], row[i][0])] for row in results]
        summarize_forecast(paired, 45, 2.06)
