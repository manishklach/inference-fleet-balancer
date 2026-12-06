# Choosing an inference fleet by replaying requests

This standard-library Python example selects Nvidia and Trainium instance counts by replaying individual requests. Its objective is the lowest simulated bill among candidate schedules whose validation p95 end-to-end latency is at most 2 seconds. A second search applies the same rule to Nvidia-only schedules.

## Run the example

With Python 3.11, run `python queue_replay_example.py`. No accounts, hardware, packages, or input files are required. The script prints instance counts for each slot as (Nvidia, Trainium), then the validation and held-out metrics. All dollar amounts and hardware rates are illustrative.

## Reproduced results

Each split covers two synthetic two-hour operating windows. Each row reports the total bill for that split and the nearest-rank p95 across its pooled requests. On time means completion within 2 seconds of arrival, including queueing.

| Fleet | Off-peak | Peak | Validation cost / p95 | Held-out cost / p95 | Held-out on time |
| --- | --- | --- | --- | --- | --- |
| Nvidia only | 2 Nvidia | 3 Nvidia | $28.90 / 0.849 s | $28.90 / 0.884 s | 99.79% |
| Both chips available | 2 Nvidia | 2 Nvidia + 1 Trainium | $27.40 / 1.028 s | $27.40 / 1.064 s | 99.62% |

The mixed schedule saves $1.50 (5.2%) on the held-out trace. Its p95 rises by 180 ms and stays within the target. Both policies retain two Nvidia instances for the whole window. Their only difference is the peak worker: for two 45-minute peaks, the $1/hour price difference accounts for the savings.

## Traffic and chronological split

The generator uses seed 7 and eight 15-minute slots per day. Poisson arrivals vary by slot. Input and output lengths are lognormal, with output lengths increasing later in the window. Days 1–7 fit separate time-of-day means for input and output tokens per second and mean output length per request. Days 8–9 select a schedule. Days 10–11 score the frozen choice. Both policies see identical arrivals and token lengths.

## Search and selection

Rank slots by forecast input rate divided by Nvidia prefill throughput plus forecast output rate divided by Nvidia decode throughput. The three highest-ranked slots form the peak (slots 3–5, counting from 1). Search zero through six base instances of each permitted type, with at least one base worker, and zero through two additional peak workers in every permitted combination. A fleet that permits both chips may choose all Nvidia or all Trainium.

Replay each candidate on validation, discarding candidates above the p95 target. Minimize actual billed cost, breaking cost ties by lower validation p95. Scheduled instance-hours provide a lower bound on the bill because prewarming and draining can add time. Searching in lower-bound order lets the script stop once every remaining schedule must cost more than the best feasible one. The optimum applies to this candidate family. Held-out requests play no part in the choice.

## Router, simulator, and billing

| Chip | Prefill tokens/s | Decode tokens/s | Dollars/hour | Startup |
| --- | ---: | ---: | ---: | ---: |
| Nvidia | 6000 | 1000 | 3 | 120 s |
| Trainium | 9000 | 400 | 2 | 240 s |

Workers process one request at a time in arrival order. The router estimates each candidate worker's next available time from readiness, predicted durations of pending jobs, elapsed service, and observed completion events. It assigns the request to the worker with the earliest predicted finish using known input length and the training estimate of output length. Only after assignment does the simulator compute actual service time from both realized lengths. An overdue job contributes zero estimated remaining service until its completion is observed, which can make queue estimates optimistic.

Each operating window starts with a fresh prewarmed base fleet. Billing starts at launch, including prewarming. Additional peak workers launch at the slot boundary and can take work only after startup. Retiring workers drain assigned requests and incur charges until departure. The script bills continuously at the stated hourly rate.

## Interpreting and adapting the example

Two synthetic held-out windows establish a reproducible comparison under these assumptions. Real batch scheduling, memory limits, model compatibility, demand shifts, output streaming, and provider billing granularity can change the winning mix. End-to-end p95 can also hide short periods of poor service.

For a workload-specific comparison, replace make_day with timestamp-ordered traffic grouped into slots (seconds since slot start, input tokens, realized output tokens). Keep realized output on the simulator side of dispatch. Calibrate service and startup against measurements for the actual model and batching configuration, then repeat the chronological validation and held-out comparison.
