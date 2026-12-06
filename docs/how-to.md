# Run the reactive balancer

Clone the repository and run with Python 3.11. Both scripts use the standard library.

```sh
git clone https://github.com/manishklach/inference-fleet-balancer.git
cd inference-fleet-balancer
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
