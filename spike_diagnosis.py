"""Diagnose the 45-minute, 2.06x spike and test a fixed capacity margin."""
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from copy import copy
from functools import partial
from math import ceil
from pathlib import Path
from random import Random
from statistics import mean

from accelerator_pool import PoolController
from forecast_comparison import summarize_forecast
from latency_pool import LatencyPool
from pressure_policy import fit_forecast, longer
from queue_replay_example import SLOT, make_day, replay
from reactive_balancer import BASE


def run_window(day, first, forecast, request_rates, pool, counts, *, instant=False):
    policy = PoolController(forecast, request_rates, (1.5, 1.9, 4), pool)
    schedule = [pool.allocate((n+1, t), slot[:2]) for (n, t), slot in zip(BASE, forecast)]
    def observe(slot, offset, kind, wait, service):
        phase = slot - first
        if 0 <= phase < 3:
            counts[phase, "arrivals"] += 1
            if wait + service > 2:
                counts[phase, "late"] += 1
                if service <= 2:
                    counts[phase, "queue"] += 1
                counts[phase, pool.names[kind]] += 1
    chips = [(p, d, h, 0) for p, d, h, _ in pool.chips] if instant else pool.chips
    bill, times = replay(day, forecast, schedule, policy, chips, observe)
    begin = sum(map(len, day[:first]))
    length = sum(map(len, day[first:first + 3]))
    return bill, times[begin:begin + length]


def compare(seed, forecast, request_rates, baseline, margin):
    rng = Random(seed)
    windows = [(longer(make_day(rng), first, 2.06, 3), first) for first in (1, 2, 3, 4)]
    results = []
    arms = [(baseline, False), (margin, False)]
    if seed < 201:
        arms.append((baseline, True))
    for pool, instant in arms:
        counts, times, cost = Counter(), [], 0
        for day, first in windows:
            bill, latencies = run_window(day, first, forecast, request_rates, pool, counts, instant=instant)
            times.extend(latencies)
            cost += bill
        times.sort()
        results.append((times[ceil(.95 * len(times)) - 1], cost, counts))
    return results


def describe(results):
    pairs = []
    for result in results:
        (old_p95, old_cost, _), (new_p95, new_cost, _) = result[:2]
        pairs.append([(45, 2.06, old_p95 <= 2, new_p95 <= 2, old_cost, new_cost)])
    summarize_forecast(pairs, 45, 2.06)
    if len(results[0]) == 3:
        print('Instant startup passes:', sum(pair[2][0] <= 2 for pair in results),
              'recovered:', sum(pair[2][0] <= 2 < pair[0][0] for pair in results))
        failed = [pair for pair in results if pair[0][0] > 2]
        print('Failed-cohort mean p95, original and instant:',
              mean(pair[0][0] for pair in failed), mean(pair[2][0] for pair in failed))
    for arm in (0, 1):
        for failed in (False, True):
            counts = Counter()
            seeds = 0
            for pair in results:
                if (pair[0][0] > 2) == failed:
                    seeds += 1
                    counts.update(pair[arm][2])
            if seeds:
                print(f"arm={arm}, baseline_failed={failed}, seeds={seeds}")
                for phase in range(3):
                    print(phase, {name: n for (slot, name), n in counts.items() if phase == slot})


if __name__ == "__main__":
    catalog = json.loads(Path(__file__).with_name("example_accelerators.json").read_text())
    baseline = LatencyPool(catalog)
    margin = copy(baseline)
    margin.capacity_margin = .25
    rng = Random(7)
    training = [make_day(rng) for _ in range(7)]
    forecast = fit_forecast(training)
    rates = [mean(len(day[i]) for day in training) / SLOT for i in range(len(BASE))]
    run = partial(compare, forecast=forecast, request_rates=rates, baseline=baseline, margin=margin)
    with ProcessPoolExecutor(max_workers=4) as pool:
        for start in (101, 201):
            results = list(pool.map(run, range(start, start+36)))
            print(f"Seeds {start}–{start+35}", flush=True)
            describe(results)
