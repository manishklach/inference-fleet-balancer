# How the fleet balancer works

The decision is how many Nvidia and Trainium workers to launch at each quarter-hour boundary. A schedule specifies counts. The router makes a separate decision for every arriving request about which worker should handle it.

## From traffic to a schedule

```mermaid
flowchart TD
    A["Days 1–7 · learn token rates and mean output length per slot"] --> B["Rank slots and generate base/peak schedules"]
    B --> C["Replay candidates on days 8–9"]
    V["Validation arrivals and realized lengths"] --> C
    C --> D["Keep the cheapest base/peak schedule with p95 ≤ 2 s"]
    D --> E["Try one-slot changes on the full validation trace"]
    E --> F{"Cheaper feasible change?"}
    F -->|Yes| G["Apply the best change"]
    G --> E
    F -->|No| H["Freeze the schedule"]
    H --> I["Score days 10–11 once"]
    T["Held-out arrivals and realized lengths"] --> I
```

Run this process with Nvidia alone and again with both chip types available. Scoring the base/peak and refined schedules in both searches gives four comparisons. All four see the same requests, so you can vary schedule flexibility while holding chip availability constant, or vice versa.

## Follow one request

Suppose a request arrives with 900 input tokens. For illustration, assume the training estimate for its slot is 120 output tokens. Using the example's throughput assumptions, the router predicts 900/6000 + 120/1000 = **270 ms** of service on Nvidia and 900/9000 + 120/400 = **400 ms** on Trainium. If Nvidia has 200 ms of predicted work ahead and Trainium is ready and idle, Trainium has the earlier predicted finish (400 ms versus 470 ms).

Once assigned, the simulator uses the realized output length. If that request actually generates 300 tokens, service on Trainium takes 850 ms. The router observes the completion when simulated time reaches it. Until then, an unexpectedly long request can cause the router to underestimate waiting time for subsequent arrivals.

## Read the selected schedule

| Minutes | Target Nvidia | Target Trainium | What happens at the boundary |
| --- | ---: | ---: | --- |
| 0–15 | 1 | 0 | The first Nvidia is prewarmed and billed from minute −2. |
| 15–30 | 2 | 0 | The second Nvidia launches at minute 15 and becomes ready at 17. |
| 30–75 | 2 | 1 | Trainium launches at minute 30 and becomes ready at 34. |
| 75–120 | 2 | 0 | Trainium stops taking new assignments and drains queued work. |

The target counts change immediately. Ready capacity can lag during startup, and the bill can extend beyond a boundary during draining. Replaying an entire window preserves the queue across all eight slots.

## Advantages and disadvantages

| Design choice | Advantage | Disadvantage |
| --- | --- | --- |
| Two chip types | The extra peak worker costs less on this trace, saving $1.50 across the two held-out windows versus equally flexible Nvidia-only. | The simulated Trainium takes twice as long to start and decodes more slowly. Longer outputs or short spikes can erase the savings. |
| Quarter-hour scheduling | Delaying the second Nvidia saves $1.70 across the two windows compared with the base/peak mixed fleet. | Its held-out p95 rises from 1.064 s to 1.540 s. A frozen time-of-day schedule cannot respond to an unexpected spike between boundaries. |
| Request-level replay | Startup, queued work and realized output lengths all affect the measured deadline. | One-at-a-time service omits continuous batching, memory pressure and interactions among concurrent sequences. |
| Greedy schedule search | Each accepted move reduces the validation bill while keeping pooled p95 within target. | A beneficial change spanning multiple slots can be unreachable if the first move alone costs more or breaches the target. |
| Pooled end-to-end p95 | All four policies compete against the same user-visible deadline. | Busy intervals carry more weight. A quiet slot can have poor latency while the pooled p95 still passes. |

## Using a real trace

1. Preserve chronological arrival times, input and realized output lengths, model identity, and request class. Fit forecasts using only the training period. Keep realized output hidden from routing until completion.
2. Measure throughput, time to readiness, and service-time variation for each model and chip under its actual serving configuration. Replace the constant rates and continuous hourly billing with those measurements and the relevant billing terms.
3. Choose the service target before validation. If streaming matters, measure time to first token and inter-token delay alongside end-to-end latency. Inspect each slot and request class as well as the pooled percentile.
4. Freeze the chosen schedules and evaluate later windows covering ordinary traffic and bursts. Report cost with deadline misses and variation across windows. The two synthetic test windows in this example do not establish production savings.

[Return to the README](../README.md)
