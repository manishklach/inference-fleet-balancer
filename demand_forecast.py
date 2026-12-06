"""Forecast the next slot's offered input and output token rates."""
import argparse
from bisect import bisect_left
from itertools import product
from math import isfinite
from random import Random
from statistics import mean

from pressure_policy import Controller, fit_forecast, longer, pressure_target
from queue_replay_example import SLOT, make_day, replay
from reactive_balancer import BASE, WINDOW, add_burst


def predict_rates(seasonal, arrival_ratio, prompt_ratio, response_ratio, weights):
    """Blend recent traffic and per-request sizes with the time-slot baseline."""
    arrival_weight, prompt_weight, response_weight = weights
    volume = 1 + arrival_weight * (arrival_ratio - 1)
    prompt = 1 + prompt_weight * (prompt_ratio - 1)
    response = 1 + response_weight * (response_ratio - 1)
    return seasonal[0] * volume * prompt, seasonal[1] * volume * response


def uncached_share(total_rate, uncached_rate):
    """Persistence predictor for the share of next-slot input requiring prefill."""
    if not all(isfinite(x) for x in (total_rate, uncached_rate)) or not 0 <= uncached_rate <= total_rate:
        raise ValueError("Require finite input rates with 0 <= uncached <= total")
    return uncached_rate / total_rate if total_rate else 1


def forecast_target(base, seasonal, arrival_ratio, prompt_ratio, response_ratio, waiting,
                    thresholds=(1.5, 2.5, 4)):
    predicted_in, predicted_out = predict_rates(seasonal, arrival_ratio, prompt_ratio,
                                                response_ratio, (1, 0, 1))
    return target_for_rates(base, seasonal, (predicted_in, predicted_out), waiting, thresholds)


def target_for_rates(base, seasonal, predicted, waiting, thresholds):
    predicted_in, predicted_out = predicted
    return pressure_target(base, predicted_in, seasonal[0], predicted_out, seasonal[1],
                           waiting, threshold=thresholds[0], output_trigger=thresholds[1], queue_step=thresholds[2])


class ForecastController:
    window = WINDOW

    def __init__(self, forecast, request_rates, thresholds=(1.5, 2.5, 4)):
        self.forecast = forecast
        self.request_rates = request_rates
        self.thresholds = thresholds

    def target_from_counts(self, slot, ingress, output, waiting, *, arrivals, completions):
        return self.decision(slot, ingress, output, waiting, arrivals, completions)[0]

    def decision(self, slot, ingress, output, waiting, arrivals, completions):
        ref_in, _, ref_length = self.forecast[slot - 1]
        usual_rate = self.request_rates[slot - 1]
        arrival_ratio = arrivals / self.window / usual_rate
        prompt_ratio = ingress * self.window / arrivals / (ref_in / usual_rate) if arrivals else 1
        response_ratio = output * self.window / completions / ref_length if completions else 1
        seasonal = self.forecast[slot]
        rates = predict_rates(seasonal, arrival_ratio, prompt_ratio, response_ratio, (1, 0, 1))
        return target_for_rates(BASE[slot], seasonal, rates, waiting, self.thresholds), rates


def observations(day, forecast, request_rates):
    schedule = [(n + 1, t) for n, t in BASE]
    _, delays = replay(day, forecast, schedule, Controller(forecast, False))
    arrivals = ((i * SLOT + offset, out) for i, jobs in enumerate(day)
                for offset, _, out in jobs)
    ends = sorted((arrival + delay, out) for (arrival, out), delay in zip(arrivals, delays))
    end_times = [end for end, _ in ends]
    for i in range(1, len(day)):
        cutoff = i * SLOT
        recent = [job for job in day[i-1] if job[0] >= SLOT - WINDOW]
        left, right = (bisect_left(end_times, t) for t in (cutoff - WINDOW, cutoff))
        finished = ends[left:right]
        ref_in, _, ref_length = forecast[i-1]
        ref_rate = request_rates[i-1]
        prompt_ratio = mean(job[1] for job in recent) / (ref_in / ref_rate) if recent else 1
        response_ratio = mean(out for _, out in finished) / ref_length if finished else 1
        features = forecast[i], len(recent) / WINDOW / ref_rate, prompt_ratio, response_ratio
        actual = tuple(sum(job[j] for job in day[i]) / SLOT for j in (1, 2))
        yield features, actual


def errors(samples, weights):
    input_errors, output_errors = [], []
    for features, actual in samples:
        inp, out = predict_rates(*features, weights)
        input_errors.append(abs(inp - actual[0]))
        output_errors.append(abs(out - actual[1]))
    return mean(input_errors), mean(output_errors)


def scenarios(days):
    return [*days, *(longer(day, 2 + i % 2, 2.0) for i, day in enumerate(days)),
            *(add_burst(day, 2 + i % 2, 1.5, 800 + i) for i, day in enumerate(days))]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weights", type=float, nargs=3, metavar=("ARRIVALS", "PROMPT", "OUTPUT"),
                        help="Override validation-selected persistence weights (0 to 1)")
    args = parser.parse_args()
    if args.weights and not all(0 <= w <= 1 for w in args.weights):
        parser.error("weights must be between 0 and 1")
    rng = Random(7)
    days = [make_day(rng) for _ in range(11)]
    forecast = fit_forecast(days[:7])
    request_rates = [mean(len(d[i]) for d in days[:7]) / SLOT for i in range(len(BASE))]
    def samples(split):
        return [row for day in scenarios(split) for row in observations(day, forecast, request_rates)]
    validation = samples(days[7:9])
    held_out = samples(days[9:])
    # Equal weight for the two errors after normalization to training rates.
    scales = [mean(slot[j] for slot in forecast) for j in (0, 1)]
    def loss(weights):
        return sum(err / scale for err, scale in zip(errors(validation, weights), scales))
    selected = args.weights or min(product((0, .5, 1), repeat=3), key=loss)
    print("Persistence weights (arrival rate, mean prompt, mean completed response):", selected)
    for name, weights in [("Seasonal", (0, 0, 0)), ("Extended", selected)]:
        inp, out = errors(held_out, weights)
        print(f"{name} held-out mean absolute error: input {inp:.2f}, output {out:.2f} tokens/s")
