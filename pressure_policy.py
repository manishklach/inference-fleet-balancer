"""Online input, completed-output and waiting-request controller."""
from math import ceil, isfinite
from statistics import mean

from reactive_balancer import BASE, WINDOW, add_burst, choose_target
from queue_replay_example import SLOT, make_day, replay


def pressure_target(base, ingress, usual_input, output, usual_output, waiting,
                    threshold=1.5, reserve=1):
    if not isfinite(output) or output < 0 or not isfinite(usual_output) or usual_output <= 0:
        raise ValueError("Expected nonnegative output and a positive output reference")
    if waiting < 0:
        raise ValueError("Waiting count must be nonnegative")
    input_count, t = choose_target(base, ingress, usual_input, threshold, reserve)
    n = base[0]
    output_ratio = output / usual_output
    output_extra = min(3, max(1, round(n * (output_ratio - 1)))) if output_ratio >= threshold else 0
    queue_extra = min(3, waiting // 4)
    return max(input_count, n + reserve + max(output_extra, queue_extra)), t


class Controller:
    window = WINDOW

    def __init__(self, forecast, multi):
        self.forecast = forecast
        self.multi = multi

    def target(self, slot, ingress, output, waiting):
        usual_input, usual_output, _ = self.forecast[slot - 1]
        if self.multi:
            return pressure_target(BASE[slot], ingress, usual_input, output, usual_output, waiting)
        return choose_target(BASE[slot], ingress, usual_input, 1.5, 1)


def longer(day, first, factor):
    return [[(at, inp, round(out * factor) if first <= slot < first + 3 else out)
             for at, inp, out in jobs] for slot, jobs in enumerate(day)]


def backtest():
    days = [make_day() for _ in range(11)]
    forecast = []
    for slot in range(len(BASE)):
        jobs = [job for day in days[:7] for job in day[slot]]
        forecast.append((sum(j[1] for j in jobs) / (7 * SLOT),
                         sum(j[2] for j in jobs) / (7 * SLOT), mean(j[2] for j in jobs)))
    scenarios = [
        ("Validation longer", [longer(days[7], 2, 1.8), longer(days[8], 3, 2.0)]),
        ("Held-out longer", [longer(days[9], 3, 1.9), longer(days[10], 2, 2.1)]),
        ("Held-out volume", [add_burst(days[9], 3, 1.50, 51), add_burst(days[10], 2, 1.60, 52)]),
        ("Held-out ordinary", days[9:]),
    ]
    schedule = [(n + 1, t) for n, t in BASE]
    for name, traces in scenarios:
        for multi in (False, True):
            cost, times = 0, []
            for day in traces:
                bill, latency = replay(day, forecast, schedule, Controller(forecast, multi))
                cost += bill
                times.extend(latency)
            times.sort()
            p95 = times[ceil(.95 * len(times)) - 1]
            print(name, "multi" if multi else "input", f"${cost:.2f} {p95:.3f}s",
                  f"{mean(x <= 2 for x in times):.2%}", "PASS" if p95 <= 2 else "MISS")


if __name__ == "__main__":
    backtest()
