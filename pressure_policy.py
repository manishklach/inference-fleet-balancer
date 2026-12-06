"""Online input, completed-output and waiting-request controller."""
from math import ceil, isfinite
from statistics import mean

from reactive_balancer import BASE, WINDOW, add_burst, choose_target
from queue_replay_example import SLOT, make_day, replay


def pressure_target(base, ingress, usual_input, output, usual_output, waiting,
                    threshold=1.5, reserve=1, output_trigger=None, queue_step=4):
    if not isfinite(output) or output < 0 or not isfinite(usual_output) or usual_output <= 0:
        raise ValueError("Expected nonnegative output and a positive output reference")
    if waiting < 0:
        raise ValueError("Waiting count must be nonnegative")
    if output_trigger is None:
        output_trigger = threshold
    if not output_trigger > 1 or queue_step < 1:
        raise ValueError("Output trigger must exceed one and queue step must be positive")
    input_count, t = choose_target(base, ingress, usual_input, threshold, reserve)
    n = base[0]
    output_ratio = output / usual_output
    output_extra = min(3, max(1, round(n * (output_ratio - 1)))) if output_ratio >= output_trigger else 0
    queue_extra = min(3, waiting // queue_step)
    return max(input_count, n + reserve + max(output_extra, queue_extra)), t


class Controller:
    window = WINDOW

    def __init__(self, forecast, multi, output_trigger=1.5, queue_step=4):
        self.forecast = forecast
        self.multi = multi
        self.output_trigger = output_trigger
        self.queue_step = queue_step

    def target(self, slot, ingress, output, waiting):
        usual_input, usual_output, _ = self.forecast[slot - 1]
        if self.multi:
            return pressure_target(BASE[slot], ingress, usual_input, output, usual_output, waiting,
                                   output_trigger=self.output_trigger, queue_step=self.queue_step)
        return choose_target(BASE[slot], ingress, usual_input, 1.5, 1)


def longer(day, first, factor, duration=3):
    return [[(at, inp, round(out * factor) if first <= slot < first + duration else out)
             for at, inp, out in jobs] for slot, jobs in enumerate(day)]


def fit_forecast(training_days):
    forecast = []
    for slot in range(len(BASE)):
        jobs = [job for day in training_days for job in day[slot]]
        forecast.append((sum(j[1] for j in jobs) / (len(training_days) * SLOT),
                         sum(j[2] for j in jobs) / (len(training_days) * SLOT), mean(j[2] for j in jobs)))
    return forecast


def backtest():
    days = [make_day() for _ in range(11)]
    forecast = fit_forecast(days[:7])
    validation = [
        [longer(days[7], 2, 1.8), longer(days[8], 3, 2.0)],
        [add_burst(days[7], 2, 1.45, 41), add_burst(days[8], 3, 1.55, 42)],
        days[7:9],
    ]
    candidates = []
    for trigger in (1.5, 2.0, 2.5):
        for step in (4, 8, 16):
            policy = Controller(forecast, True, trigger, step)
            scores = [evaluate(traces, forecast, policy) for traces in validation]
            cost = sum(row[0] for row in scores)
            worst = max(row[1] for row in scores)
            print(f"Validation {trigger}x / {step}: ${cost:.2f}, worst p95 {worst:.3f}s")
            if worst <= 2:
                candidates.append((cost, worst, trigger, step))
    if not candidates:
        raise SystemExit("No trigger pair met the target in every validation scenario.")
    _, _, trigger, step = min(candidates)
    print(f"Selected {trigger}x / {step}")
    policies = [("input only", Controller(forecast, False)),
                ("published", Controller(forecast, True)),
                ("tuned", Controller(forecast, True, trigger, step))]
    scenarios = [
        ("Held-out longer", [longer(days[9], 3, 1.9), longer(days[10], 2, 2.1)]),
        ("Held-out volume", [add_burst(days[9], 3, 1.50, 51), add_burst(days[10], 2, 1.60, 52)]),
        ("Held-out ordinary", days[9:]),
    ]
    for name, traces in scenarios:
        for label, policy in policies:
            cost, p95, fraction = evaluate(traces, forecast, policy)
            print(name, label, f"${cost:.2f} {p95:.3f}s {fraction:.2%}",
                  "PASS" if p95 <= 2 else "MISS")


def evaluate(traces, forecast, policy, arrival_slots=None, *, pool=None, controller_factory=None):
    cost, times = 0, []
    schedule = [(n + 1, t) for n, t in BASE]
    if pool is not None:
        schedule = [pool.allocate(counts, slot[:2]) for counts, slot in zip(schedule, forecast)]
    for index, day in enumerate(traces):
        if pool is None:
            bill, latency = replay(day, forecast, schedule, policy)
        else:
            bill, latency = replay(day, forecast, schedule, controller_factory(), chips=pool.chips)
        cost += bill
        if arrival_slots is not None:
            # Replay records one end-to-end latency per arrival, in arrival order.
            first, stop = arrival_slots[index]
            begin = sum(len(slot) for slot in day[:first])
            count = sum(len(slot) for slot in day[first:stop])
            latency = latency[begin:begin + count]
        times.extend(latency)
    times.sort()
    return cost, times[ceil(.95 * len(times)) - 1], mean(x <= 2 for x in times)


if __name__ == "__main__":
    backtest()
