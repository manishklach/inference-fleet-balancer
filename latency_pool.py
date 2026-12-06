"""Calibrate five-pool latency/load curves and compare frozen forecast allocators."""
from fleet_backend import kernels
import argparse
import json
from bisect import bisect_left
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from math import ceil, isfinite
from pathlib import Path
from random import Random
from statistics import mean

from accelerator_pool import AcceleratorPool, CapacityUnavailable
from forecast_comparison import report_forecast
from queue_replay_example import CHIPS, make_day
from seed_sweep import run_seed


def load_curve(samples, chip, output_length, mean_output):
    """Steady single-worker FCFS queue under an independently timed arrival stream."""
    if kernels is not None:
        return kernels.load_curve(samples, chip, output_length, mean_output)
    service = [inp / chip[0] + out * output_length / mean_output / chip[1]
               for inp, out, _ in samples]
    avg = mean(service)
    curve = []
    for pct in range(5, 100, 5):
        rate = pct / 100 / avg
        finish = arrival = 0.
        delays = []
        for i, ((_, _, gap), work) in enumerate(zip(samples, service)):
            arrival += gap / rate
            finish = max(arrival, finish) + work
            if i >= 512:
                delays.append(finish - arrival)
        curve.append((rate, sorted(delays)[ceil(.95 * len(delays)) - 1]))
    return curve


class LatencyPool(AcceleratorPool):
    supports_cache_credit = True

    def __init__(self, catalog, capacity_margin=0, training_jobs=None):
        if not isfinite(capacity_margin) or capacity_margin < 0:
            raise ValueError('Capacity margin must be finite and nonnegative')
        self.capacity_margin = capacity_margin
        super().__init__(catalog)
        rng = Random(7)
        jobs = training_jobs if training_jobs is not None else [job for _ in range(7) for slot in make_day(rng) for job in slot]
        sample_rng = Random(917)
        samples = [(inp, out, sample_rng.expovariate(1))
                   for _, inp, out, *_ in sample_rng.choices(jobs, k=4608)]
        self.mean_input = mean(x[0] for x in samples)
        mean_output = mean(x[1] for x in samples)
        self.lengths = (64, 96, 128, 160, 192, 224, 256, 320, 384, 512)
        self.curves = {}
        self.safe_rates = {}
        for chip in dict.fromkeys([*self.chips, *CHIPS]):
            curves = [load_curve(samples, chip, length, mean_output) for length in self.lengths]
            self.curves[chip] = curves
            self.safe_rates[chip] = [max((r for r, p95 in c if p95 <= 2), default=0)
                                     for c in curves]

    def allocate(self, reference, predicted, current=None, uncached_fraction=1):
        inp, out = predicted
        if not isfinite(inp) or not isfinite(out) or inp <= 0 or out < 0:
            raise ValueError("Latency calibration requires positive input rate and nonnegative output rate")
        arrival_rate = inp / self.mean_input
        bin_index = bisect_left(self.lengths, out / arrival_rate)
        if bin_index == len(self.lengths):
            raise CapacityUnavailable("Predicted output length exceeds the calibration range")
        shares = [self.safe_rates[c][bin_index] for c in self.chips]
        # Both terms are requests/s: offered load and the reference fleet floor.
        required = max(arrival_rate, sum(n * self.safe_rates[c][bin_index]
                                         for n, c in zip(reference, CHIPS)))
        if not 0 <= uncached_fraction <= 1:
            raise ValueError("Uncached input fraction must be between zero and one")
        if uncached_fraction < 1:
            # Scale each full-prefill safe rate by its modeled service-time reduction.
            shares = [share * (inp / p + out / d) / max(1e-12, inp * uncached_fraction / p + out / d)
                      for share, (p, d, _, _) in zip(shares, self.chips)]
        return self.choose_counts(required * (1 + self.capacity_margin), shares, current)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=Path(__file__).with_name("example_accelerators.json"))
    parser.add_argument("--show-curves", action="store_true", help="Print request/s and p95 by profile and length")
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_text(encoding="utf-8-sig"))
    pool = LatencyPool(catalog)
    if args.show_curves:
        print("profile,mean_output_tokens,requests_per_second,p95_seconds")
        for name, chip in zip(pool.names, pool.chips):
            for length, curve in zip(pool.lengths, pool.curves[chip]):
                for rate, p95 in curve:
                    print(f"{name},{length},{rate:.5f},{p95:.5f}")
    else:
        factors = range(198, 207, 2)
        run = partial(run_seed, factors=factors, compare_forecast=True, thresholds=(1.5, 1.9, 4),
                      catalog=catalog, latency_pool=pool)
        with ProcessPoolExecutor(max_workers=4) as workers:
            batches = list(workers.map(run, range(101, 137)))
        report_forecast(batches, factors)
