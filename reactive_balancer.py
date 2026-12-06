"""Quarter-hour controller and paired backtest against the published schedule."""
import argparse
from math import ceil, isfinite
from random import Random
from statistics import mean

from queue_replay_example import SLOT, make_days, replay

BASE = [(1, 0), (2, 0), (2, 1), (2, 1), (2, 1), (2, 0), (2, 0), (2, 0)]
WINDOW = 300


def choose_target(base, recent_input_rate, usual_input_rate, threshold, reserve):
    """Return desired total replica counts using ingress-side input tokens."""
    n, t = base
    if (not isfinite(usual_input_rate) or usual_input_rate <= 0
            or not isfinite(recent_input_rate) or recent_input_rate < 0):
        raise ValueError("Expected a positive reference rate and nonnegative recent rate")
    ratio = recent_input_rate / usual_input_rate
    extra = min(3, max(1, round(n * (ratio - 1)))) if ratio >= threshold else 0
    return n + reserve + extra, t


def targets(day, forecast, threshold, reserve):
    """Build each decision from the preceding slot only."""
    plan = [(BASE[0][0] + reserve, BASE[0][1])]
    for slot in range(1, len(day)):
        recent = sum(inp for offset, inp, _ in day[slot - 1]
                     if offset >= SLOT - WINDOW) / WINDOW
        plan.append(choose_target(BASE[slot], recent, forecast[slot - 1][0], threshold, reserve))
    return plan


def add_burst(day, first, factor, seed):
    """Superpose independent synthetic arrivals for three consecutive slots."""
    rng = Random(seed)
    result = []
    for i, jobs in enumerate(day):
        extra = []
        if first <= i < first + 3:
            for _ in range(round(len(jobs) * (factor - 1))):
                _, inp, out = rng.choice(jobs)
                extra.append((rng.random() * SLOT, inp, out))
        result.append(sorted(jobs + extra))
    return result


def evaluate(days, forecast, threshold=None, reserve=0):
    runs = []
    for day in days:
        schedule = BASE if threshold is None else targets(day, forecast, threshold, reserve)
        runs.append(replay(day, forecast, schedule))
    times = sorted(x for _, durations in runs for x in durations)

    return sum(cost for cost, _ in runs), times[ceil(.95 * len(times)) - 1], mean(x <= 2 for x in times)


def backtest():
    days = make_days(11)
    forecast = []
    for slot in range(len(BASE)):
        jobs = [job for day in days[:7] for job in day[slot]]
        forecast.append((sum(j[1] for j in jobs) / (7 * SLOT),
                         sum(j[2] for j in jobs) / (7 * SLOT),
                         mean(j[2] for j in jobs)))
    validation = [add_burst(days[7], 2, 1.45, 41), add_burst(days[8], 3, 1.55, 42)]
    held_out = [add_burst(days[9], 3, 1.50, 51), add_burst(days[10], 2, 1.60, 52)]
    feasible = []
    for reserve in (0, 1):
        for threshold in (1.15, 1.3, 1.5, float("inf")):
            cost, p95, on_time = evaluate(validation, forecast, threshold, reserve)
            print(f"Validation reserve={reserve} trigger={threshold}: ${cost:.2f}, p95 {p95:.3f}s")
            if p95 <= 2 and isfinite(threshold):
                feasible.append((cost, p95, threshold, reserve))
    if not feasible:
        raise SystemExit("No reactive candidate met the validation target.")
    _, _, threshold, reserve = min(feasible)
    print("Selected threshold and reserve:", threshold, reserve)
    for label, traces in [("Validation spike", validation), ("Held-out spike", held_out),
                          ("Held-out ordinary", days[9:])]:
        for policy, trigger in [("Frozen", None), ("Reserve only", float("inf")), ("Reactive", threshold)]:
            cost, p95, on_time = evaluate(traces, forecast, trigger, reserve if trigger is not None else 0)
            print(f"{label:18} {policy:8} ${cost:.2f}  {p95:.3f}s  {on_time:.2%}")



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    recommend = commands.add_parser("recommend", help="Emit desired totals for one boundary")
    recommend.add_argument("--slot", required=True, type=int, choices=range(len(BASE)))
    recommend.add_argument("--recent-rate", required=True, type=float, help="Input tokens/s")
    recommend.add_argument("--reference-rate", required=True, type=float, help="Input tokens/s")
    recommend.add_argument("--threshold", required=True, type=float)
    recommend.add_argument("--reserve", required=True, type=int, choices=(0, 1))
    recommend.add_argument("--output-rate", type=float)
    recommend.add_argument("--reference-output-rate", type=float)
    recommend.add_argument("--queue-depth", type=int)
    recommend.add_argument("--output-trigger", type=float)
    recommend.add_argument("--queue-step", type=int, default=4)
    forecast_cmd = commands.add_parser("forecast-recommend", help="Use forecast rates and queue pressure")
    forecast_cmd.add_argument("--slot", required=True, type=int, choices=range(len(BASE)))
    for name in ("seasonal-input", "seasonal-output", "arrival-ratio", "prompt-ratio", "response-ratio"):
        forecast_cmd.add_argument("--" + name, required=True, type=float)
    forecast_cmd.add_argument("--catalog", help="Allocate named workers from this accelerator JSON catalog")
    forecast_cmd.add_argument("--allocator", choices=("latency", "throughput"), help="Catalog allocation mode (default: latency)")
    forecast_cmd.add_argument("--capacity-margin", type=float, default=0, help="Fractional extra calibrated capacity")
    forecast_cmd.add_argument("--total-input-rate", type=float, help="Last five minutes of ingress tokens/s")
    forecast_cmd.add_argument("--uncached-input-rate", type=float, help="Last five minutes of dispatched prefill tokens/s")
    forecast_cmd.add_argument("--current-workers", help="JSON object of ready counts by accelerator name")
    forecast_cmd.add_argument("--input-trigger", type=float, default=1.5)
    forecast_cmd.add_argument("--output-trigger", type=float, default=2.5)
    forecast_cmd.add_argument("--queue-step", type=int, default=4)
    forecast_cmd.add_argument("--queue-depth", required=True, type=int)
    args = parser.parse_args()
    if args.command == "forecast-recommend":
        from demand_forecast import predict_rates, target_for_rates, uncached_share
        import json
        seasonal = (args.seasonal_input, args.seasonal_output)
        ratios = (args.arrival_ratio, args.prompt_ratio, args.response_ratio)
        if any(not isfinite(x) or x <= 0 for x in seasonal):
            parser.error("seasonal rates must be finite and positive")
        if args.queue_depth < 0 or any(not isfinite(x) or x < 0 for x in ratios):
            parser.error("ratios and queue depth must be finite and nonnegative")
        settings = (args.input_trigger, args.output_trigger, args.queue_step)
        if not all(isfinite(x) and x > 1 for x in settings[:2]) or settings[2] < 1:
            parser.error("rate triggers must exceed one and queue step must be positive")
        fraction = 1
        observed = (args.total_input_rate, args.uncached_input_rate)
        if any(v is not None for v in observed):
            if None in observed or args.allocator == "throughput":
                parser.error("Supply both cache telemetry rates; catalog operation requires latency allocation")
            try:
                fraction = uncached_share(*observed)
                if args.slot == 0:
                    fraction = 1
            except ValueError as exc:
                parser.error(str(exc))
        rates = predict_rates(seasonal, *ratios, (1, 0, 1)) if args.slot else seasonal
        if args.slot == 0:
            n, t = BASE[0][0] + 1, BASE[0][1]
        else:
            n, t = target_for_rates(BASE[args.slot], seasonal, (rates[0] * fraction, rates[1]), args.queue_depth, settings)
        desired = {"nvidia": n, "trainium": t}
        if (args.allocator or args.capacity_margin) and not args.catalog:
            parser.error("catalog allocation options require --catalog")
        if args.current_workers and not args.catalog:
            parser.error("--current-workers requires --catalog")
        if args.catalog:
            from accelerator_pool import make_allocator
            from pathlib import Path
            try:
                pool = make_allocator(json.loads(Path(args.catalog).read_text(encoding="utf-8-sig")), args.allocator or "latency", args.capacity_margin)
                current = None
                if args.current_workers:
                    state = json.loads(args.current_workers)
                    if not isinstance(state, dict) or set(state) - set(pool.names):
                        raise ValueError("Current workers must be a mapping of catalog names to counts")
                    current = tuple(state.get(name, 0) for name in pool.names)
                options = {'uncached_fraction': fraction} if fraction < 1 else {}
                counts = pool.allocate((n, t), rates if any(rates) else seasonal, current, **options)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                parser.error(str(exc))
            desired = dict(zip(pool.names, counts))
        print(json.dumps(desired))
        raise SystemExit(0)
    if args.command == "recommend":
        import json
        if not isfinite(args.threshold) or args.threshold <= 1:
            parser.error("threshold must be finite and greater than one")
        try:
            n, t = choose_target(BASE[args.slot], args.recent_rate, args.reference_rate,
                                 args.threshold, args.reserve)
        except ValueError as exc:
            parser.error(str(exc))
        signals = (args.output_rate, args.reference_output_rate, args.queue_depth)
        if any(value is not None for value in signals) or args.output_trigger is not None or args.queue_step != 4:
            if any(value is None for value in signals):
                parser.error("supply all three output and queue arguments together")
            from pressure_policy import pressure_target
            try:
                n, t = pressure_target(BASE[args.slot], args.recent_rate, args.reference_rate,
                                       *signals, args.threshold, args.reserve, args.output_trigger, args.queue_step)
            except ValueError as exc:
                parser.error(str(exc))
        print(json.dumps({"nvidia": n, "trainium": t}))
    else:
        backtest()


if __name__ == "__main__":
    main()
