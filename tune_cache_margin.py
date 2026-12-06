"""Diagnose the multi-turn tail, select a margin on validation, then test once."""
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from copy import copy
from functools import partial
from math import ceil
from pathlib import Path
from random import Random
from statistics import mean

from accelerator_pool import CacheForecastController, PoolController, CapacityUnavailable
from forecast_comparison import summarize_forecast
from latency_pool import LatencyPool
from multiturn_sweep import sessions
from prefix_cache import PrefixCache
from pressure_policy import fit_forecast
from queue_replay_example import SLOT, replay
from reactive_balancer import BASE


class CatalogFallback:
    """Hold the last target or use a configured fleet at a catalog limit."""
    def __init__(self, controller, initial, fallback_counts=None):
        self.fallback_counts = fallback_counts
        self.controller = controller
        self.last = initial
        self.failures = 0

    def __getattr__(self, name):
        if name in ("window", "observe_prefill", "observe_ready"):
            return getattr(self.controller, name)
        raise AttributeError(name)

    def target_from_counts(self, *args, **kwargs):
        try:
            self.last = self.controller.target_from_counts(*args, **kwargs)
        except CapacityUnavailable:
            self.failures += 1
            if self.fallback_counts is not None:
                self.last = self.fallback_counts
        return self.last


def simulate(seed, arms, forecast, rates, pool, diagnose=False, hold_last=False, instant_start=False,
             spike_slots=3, factor=2.06, overdue_reserve=False, score_slots=False):
    rng = Random(seed)
    if spike_slots not in range(1, len(BASE) - 4 + 1):
        raise ValueError('Every spike must fit in all four operating windows')
    traces = [(sessions(rng, start, spike_slots, factor), start) for start in (1, 2, 3, 4)]
    # Diagnostic counterfactual: only replayed boot time changes.
    chips = [(p, d, price, 0) for p, d, price, _ in pool.chips] if instant_start else pool.chips
    results = {}
    for name, percent in arms:
        # Calibration tables are read-only during replay. Only per-arm policy state changes.
        arm = copy(pool)
        arm.capacity_margin = percent / 100
        if name == "no-credit":
            # Leave the uncached-input forecast trigger in place; switch off
            # only the service-time credit used to price each replica's capacity.
            original = arm.allocate
            arm.allocate = lambda *a, **kw: original(*a, **{**kw, "uncached_fraction": 1})
        controller = PoolController if name == "routing" else CacheForecastController
        counts, times, cost = Counter(), [], 0
        try:
            # Every later target comes from the boundary controller. Only slot zero
            # needs a prewarmed target before any observations exist.
            try:
                n, t = BASE[0]
                initial_counts = arm.allocate((n + 1, t), forecast[0][:2])
            except CapacityUnavailable:
                if not hold_last or name != "catalog-max":
                    raise
                initial_counts = arm.max_counts
                counts["infeasible"] += len(traces)
            initial = [initial_counts] * len(BASE)
            for day, start in traces:
                policy = controller(forecast, rates, (1.5, 1.9, 4), arm)
                if hold_last:
                    fallback = arm.max_counts if name == "catalog-max" else None
                    policy = CatalogFallback(policy, initial[0], fallback)
                def observe(slot, offset, kind, wait, service):
                    phase = slot - start
                    if 0 <= phase < spike_slots:
                        counts[phase, "requests"] += 1
                        counts[phase, "wait"] += wait
                        counts[phase, "service"] += service
                        if wait + service > 2:
                            counts[phase, "late"] += 1
                            counts[phase, "queue-dependent"] += service <= 2
                bill, lags = replay(day, forecast, initial, policy, chips,
                                    on_request=observe if diagnose else None, cache=PrefixCache(True),
                                    overdue_reserve=overdue_reserve)
                if hold_last:
                    counts["infeasible"] += policy.failures
                left = sum(map(len, day[:start]))
                size = sum(map(len, day[start:start+spike_slots]))
                times.extend(lags[left:left+size])
                if score_slots:
                    for jobs in day[start:start+spike_slots]:
                        segment = sorted(lags[left:left+len(jobs)])
                        if segment:
                            p95 = segment[ceil(.95 * len(segment)) - 1]
                            counts["worst_slot_p95"] = max(counts["worst_slot_p95"], p95)
                        left += len(jobs)
                cost += bill
        except CapacityUnavailable:
            results[name, percent] = None
            continue
        times.sort()
        results[name, percent] = cost, times[ceil(.95*len(times))-1], counts
    return results


def trained_replay():
    """Calibrate both comparisons on the same seven training traces."""
    rng = Random(7)
    train = [sessions(rng) for _ in range(7)]
    forecast = fit_forecast(train)
    rates = [mean(len(d[i]) for d in train)/SLOT for i in range(len(BASE))]
    catalog = json.loads(Path(__file__).with_name("example_accelerators.json").read_text())
    pool = LatencyPool(catalog, training_jobs=[job for d in train for slot in d for job in slot])
    return partial(simulate, forecast=forecast, rates=rates, pool=pool)


def main():
    run = trained_replay()
    grid = [('both', m) for m in (1, 5, 10, 15, 20, 25, 30, 40, 50, 65, 80, 100)]
    with ProcessPoolExecutor(max_workers=4) as workers:
        validation = list(workers.map(partial(run, arms=grid), range(601, 613)))
        candidates = []
        for key in grid:
            rows = [v[key] for v in validation if v[key] is not None]
            passes = sum(r[1] <= 2 for r in rows)
            if rows:
                print(f"Validation {key[1]}%: feasible {len(rows)}/12, pass {passes}/12, "
                      f"mean bill ${mean(r[0] for r in rows):.2f}, worst {max(r[1] for r in rows):.3f}s", flush=True)
            else:
                print(f"Validation {key[1]}%: infeasible on all seeds", flush=True)
            if len(rows) == len(validation):
                candidates.append((-passes, mean(r[0] for r in rows), key))
        _, _, chosen = min(candidates)
        print("Frozen:", chosen, flush=True)
        routing = ('routing', 1)
        test = list(workers.map(partial(run, arms=[routing, chosen], hold_last=True), range(701, 737)))
        if any(row[key] is None for row in test for key in (routing, chosen)):
            raise ValueError("A held-out target exceeded the catalog; report infeasibility")
        for key in (routing, chosen):
            costs = [row[key][0] for row in test]
            failed_targets = [r[key][2]["infeasible"] for r in test]
            print("held targets", key, sum(failed_targets), "on", sum(n > 0 for n in failed_targets), "seeds;",
                  "passes without fallback", sum(r[key][1] <= 2 and not r[key][2]["infeasible"] for r in test))
            boot_rng = Random(819)
            means = sorted(mean(boot_rng.choices(costs, k=len(costs))) for _ in range(10000))
            print(f"{key}: bill ${mean(costs):.2f} [${means[250]:.2f}, ${means[9750]:.2f}], "
                  f"mean seed p95 {mean(r[key][1] for r in test):.3f}s", flush=True)
        paired = [[(45, 2.06, row[routing][1]<=2, row[chosen][1]<=2, row[routing][0], row[chosen][0])]
                  for row in test]
        summarize_forecast(paired, 45, 2.06)
        arms = [routing, ('both', 1), ('no-credit', 1)]
        original = list(workers.map(partial(run, arms=arms, diagnose=True), range(501, 537)))
        for key in arms:
            counts = sum((r[key][2] for r in original), Counter())
            print(key, "mean seed p95", round(mean(r[key][1] for r in original), 3),
                  "mean bill", round(mean(r[key][0] for r in original), 2))
            for phase in range(3):
                print(phase, {field: val for (i, field), val in counts.items() if i == phase})


if __name__ == "__main__":
    main()
