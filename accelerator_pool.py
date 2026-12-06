"""Translate the forecast controller's capacity target into named accelerator counts."""
from fleet_backend import kernels
import argparse
import json
from itertools import product
from math import ceil, isfinite
from pathlib import Path
from random import Random
from statistics import mean

from demand_forecast import ForecastController, target_for_rates, uncached_share
from pressure_policy import Controller, fit_forecast, longer
from queue_replay_example import CHIPS, SLOT, make_day, replay
from reactive_balancer import BASE


class CapacityUnavailable(ValueError):
    """The catalog cannot certify the requested safe capacity."""


class AcceleratorPool:
    supports_cache_credit = False

    def __init__(self, catalog):
        if not isinstance(catalog, dict) or not catalog:
            raise ValueError("An accelerator catalog needs at least one profile")
        self.names = list(catalog)
        self.chips = []
        limits = []
        for name, profile in catalog.items():
            rates = tuple(profile[key] for key in ("prefill", "decode", "hourly", "startup"))
            if not all(type(v) in (int, float) and isfinite(v) for v in rates) or min(rates[:3]) <= 0 or rates[3] < 0:
                raise ValueError(f"Invalid benchmark or price for {name}")
            limit = profile["limit"]
            if type(limit) is not int or limit < 0:
                raise ValueError(f"Invalid instance limit for {name}")
            self.chips.append(rates)
            limits.append(range(limit + 1))
        self.max_counts = tuple(limit.stop - 1 for limit in limits)
        self.options = sorted((sum(n * chip[2] for n, chip in zip(counts, self.chips)), counts)
                              for counts in product(*limits) if any(counts))
        if not self.options:
            raise ValueError("All instance limits are zero")

    def allocate(self, reference, predicted, current=None, uncached_fraction=1):
        if uncached_fraction != 1:
            raise ValueError("Cache capacity credit requires latency allocation")
        # For a given token mix, inverse service time is relative throughput.
        # Normalize the mix so an idle interval still retains the base capacity.
        inp, out = predicted
        total = inp + out
        if total <= 0:
            raise ValueError("Provide a positive token mix")

        def capacity(chip):
            return total / (inp / chip[0] + out / chip[1])
        required = sum(n * capacity(chip) for n, chip in zip(reference, CHIPS))
        shares = [capacity(chip) for chip in self.chips]
        return self.choose_counts(required, shares, current)

    def choose_counts(self, required, shares, current):
        if current is not None:
            if len(current) != len(shares) or any(type(n) is not int or n < 0 for n in current):
                raise ValueError("Invalid current worker counts")
            warm_floor = min(required, sum(n * share for n, share in zip(current, shares)))
        if kernels is not None:
            counts = kernels.choose_counts(self.options, required, shares, current)
            if counts is None:
                raise CapacityUnavailable("Catalog limits cannot cover the requested capacity")
            return counts
        for _, counts in self.options:
            if current is not None:
                retained = sum(min(old, new) * share for old, new, share in zip(current, counts, shares))
                if retained < warm_floor - 1e-9:
                    continue
            if sum(n * share for n, share in zip(counts, shares)) >= required - 1e-9:
                return counts
        raise CapacityUnavailable("Catalog limits cannot cover the requested capacity")


class PoolController(ForecastController):
    def __init__(self, forecast, request_rates, thresholds, pool):
        super().__init__(forecast, request_rates, thresholds)
        self.pool = pool
        self.current = None

    def observe_ready(self, counts):
        self.current = counts

    def target_from_counts(self, slot, ingress, output, waiting, *, arrivals, completions):
        reference, predicted = self.decision(slot, ingress, output, waiting, arrivals, completions)
        mix = predicted if any(predicted) else self.forecast[slot][:2]
        return self.pool.allocate(reference, mix, self.current)


class CacheForecastController(PoolController):
    def __init__(self, forecast, request_rates, thresholds, pool):
        if not pool.supports_cache_credit:
            raise ValueError("Cache capacity credit requires latency allocation")
        super().__init__(forecast, request_rates, thresholds, pool)
        self.uncached_fraction = 1.0

    def observe_prefill(self, raw_rate, uncached_rate):
        self.uncached_fraction = uncached_share(raw_rate, uncached_rate)

    def target_from_counts(self, slot, ingress, output, waiting, *, arrivals, completions):
        _, predicted = self.decision(slot, ingress, output, waiting, arrivals, completions)
        seasonal = self.forecast[slot]
        fraction = self.uncached_fraction
        work = predicted[0] * fraction, predicted[1]
        reference = target_for_rates(BASE[slot], seasonal, work, waiting, self.thresholds)
        return self.pool.allocate(reference, predicted if any(predicted) else seasonal[:2],
                                  self.current, uncached_fraction=fraction)


class TunedPoolController(Controller):
    """Apply the same catalog allocator to the current tuned controller."""
    def __init__(self, forecast, pool):
        super().__init__(forecast, True, 2.5, 4)
        self.pool = pool
        self.current = None

    def observe_ready(self, counts):
        self.current = counts

    def target(self, slot, ingress, output, waiting):
        reference = super().target(slot, ingress, output, waiting)
        mix = (ingress, output) if ingress + output else self.forecast[slot][:2]
        return self.pool.allocate(reference, mix, self.current)


def make_allocator(catalog, mode, capacity_margin=0):
    if mode == "throughput":
        if capacity_margin:
            raise ValueError("Capacity margin requires latency allocation")
        return AcceleratorPool(catalog)
    if mode == "latency":
        from latency_pool import LatencyPool
        return LatencyPool(catalog, capacity_margin)
    raise ValueError(f"Unknown allocator: {mode}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=Path(__file__).with_name("example_accelerators.json"))
    parser.add_argument("--allocator", choices=("latency", "throughput"), default="latency")
    parser.add_argument("--capacity-margin", type=float, default=0, help="Fractional extra calibrated capacity")
    parser.add_argument("--thresholds", nargs=3, metavar=("INPUT", "OUTPUT", "QUEUE"),
                        default=("1.5", "2.5", "4"))
    args = parser.parse_args()
    pool = make_allocator(json.loads(args.catalog.read_text(encoding="utf-8-sig")), args.allocator, args.capacity_margin)
    rng = Random(7)
    training = [make_day(rng) for _ in range(7)]
    forecast = fit_forecast(training)
    rates = [mean(len(day[i]) for day in training) / SLOT for i in range(len(BASE))]
    settings = float(args.thresholds[0]), float(args.thresholds[1]), int(args.thresholds[2])
    controller = PoolController(forecast, rates, settings, pool)
    schedule = [pool.allocate((n+1, t), seasonal[:2]) for (n, t), seasonal in zip(BASE, forecast)]
    trace = longer(make_day(Random(101)), 2, 2.02, 3)
    bill, times = replay(trace, forecast, schedule, controller, pool.chips)
    print("Initial workers:", dict(zip(pool.names, schedule[0])))
    print(f"Whole-window bill ${bill:.2f}, p95 {sorted(times)[ceil(.95*len(times))-1]:.3f}s")
