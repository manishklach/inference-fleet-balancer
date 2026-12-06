"""Select fleet schedules by replaying validation requests."""
from fleet_backend import kernels
from collections import deque
from dataclasses import dataclass, field
from heapq import heappop, heappush
from math import ceil
from random import Random
from statistics import mean

# Eight 15-minute slots per synthetic operating day.
SLOT = 900
CHIPS = [(6000, 1000, 3.0, 120), (9000, 400, 2.0, 240)]  # Nvidia, Trainium


def make_day(rng=None):
    if rng is None:
        rng = Random(7)
    day = []
    for slot in range(8):
        requests = []
        time = 0
        rate = (4, 5, 7, 9, 8, 6, 5, 4)[slot]
        while (time := time + rng.expovariate(rate)) < SLOT:
            inp = max(1, round(rng.lognormvariate(6.55, .5)))
            out = max(1, round(rng.lognormvariate(4.15 + .08 * slot, .8)))
            requests.append((time, inp, out))
        day.append(requests)
    return day


def make_days(count, seed=7):
    rng = Random(seed)
    return [make_day(rng) for _ in range(count)]


@dataclass(eq=False)
class Worker:
    kind: int
    launch: float
    actual_free: float
    # Each pending job stores its simulated completion and predicted duration.
    pending: deque = field(default_factory=deque)
    predicted_work: float = 0
    head_start: float = 0

    def observe(self, now):
        # Deliver only completion events that have already happened.
        while self.pending and self.pending[0][0] <= now:
            self.head_start, duration = self.pending.popleft()
            self.predicted_work -= duration

    def estimate(self, now, chips=CHIPS, overdue_reserve=False):
        ready = self.launch + chips[self.kind][3]
        if not self.pending:
            return max(now, ready)
        head_duration = self.pending[0][1]
        elapsed = max(0, now - self.head_start)
        estimate = max(now, ready) + self.predicted_work - min(elapsed, head_duration)
        if overdue_reserve and elapsed >= head_duration:
            # An unfinished overdue head gets one predicted service duration.
            estimate += head_duration
        return estimate


def replay(day, forecast, schedule, boundary=None, chips=CHIPS, on_request=None, cache=None, overdue_reserve=False):
    worker_type = Worker if kernels is None else kernels.NativeWorker
    workers, latency = [], []
    cost = 0

    completions, starts = [], []

    def bill(w, end):
        return chips[w.kind][2] * (max(end, w.actual_free) - w.launch) / 3600

    for slot, requests in enumerate(day):
        now = slot * SLOT
        expected_output = forecast[slot][2]
        targets = schedule[slot]
        if boundary is not None and slot:
            completed_tokens = completed_count = 0
            window = boundary.window
            while completions and completions[0][0] < now:
                end, tokens = heappop(completions)
                if end >= now - window:
                    completed_tokens += tokens
                    completed_count += 1
            while starts and starts[0] <= now:
                heappop(starts)
            inputs = [job[1] for job in day[slot - 1] if job[0] >= SLOT - window]
            ingress = sum(inputs)
            if cache is not None and hasattr(boundary, "observe_prefill"):
                boundary.observe_prefill(ingress / window, cache.recent_uncached(now, window))
            signals = (slot, ingress / window, completed_tokens / window, len(starts))
            if hasattr(boundary, "observe_ready"):
                ready = [0] * len(chips)
                for worker in workers:
                    if worker.launch + chips[worker.kind][3] <= now:
                        ready[worker.kind] += 1
                boundary.observe_ready(ready)
            if hasattr(boundary, "target_from_counts"):
                targets = boundary.target_from_counts(*signals, arrivals=len(inputs), completions=completed_count)
            else:
                targets = boundary.target(*signals)
        if (len(targets) != len(chips) or not any(targets)
                or any(type(n) is not int or n < 0 for n in targets)):
            raise ValueError('Supply one nonnegative integer count per chip and at least one worker')
        for kind, wanted in enumerate(targets):
            # Same scale-down rule for both routers: retire newest first.
            current = [w for w in workers if w.kind == kind]
            for w in current[wanted:]:
                workers.remove(w)
                cost += bill(w, now)
            for _ in range(wanted - len(current)):
                launch = -chips[kind][3] if slot == 0 else now
                workers.append(worker_type(kind, launch, launch + chips[kind][3]))

        if cache is not None:
            cache.keep_workers(workers)
        if kernels is not None:
            kernels.route_slot(workers, requests, chips, expected_output, now, slot, cache,
                               boundary is not None, completions, starts, on_request, latency, overdue_reserve)
            continue
        for job in requests:
            offset, inp, actual_out = job[:3]
            arrival = now + offset
            predicted = [inp / p + expected_output / d for p, d, _, _ in chips]
            for w in workers:
                w.observe(arrival)

            if cache is not None:
                cache.advance(arrival)

            def finish_score(w):
                start = w.estimate(arrival, chips, overdue_reserve)
                saved = cache.estimate(w, job) / chips[w.kind][0] if cache is not None else 0
                return start + predicted[w.kind] - saved

            w = min(workers, key=finish_score)
            # Only the simulator uses actual output after dispatch.
            start = max(arrival, w.actual_free)
            p, d, _, _ = chips[w.kind]
            uncached = inp if cache is None else cache.dispatch(w, job, arrival)
            w.actual_free = start + uncached / p + actual_out / d
            if cache is not None:
                cache.on_finish(w, job, w.actual_free)
            if boundary is not None:
                heappush(completions, (w.actual_free, actual_out))
                if start > arrival:
                    heappush(starts, start)
            if not w.pending:
                w.head_start = max(arrival, w.launch + chips[w.kind][3])
                w.predicted_work = 0
            estimate = predicted[w.kind]
            if cache is not None and cache.aware_routing:
                estimate -= (inp - uncached) / p
            w.pending.append((w.actual_free, estimate))
            w.predicted_work += estimate
            latency.append(w.actual_free - arrival)
            if on_request is not None:
                on_request(slot, offset, w.kind, start - arrival, w.actual_free - start)
    cost += sum(bill(w, len(day) * SLOT) for w in workers)
    return cost, latency


def score(days, forecast, schedule):
    cost, latency = 0, []
    for day in days:
        c, lags = replay(day, forecast, schedule)
        cost += c
        latency.extend(lags)
    latency.sort()
    return cost, latency[ceil(.95 * len(latency)) - 1], mean(x <= 2 for x in latency)


def candidates(forecast, mixed):
    # Use training demand to identify the three busiest slots.
    load = [inp / CHIPS[0][0] + out / CHIPS[0][1] for inp, out, _ in forecast]
    peak = set(sorted(range(len(load)), key=load.__getitem__)[-3:])
    plans = []
    for n in range(7):
        for t in range(7 if mixed else 1):
            if n + t == 0:
                continue
            for extra_n, extra_t in [(0, 0), (1, 0), (2, 0)] + (
                [(0, 1), (0, 2), (1, 1)] if mixed else []
            ):
                schedule = [(n + extra_n, t + extra_t) if i in peak else (n, t)
                            for i in range(len(load))]
                # Scheduled runtime excludes prewarming and drain costs.
                floor = sum(a * CHIPS[0][2] + b * CHIPS[1][2]
                            for a, b in schedule) * SLOT / 3600
                plans.append((floor, schedule))
    return sorted(plans)


def select(days, forecast, mixed, cache):
    best = None
    for floor, schedule in candidates(forecast, mixed):
        if best and floor * len(days) > best[0][0]:
            break
        key = tuple(schedule)
        if key not in cache:
            cache[key] = score(days, forecast, schedule)
        metrics = cache[key]
        if metrics[1] <= 2 and (best is None or metrics[:2] < best[0][:2]):
            best = metrics, schedule
    if best is None:
        raise ValueError("No candidate met validation p95 <= 2 seconds")
    return best


def rebalance(days, forecast, baseline, mixed, cache):
    """Greedy descent over whole-day schedules, changing one slot at a time."""
    metrics, schedule = baseline
    while True:
        best_metrics, best_schedule = metrics, schedule
        for slot, (n, t) in enumerate(schedule):
            alternatives = [(n - 1, t), (n, t - 1)]
            if mixed:
                alternatives.extend([(n - 1, t + 1), (n + 1, t - 2)])
            for a, b in alternatives:
                if min(a, b) < 0 or a + b == 0:
                    continue
                trial = schedule.copy()
                trial[slot] = (a, b)
                key = tuple(trial)
                if key not in cache:
                    cache[key] = score(days, forecast, trial)
                result = cache[key]
                if result[1] <= 2 and result[0] < best_metrics[0]:
                    best_metrics, best_schedule = result, trial
        if best_schedule is schedule:
            return metrics, schedule
        metrics, schedule = best_metrics, best_schedule


if __name__ == "__main__":
    days = make_days(11)
    forecast = []
    for slot in range(8):
        jobs = [job for day in days[:7] for job in day[slot]]
        forecast.append((sum(j[1] for j in jobs) / (7 * SLOT),
                         sum(j[2] for j in jobs) / (7 * SLOT),
                         mean(j[2] for j in jobs)))
    cache = {}
    for label, mixed in [("Nvidia only", False), ("Mixed", True)]:
        baseline = select(days[7:9], forecast, mixed, cache)
        flexible = rebalance(days[7:9], forecast, baseline, mixed, cache)
        for policy, (validation, schedule) in [("base/peak", baseline),
                                               ("15-minute", flexible)]:
            test = score(days[9:], forecast, schedule)
            print(label, policy, schedule)
            for split, (cost, p95, fraction) in [("validation", validation), ("test", test)]:
                print(f"  {split:10} ${cost:.2f}  p95={p95:.3f}s  on time={fraction:.2%}")
