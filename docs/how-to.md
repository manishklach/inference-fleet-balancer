# Run the reactive balancer

For the standalone C++ reserve study, including local builds, EC2 benchmarking and cleanup, use the [C++ how-to](how-to-benchmark.md).

Clone the repository and run with Python 3.11. Both scripts use the standard library.

```sh
git clone https://github.com/manishklach/inference-fleet-load-balancer.git
cd inference-fleet-load-balancer
python queue_replay_example.py
python reactive_balancer.py
```

The first script reconstructs the frozen schedule. The second uses that published schedule and prints trigger selection, validation metrics and paired held-out comparisons.

## Request a target

At minute 60 (slot 4), suppose ingress accepted 2.4 million input tokens in the preceding five minutes, or 8,000 tokens/s. The training reference for the preceding slot is 5,000 tokens/s.

```sh
python reactive_balancer.py recommend --slot 4 --recent-rate 8000 --reference-rate 5000 --threshold 1.5 --reserve 1
```

The result is `{"nvidia": 4, "trainium": 1}`. Two Nvidia workers and one Trainium belong to the baseline. One Nvidia is the reserve. The 1.6 traffic ratio triggers a fourth Nvidia. The command emits desired totals. It performs no provisioning.

## Deploy a controller around the decision function

1. Fit reference rates and a baseline for your model. Replace the example's eight-slot window with the slots in your operating day and define its timezone. Measure actual service times, startup and costs. Choose threshold and reserve on validation and freeze them for testing.
2. At each quarter-hour T, measure accepted input tokens during [T−300 seconds, T) and divide by 300. Include queued arrivals. Compare against the historical reference for the preceding slot and pass the upcoming slot's base counts to `choose_target(base, recent_input_rate, usual_input_rate, threshold, reserve)`. For the first slot, prewarm base plus reserve. Treat a missing observation separately from a measured zero. Keep the previous target if telemetry is missing or the reference is zero.
3. Start in shadow mode. Log the boundary, telemetry timestamp, observed and expected rates, target counts, and ready and starting replicas. Compare recommendations with available quota and actual model readiness times.
4. Connect the desired totals to your worker pools. For example, a Kubernetes CronJob could reconcile two Deployments every 15 minutes, each configured with the appropriate model image and chip placement. Count pending launches toward desired replicas, make retries idempotent, and use a single active reconciler per pool. Route only to ready workers and drain existing work before termination. The repository supplies the decision CLI; the telemetry reader and provider adapter are integration points.
5. Roll out on a bounded pool. Track end-to-end p95, misses by slot, queue depth, startup lag and actual cost. To roll back, stop the reactive reconciler, restore the current frozen schedule and drain excess workers.

[Backtest results](../README.md#reacting-to-unexpected-traffic)

## Use forecast-based recommendations

The optional forecast controller runs at the same quarter-hour boundary as the tuned controller. For a live service, pass the seasonal input/output rates for the upcoming slot, the last five minutes of arrival rate divided by the preceding slot's usual request rate, and mean prompt and completed-response lengths divided by their respective preceding-slot norms. Use a neutral length ratio of 1 when its sample is empty. Queue depth is the current count of waiting requests.

```sh
python reactive_balancer.py forecast-recommend --slot 4 --seasonal-input 6000 --seasonal-output 800 --arrival-ratio 1 --prompt-ratio 1 --response-ratio 2.6 --queue-depth 0
```

This example emits six Nvidia and one Trainium as desired totals. The frozen weights are (1, 0, 1) for arrival rate, prompt size, and completed response size. The first slot uses base plus reserve. The same decision function serves the recommendation CLI and the paired forecast backtest. The existing recommendation command still uses its original control rule.

## Configure accelerator pools

Create a copy of the [example catalog](../example_accelerators.json) for your model. Each key names a pool. Fill in measured prefill and decode throughput in tokens/s, hourly rental price, startup time in seconds, and the maximum eligible replicas. A limit of zero disables a type. Additional ASICs use the same schema. Benchmark the same model, precision, serving runtime and workload on each pool. These profiles power simulated routing, billing and target selection; production provisioning requires a pool adapter and a compatible compiled model for each platform.

For example, request validation-selected forecast settings and named totals with:

```sh
python reactive_balancer.py forecast-recommend --slot 4 --seasonal-input 6000 --seasonal-output 800 --arrival-ratio 1 --prompt-ratio 1 --response-ratio 2.6 --queue-depth 0 --input-trigger 1.5 --output-trigger 1.9 --queue-step 4 --catalog example_accelerators.json
```

For a running fleet, also pass `--current-workers` with a JSON object of ready counts, for example `'{"nvidia":2,"trainium":1,"amd":0,"tpu":0,"positron":0}'` in a POSIX shell. Current counts constrain capacity retirement. Without current counts the CLI chooses a fresh mix. If no feasible mix fits the limits the command reports an error; retain the last healthy deployment until capacity is available. Route only to ready replicas, track starts separately in your provider adapter, and drain retiring workers. The sample catalog uses startup times shorter than the decision interval; calibrate partial readiness explicitly for pools that span multiple intervals.

### Choose the catalog allocator

Catalog recommendations now default to `--allocator latency`. For the same inputs, pass `--allocator throughput` to reproduce the earlier planner. The resulting JSON still gives desired totals per named accelerator. Both modes use the catalog's rates, prices, startup times and replica limits. The latency allocator calibrates from synthetic training traffic at construction; keep an initialized instance for repeated decisions. Inspect its simulated curves with `python latency_pool.py --show-curves`. For a production integration, profile actual service latency across request mixes, concurrency and batching on your runtime before using the capacity estimates.

### Use total and uncached input telemetry

Add `--total-input-rate` and `--uncached-input-rate` to the forecast recommendation command for cache-aware planning. Both rates must cover the same requests dispatched over the trailing five minutes. For example, 6,000 total input tokens/s and 2,400 actually requiring prefill imply a next-slot uncached fraction of 0.4. Report measured zero separately from missing telemetry; omit both arguments for the original forecast. Include the latency catalog to convert the predicted prefill savings into named fleet targets. The CLI uses its standard calibration; the multi-turn experiment calibrates against its own training prompt distribution.

To use cache-aware routing in replay, supply a fresh `PrefixCache(aware_routing=True)` for each operating window and multi-turn records of the form `(arrival_offset, total_input_tokens, output_tokens, session_id, shared_prefix_tokens)`. Set routing awareness to false to preserve the same physical cache with cache-blind routing. The synthetic session ID represents one append-only lineage. In production a session identifier alone is insufficient: match the actual token prefix and model/cache compatibility on each ready worker. Forecasting takes the uncached rate observed on the worker that actually serves each request.
