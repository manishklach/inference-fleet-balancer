# The minutes before a new worker is ready

On one simulated trace, the controller held its previous fleet because its requested target exceeded the available catalog. Spike p95 reached 15.671 seconds. Ordering every available instance at that boundary brought p95 down to 1.554 seconds for $7.45 more. On an independent cohort, the same fallback fired only once. It rescued that trace. Seven others still missed under either fallback.

That distinction matters for operating a fleet. An infeasible order calls for a decision about what to launch. A feasible order can still arrive too late. In the next replay, giving those seven traces instant startup brought all seven below the deadline. A validation-selected 17% reserve then passed 36 of 36 fresh traces at 2.06× output length with normal startup delays. [Fallback experiments](../../README.md#what-happens-when-the-catalog-runs-out)

## The price of an extra pass changes with the workload

We kept the larger reserve honest by replaying lighter traffic too. At 1.95× and 2.06× output length, both 17% and 30% passed all 48 fresh seeds at both durations. For 45-minute, 2.16× spikes, 30% bought four additional passing traces at about $143 per additional pass. At 2.30× the same comparison bought 21 passes at about $23 each. The denominator is the number of extra eight-hour traces meeting the deadline; it is different from the cost per request.

![Seed pass rates for 17% and 30% reserve across five output multipliers and two durations](../figures/reserve-sweep.png)

The 60-minute curve can look better than the 45-minute curve. The metric pools arrivals across the entire spike. Its last 15 minutes include traffic served after the controller had another opportunity to adapt. A duration comparison needs that context. [Cost and pass-rate intervals](../../README.md#when-does-30-reserve-earn-its-premium)

## What happened to the last eight misses?

At 2.50× for 45 minutes, moving from 30% to 35% reserve recovered 16 of 48 paired traces for $3.38 more per trace. Eight still missed. For each of those eight we went back to the event log and asked when the requests that missed had arrived. Every seed had its largest group of late arrivals in the first 15 minutes. Most late requests could have finished in two seconds if they had started service immediately.

We replayed those same arrivals and output lengths with the 35% controller and instantaneous worker startup. All eight passed. That diagnostic changes later routing and queue states as well: a worker that becomes ready early can prevent a queue from forming. To price a practical intervention we restored measured-in-simulator startup delays, tuned reserve on separate seeds and froze the winner before opening the fresh cohort. [Latest results and reproduction command](../../README.md#the-eight-misses-at-35-reserve)

The cheapest setting to pass all 24 validation seeds was 45% reserve. It went on to pass 48 of 48 fresh seeds, versus 37 for the 35% baseline. That cost an extra $6.88 per eight-hour trace (95% CI $6.19–$7.57). The pass-rate gain was 22.9 percentage points (95% CI +12.5 to +35.4).

The economic question depends on the frequency of severe spikes and the value of avoiding a missed deadline. These experiments give cost and pass rates conditional on a particular workload. Estimating how often that workload occurs is a separate measurement a deployment needs. [Complete research record](../../innovation-research-breakthroughs.md)
