# Inference Fleet Load Balancer

Choose accelerator counts for each 15-minute slot and measure them against a 2-second end-to-end p95 target. The configurable catalog supports Nvidia, AWS Trainium, AMD, Google TPU, Positron, and additional named ASIC profiles. The original Nvidia/Trainium experiments remain reproducible. The balancer uses historical request replay to price and validate schedules before applying them to held-out traffic.

[Research retrospective](innovation-research-breakthroughs.md) · [From token forecasts to fleet decisions](docs/blog/from-tokens-to-fleets.md) · [The minutes before a worker is ready](docs/blog/the-startup-window.md) · [Deployment guide](docs/how-to.md)

## How a fleet decision reaches a request

```mermaid
flowchart LR
    T["Recent arrivals, completions, queue depth and uncached tokens"] --> F["Forecast next slot"]
    F --> A["Price feasible worker counts using latency vs load and reserve"]
    A --> W["Launch, warm up or retire workers"]
    W --> R["Route by estimated finish time and local prefix cache"]
    R --> T
```

Every 15 minutes the planner chooses counts. Between boundaries, the router chooses a worker for each request. The following graph shows the share of 48 fresh seeds meeting the deadline on paired replays. The curves use illustrative hardware profiles and prices. [Bills, intervals and trace-level outcomes](#when-does-30-reserve-earn-its-premium)

![17% and 30% reserves both pass under lighter load; their pass rates diverge as responses lengthen](docs/figures/reserve-sweep.png)

## What should the fleet run during a multi-turn spike?

On simulated 45-minute output spikes, **cache-aware forecasting and routing at 15% headroom bought the cheaper fleet on all 36 held-out traces**. Both controllers got the same validation traces, six margin choices (0%, 1%, 5%, 10%, 15%, 20%), five-accelerator catalog, and cache-aware router.

| Policy | Selected margin | Validation passes | Fresh seeds meeting 2s spike p95 (95% CI) | Mean bill per trace |
| --- | ---: | ---: | ---: | ---: |
| Cache-aware routing | 10% | 6/12 | 21/36 · 58.3% (42.2–72.9%) | $143.12 |
| Cache-aware routing and forecasting | 15% | 12/12 | 27/36 · 75.0% (58.9–86.2%) | $130.06 |

The combined policy saved **$13.06 per trace** (95% CI $12.53–$13.63), about 9.1%. Ten seeds crossed the latency target in its favor and four crossed in the other direction. The paired gain was **16.7 percentage points** (95% CI −2.8 to +36.1). The cost advantage was consistent. The sample leaves uncertainty about the pass-rate advantage, and nine traces still missed the deadline.

Run `python compare_cache_policies.py` to reproduce the table and inspect each seed's bill, spike p95 and fallback count. Training uses seven synthetic multi-turn windows. Validation (seeds 601–612) excludes margins with infeasible targets, maximizes deadline passes, then breaks ties by mean bill. Both settings freeze before test seeds 801–836. Each seed replays four two-hour windows with a 2.06× output-length spike at different start times. The deadline applies to the pooled p95 of spike arrivals. The bill covers all eight simulated hours. Pass-rate intervals use Wilson. Paired differences use 10,000 whole-seed bootstrap draws.

### What happens when the catalog runs out?

Seed 824 exposed the cost of holding the old fleet when the requested capacity exceeded the catalog. Holding it for one boundary produced a **15.671s spike p95** and a $125.29 bill. Requesting all available instances at that boundary brought p95 down to **1.554s** for $132.75. The fallback still pays for startup and retries ordinary allocation at the next boundary. This is a diagnostic replay on the seed that motivated the change.

With the policy frozen at 15%, a separate test on seeds 901–936 triggered the fallback once. On seed 917 it cut spike p95 from 2.698s to 1.636s for an extra $6.14. The other 35 traces were identical. Overall, holding passed 28/36 (77.8%, Wilson 95% CI 61.9–88.3%); requesting the catalog maximum passed 29/36 (80.6%, 65.0–90.2%). Mean bills were $130.18 and $130.35. That is one recovered trace, an average premium of $0.17 (paired 95% CI $0.00–$0.51), and seven misses with either fallback. One fresh activation gives limited evidence about behavior under sustained shortages.

Run `python compare_cache_policies.py --fallback` for the independent fallback comparison. Both experiments run locally with the Python standard library. The [per-seed replay results](docs/cache-policy-results.txt) include the outliers and fallback counts.

### Why seven traces missed with either fallback

All seven misses occurred on seeds where the allocator found a feasible target at every boundary. The two fallbacks therefore made identical decisions. Spike p95 ranged from 2.003s to 2.840s. In every missed trace, minutes 15–30 produced the most late requests.

| Spike phase | Requests exceeding 2s | Mean queue wait | Mean service time |
| --- | ---: | ---: | ---: |
| First 15 minutes | 8,787 / 181,085 | 0.253s | 0.531s |
| Minutes 15–30 | 20,484 / 190,356 | 1.041s | 0.429s |
| Minutes 30–45 | 1,166 / 176,148 | 0.060s | 0.422s |

In the middle phase, 19,656 of 20,484 late requests (96.0%) took at most two seconds in service and crossed the deadline in the queue. At a 15-minute boundary, the controller can request more workers in response to longer outputs, but those workers take 120–240 seconds to start. Replaying each failed seed with instantaneous startup and the same policy brought **all seven** below target (1.310–1.404s). Subsequent queues, routing and controller observations can change in this counterfactual. It isolates the effect of startup in the replay without assuming every late request waited for a boot.

**Fix tested:** buy slightly more capacity through the existing allocator. Every operational replay retains the normal boot delays, cache-aware router, forecast, 15-minute cadence and catalog-maximum fallback. On validation seeds 1001–1016, margins of 15%, 17%, 19%, 22% and 25% passed 14, 16, 16, 15 and 16 seeds respectively. Maximizing passes and then minimizing mean bill selected **17%** ($132.46 on validation). Fleet choices are discrete, so a larger margin need not improve every trace.

| Frozen policy on seeds 1101–1136 | Seeds meeting 2s spike p95 (Wilson 95% CI) | Mean full-trace bill (95% CI) |
| --- | ---: | ---: |
| Current 15% margin | 30/36 · 83.3% (68.1–92.1%) | $130.74 ($130.22–$131.29) |
| Selected 17% margin | 36/36 · 100% (90.4–100%) | $132.41 ($131.91–$132.95) |

The extra reserve recovered six passes and lost zero. The paired pass-rate gain was **16.7 percentage points** (95% CI +5.6 to +30.6) at an extra **$1.67 per eight-hour trace** (95% CI $1.38–$1.97), about 1.3%. Both policies invoked the fallback on the same four seeds. Each seed pools spike arrivals across four two-hour windows with a 45-minute, 2.06× output-length spike. Bills cover whole windows. Bill and paired-difference intervals use 10,000 whole-seed bootstrap draws. These results apply to this synthetic workload and catalog.

Run `python tune_spike_reserve.py` to reproduce the diagnosis, validation selection and fresh-seed comparison. [Per-seed results](docs/spike-reserve-results.txt)

### Where does 17% headroom start missing?

The two frozen policies ran on the same 48 fresh seeds (1201–1248) at each spike strength and duration. Each trace covers four two-hour operating windows with spike starts staggered across minutes 15, 30, 45 and 60. The multiplier applies to output tokens on turns arriving inside the spike; those outputs also become part of the prefix for later turns. Both controllers keep the same cache-aware forecast and router, 15-minute cadence, worker startup delays, accelerator catalog and catalog-maximum fallback.

| Minutes | Output multiplier | 15% passes · rate [95% CI] | 17% passes · rate [95% CI] | 15% mean bill $ [95% CI] | 17% mean bill $ [95% CI] | Extra $ for 17% [95% CI] |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 45 | 1.95× | 48/48 · 100.0% [92.6, 100.0] | 48/48 · 100.0% [92.6, 100.0] | 125.28 [124.85, 125.70] | 126.88 [126.45, 127.30] | 1.60 [1.24, 1.97] |
| 45 | 2.06× | 41/48 · 85.4% [72.8, 92.8] | 48/48 · 100.0% [92.6, 100.0] | 130.14 [129.61, 130.67] | 131.77 [131.30, 132.24] | 1.63 [1.35, 1.90] |
| 45 | 2.16× | 33/48 · 68.8% [54.7, 80.1] | 44/48 · 91.7% [80.4, 96.7] | 134.63 [133.75, 135.55] | 136.47 [135.58, 137.39] | 1.84 [1.51, 2.19] |
| 45 | 2.30× | 18/48 · 37.5% [25.2, 51.6] | 32/48 · 66.7% [52.5, 78.3] | 150.13 [149.30, 151.05] | 151.71 [150.85, 152.62] | 1.58 [1.34, 1.82] |
| 60 | 1.95× | 48/48 · 100.0% [92.6, 100.0] | 48/48 · 100.0% [92.6, 100.0] | 132.01 [131.60, 132.41] | 133.54 [133.12, 133.96] | 1.53 [1.16, 1.91] |
| 60 | 2.06× | 47/48 · 97.9% [89.1, 99.6] | 48/48 · 100.0% [92.6, 100.0] | 138.42 [137.89, 138.95] | 140.10 [139.57, 140.63] | 1.68 [1.41, 1.95] |
| 60 | 2.16× | 42/48 · 87.5% [75.3, 94.1] | 48/48 · 100.0% [92.6, 100.0] | 143.65 [142.82, 144.50] | 145.48 [144.66, 146.30] | 1.83 [1.47, 2.20] |
| 60 | 2.30× | 29/48 · 60.4% [46.3, 73.0] | 42/48 · 87.5% [75.3, 94.1] | 161.25 [160.16, 162.43] | 163.11 [161.95, 164.35] | 1.86 [1.58, 2.14] |

For 45-minute spikes the first tested strength with a miss was **2.16×** (4/48 misses). For 60-minute spikes the first tested strength with a miss was **2.30×** (6/48 misses).

A seed passes when the nearest-rank p95 of all requests arriving during its four spikes is at most two seconds. Bills include all eight simulated hours. A longer spike includes extra arrivals after the controller has had time to react, so its pooled p95 can fall even when its total bill rises. Treat the first observed miss as a point on this grid; finer strengths and unseen seeds can behave differently.

Intervals are pointwise across 48 seeds per cell. Pass rates use Wilson intervals. Mean bills and paired bill differences use 10,000 whole-seed bootstrap draws. The same seeds span the grid, so the 384 paired records represent 48 independent seeds. Run `python stress_reserve.py --report-only` for the table statistics, paired pass-rate differences and recovered/lost counts, or `python stress_reserve.py` to regenerate the traces. [Per-seed bills and spike p95](docs/reserve-stress.csv)

### Why 17% missed during 45-minute, 2.30× spikes

Replaying the 16 failed seeds reproduced every archived p95 exactly (2.024–3.075s). Each seed requested the entire catalog at four or five boundaries across its four operating windows. A full-catalog request still leaves arriving work exposed while instances start. Of 75,190 late spike requests, 94.3% arrived in the first 30 minutes and 86.5% took at most two seconds in service. Queueing pushed those requests past the deadline.

| Spike arrival phase | Late / arrivals across the 16 misses | Mean wait | Mean service |
| --- | ---: | ---: | ---: |
| First 15 minutes | 41,020 / 415,420 | 0.483s | 0.561s |
| Minutes 15–30 | 29,913 / 433,481 | 0.568s | 0.464s |
| Minutes 30–45 | 4,257 / 404,738 | 0.072s | 0.457s |

With instant startup, the same 17% policy recovered **15 of the 16** seeds. This counterfactual includes the downstream effects of earlier readiness on routing, queues and later decisions. Seed 1228 improved from 3.075s to 2.247s and still missed. Even with instant startup, 3,914 of its 4,510 late arrivals came in the first 15 minutes, before the controller could act on observations from the spike. That distinguishes the delay in detecting a new load regime from the time needed to boot capacity.

**Validation selected 30% reserve.** On independent seeds 1301–1316, margins of 17%, 20%, 23%, 26% and 30% passed 10, 13, 13, 15 and 16 seeds respectively. The rule maximized passes and broke ties by lowest mean full-trace bill. Only 30% passed all 16 ($163.14 mean bill). This is a fixed reserve throughout the trace, with no advance signal of spike timing. The forecast, cache-aware router, 15-minute cadence, normal startup delays and catalog-maximum fallback remain part of both policies.

| Frozen policy on fresh seeds 1401–1448 | Seeds meeting 2s spike p95 (Wilson 95% CI) | Mean eight-hour bill (95% CI) |
| --- | ---: | ---: |
| Current 17% reserve | 30/48 · 62.5% (48.4–74.8%) | $151.65 ($150.80–$152.53) |
| Selected 30% reserve | 48/48 · 100% (92.6–100%) | $161.31 ($160.34–$162.31) |

On these simulated 2.30× spikes the extra reserve recovered 18 passes and lost zero, a **37.5 percentage-point gain** (95% CI +25.0 to +52.1). The premium averaged **$9.66 per eight-hour trace** (95% CI $9.10–$10.19), or 6.4%. Each seed scores p95 over the pooled spike arrivals in four two-hour windows. The bill includes all four complete windows. Bill intervals and paired differences use 10,000 whole-seed bootstrap draws. The comparison prices the additional headroom for this stress case; performance at lighter loads requires its own comparison.

Run `python tune_spike_reserve.py --strong` to reproduce the diagnosis, validation and frozen comparison. [Per-seed diagnosis and held-out bills and p95](docs/strong-reserve-results.txt)

### When does 30% reserve earn its premium?

At 1.95× and 2.06× output length, 17% passed every trace at both durations. The first observed benefit from 30% came at **2.16× for 45 minutes** (four extra passes) and **2.30× for 60 minutes** (seven extra passes). The economics shifted sharply at 45 minutes: the premium per extra pass fell from $143.03 at 2.16× to $22.91 at 2.30×. At 2.50× the higher reserve bought the most additional passes, but still missed 23/48 shorter spikes and 10/48 longer spikes.

Both reserves were frozen before replaying fresh seeds 1501–1548. Each cell uses the same 48 seeds and pairs the two policies on identical multi-turn requests. The forecaster, router, five-accelerator catalog, fallback, 15-minute cadence and startup times are shared. The multiplier scales output length on spike arrivals. A seed passes when its pooled spike-arrival p95 across four two-hour windows is at most two seconds. All costs cover the full eight hours of simulated capacity.

| Spike | 17% pass rate [95% CI] | 30% pass rate [95% CI] | Paired gain, pp [95% CI] | Recovered / lost | Mean bill $, 17% / 30% | Added $ per trace [95% CI] | $ per net extra pass |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 45 min, 1.95× | 100.0% [92.6%, 100.0%] | 100.0% [92.6%, 100.0%] | 0.0 (all pairs tied) | 0 / 0 | $127.01 / $137.01 | +10.00 [+9.56, +10.43] | — |
| 45 min, 2.06× | 100.0% [92.6%, 100.0%] | 100.0% [92.6%, 100.0%] | 0.0 (all pairs tied) | 0 / 0 | $131.85 / $143.89 | +12.04 [+11.51, +12.56] | — |
| 45 min, 2.16× | 91.7% [80.4%, 96.7%] | 100.0% [92.6%, 100.0%] | +8.3 [+2.1, +16.7] | 4 / 0 | $137.55 / $149.47 | +11.92 [+11.35, +12.50] | 143.03 |
| 45 min, 2.30× | 54.2% [40.3%, 67.4%] | 97.9% [89.1%, 99.6%] | +43.8 [+29.2, +58.3] | 21 / 0 | $152.21 / $162.24 | +10.02 [+9.49, +10.57] | 22.91 |
| 45 min, 2.50× | 2.1% [0.4%, 10.9%] | 52.1% [38.3%, 65.5%] | +50.0 [+35.4, +64.6] | 24 / 0 | $167.05 / $176.35 | +9.31 [+8.59, +10.05] | 18.62 |
| 60 min, 1.95× | 100.0% [92.6%, 100.0%] | 100.0% [92.6%, 100.0%] | 0.0 (all pairs tied) | 0 / 0 | $133.68 / $144.28 | +10.59 [+10.12, +11.06] | — |
| 60 min, 2.06× | 100.0% [92.6%, 100.0%] | 100.0% [92.6%, 100.0%] | 0.0 (all pairs tied) | 0 / 0 | $140.34 / $153.10 | +12.76 [+12.24, +13.29] | — |
| 60 min, 2.16× | 100.0% [92.6%, 100.0%] | 100.0% [92.6%, 100.0%] | 0.0 (all pairs tied) | 0 / 0 | $146.37 / $159.28 | +12.91 [+12.34, +13.48] | — |
| 60 min, 2.30× | 85.4% [72.8%, 92.8%] | 100.0% [92.6%, 100.0%] | +14.6 [+6.2, +25.0] | 7 / 0 | $163.18 / $175.14 | +11.97 [+11.46, +12.48] | 82.06 |
| 60 min, 2.50× | 6.2% [2.1%, 16.8%] | 79.2% [65.7%, 88.3%] | +72.9 [+60.4, +85.4] | 35 / 0 | $183.20 / $194.98 | +11.78 [+10.92, +12.67] | 16.16 |

The last column divides total extra spend across the cohort by the net number of additional passing traces. It estimates the break-even value of turning one eight-hour trace into a pass at this workload and catalog price. A dash means the cohort gained no passes. A pass-rate increase can justify the premium when avoiding a missed trace is worth more than that amount.

Pass proportions use Wilson 95% intervals. Gains and cost differences use 10,000 paired whole-seed bootstrap draws. Intervals are pointwise for each scenario, and an all-tied sample gives no bootstrap variation in its observed gain. The 480 pairs reuse 48 independent seeds across the grid. The 60-minute window includes another 15 minutes of spike arrivals after the controller can react, which can change the pooled p95.

Recompute all intervals, including the individual bill intervals, with `python stress_reserve.py --strong --report-only`. Run `python stress_reserve.py --strong` to regenerate the replay. [Per-seed bills and spike p95](docs/strong-reserve-stress.csv)

### Why 30% reserve missed at 2.50× for 45 minutes

All 23 failed seeds reproduced their archived spike p95 exactly. In 22 of them, the first 15 minutes contributed the most late requests. The table pools requests across the failed seeds only.

| Time since spike began | Requests over 2s / arrivals | Mean queue wait | Mean service time |
| --- | ---: | ---: | ---: |
| First 15 minutes | 70,014 / 593,194 | 0.527s | 0.582s |
| Minutes 15–30 | 29,424 / 621,300 | 0.237s | 0.494s |
| Minutes 30–45 | 9,735 / 582,234 | 0.084s | 0.487s |

The first interval accounted for **64.1% of late arrivals**. Across all three intervals, 83.3% of late requests took at most two seconds in service and crossed the deadline in the queue. Each failed seed invoked the catalog-maximum fallback at 7–10 boundaries across its four operating windows. Requested capacity takes 120–240 seconds to become ready.

Replaying the 30% policy with instantaneous startup brought **22 of 23 seeds** under two seconds. This includes changes in later queues, assignments and scaling decisions as workers become ready sooner. Seed 1526 improved from 3.625s to 3.014s. Even with instant startup, 6,089 of its 6,877 late arrivals came in the first interval, before a scaling decision could use observations from the spike. A larger fixed reserve can supply capacity during that interval without foreknowledge of spike timing.

**Validation selected 35%.** Seeds 1601–1616 tested fixed reserves of 30%, 35%, 40%, 45%, 50% and 60%. The rule maximized deadline passes, then minimized mean full-trace bill. The baseline passed 9/16. All five larger reserves passed 16/16; 35% was cheapest at $180.19. Both policies then ran with normal startup delays, the same forecast, cache-aware router, scaling cadence and catalog fallback on fresh seeds 1701–1748.

| Fixed reserve | Fresh seeds meeting 2s spike p95 (95% CI) | Mean eight-hour bill (95% CI) |
| --- | ---: | ---: |
| Current 30% | 24/48 · 50.0% (36.4–63.6%) | $176.12 ($175.16–$177.12) |
| Selected 35% | 40/48 · 83.3% (70.4–91.3%) | $179.49 ($178.50–$180.48) |

The 35% reserve recovered 16 passes, lost zero and still missed eight seeds. The paired gain was **33.3 percentage points** (95% CI +20.8 to +47.9) at **$3.38 extra per trace** (95% CI $2.96–$3.78), about 1.9%. Each seed pools spike arrivals across four two-hour windows with staggered spike starts. The bill covers all eight hours. Pass-rate intervals use Wilson; bill means and paired differences use 10,000 whole-seed bootstrap draws from unrounded measurements. This comparison covers the 45-minute, 2.50× scenario.

Reproduce with `python tune_spike_reserve.py --extreme`. [Per-seed diagnosis, validation and held-out results](docs/extreme-reserve-results.txt)

### The eight misses at 35% reserve

All eight archived failures reproduced to the published millisecond. Every failed seed had its largest number of late arrivals in the first 15 minutes. Of 35,064 late arrivals across the eight seeds, 22,557 arrived in that first interval and 28,894 had service times at or below two seconds. The figure uses all arrivals in each phase as its denominator.

![Late arrivals were most frequent early in the spike, and queue time pushed most of them over two seconds](docs/figures/missed-phases.png)

Each trace requested the catalog maximum at 8–12 boundaries across its four windows. With the same 35% policy and instant startup, all eight passed (spike p95 1.637–1.800s, originally 2.009–2.424s). The counterfactual includes subsequent changes to dispatch, queues and fleet decisions. It shows the effect of readiness in the replay; it does not assign a boot delay to each late request.

```mermaid
flowchart LR
    D["Diagnose 8 archived misses"] --> V["24 separate validation seeds: 1801–1824"]
    V --> S["Freeze lowest-cost margin among highest pass counts"]
    S --> H["48 fresh paired seeds: 1901–1948"]
    H --> B["Score spike arrivals; bill full eight hours"]
```

The grid tested 35%, 38%, 40%, 45%, 50% and 60% fixed reserve. Validation passes were 17, 23, 23, 24, 24 and 24 out of 24 respectively. **45%** was the cheapest setting that passed all 24 ($187.31 per trace). Operational comparisons retain normal startup, the cache-aware forecast and router, the same catalog fallback and 15-minute decisions.

| Frozen reserve | Fresh traces meeting 2s spike p95 (Wilson 95% CI) | Mean eight-hour bill (95% CI) |
| --- | ---: | ---: |
| Current 35% | 37/48 · 77.1% (63.5–86.7%) | $179.98 ($178.97–$180.94) |
| Selected 45% | 48/48 · 100% (92.6–100%) | $186.86 ($186.05–$187.63) |

The selected policy recovered 11 passes and lost zero. The paired gain was **22.9 percentage points** (95% CI +12.5 to +35.4) at **$6.88 extra per trace** (95% CI $6.19–$7.57), about 3.8%. Each seed pools spike-arrival p95 across four two-hour windows. Mean bill intervals and paired differences use 10,000 whole-seed bootstrap draws. The 48/48 result applies to this synthetic scenario, with a lower confidence bound of 92.6%.

Reproduce with `python tune_spike_reserve.py --reserve35`. Regenerate the README plots with `python docs/figures/plot_results.py` (Matplotlib). [Per-seed diagnosis, validation and fresh results](docs/reserve35-results.txt)

### Explore the project

[Read the illustrated guide](docs/balancer-guide.md) for the selection diagram, a worked routing example, a startup timeline, and a breakdown of the advantages and disadvantages.

[Multi-turn cache experiment](#multi-turn-prefix-caching-forecast-and-routing-ablation): compare baseline, cache-aware forecasting, cache-aware routing, and both on the same conversation traces.

## Run the example

For the traffic-responsive controller, see [how to run and deploy it](docs/how-to.md) and the [spike backtest](#reacting-to-unexpected-traffic).

With Python 3.11, run `python queue_replay_example.py`. No accounts, hardware, packages, or input files are required. The script prints instance counts for each slot as (Nvidia, Trainium), then the validation and held-out metrics. All dollar amounts and hardware rates are illustrative.

## Multi-accelerator fleet

The [example catalog](example_accelerators.json) includes five simulated accelerator profiles. Add another ASIC by adding a named JSON entry. Each profile defines prefill and decode tokens/s, price per instance-hour, startup seconds and a maximum instance count. Use only pools that can serve your model. The example parameters are synthetic and make no claim about vendor performance, availability or price.

The default catalog allocator measures p95 latency versus offered load for each simulated accelerator and token mix. It uses the resulting request/s capacities to choose the least expensive feasible hourly mix, subject to replica limits and retaining warm capacity. The original throughput-only allocator remains available with `--allocator throughput`. Replay measures end-to-end latency with the same per-request router, startup delays and billing. See the [paired allocator backtest](#latency-versus-load-for-five-accelerator-allocation).

Run `python accelerator_pool.py --thresholds 1.5 1.9 4` for one window, or follow the [catalog recommendation example](docs/how-to.md#configure-accelerator-pools). The [validation and 36-seed results](#validation-tuned-forecast-controller) compare the policies on both hardware configurations.

## Reproduced results

Each split covers two synthetic two-hour operating windows. Each row reports the total bill for that split and the nearest-rank p95 across its pooled requests. On time means completion within 2 seconds of arrival, including queueing.

| Schedule | Validation cost / p95 | Held-out cost / p95 | Held-out on time |
| --- | --- | --- | --- |
| Base/peak Nvidia only | $28.90 / 0.849 s | $28.90 / 0.884 s | 99.79% |
| Base/peak mixed | $27.40 / 1.028 s | $27.40 / 1.064 s | 99.62% |
| 15-minute Nvidia only | $27.20 / 1.560 s | $27.20 / 1.400 s | 96.97% |
| 15-minute mixed | $25.70 / 1.665 s | $25.70 / 1.540 s | 96.80% |

The 15-minute mixed fleet starts with one Nvidia, adds a second at minute 15, adds one Trainium at minute 30, and retires Trainium at minute 75. The 15-minute Nvidia-only fleet follows the same schedule with an Nvidia as the third worker. Both base/peak baselines start with two Nvidia. Delaying the second Nvidia saves $1.70 across the two windows, including avoided prewarming. Mixing chips saves another $1.50 versus the equally flexible Nvidia-only fleet. Compared with the previous mixed schedule, held-out p95 increases by 476 ms.

### Held-out latency against the deadline

Each block represents roughly 0.1 seconds. The right edge marks the 2-second target. The table above gives exact costs and percentiles.

```text
                         0 s                 2 s
Base/peak Nvidia only    |#########           | 0.884 s
Base/peak mixed          |###########         | 1.064 s
15-minute Nvidia only    |##############      | 1.400 s
15-minute mixed          |###############     | 1.540 s
```

**Advantage.** Flexible counts and chip selection deliver the lowest measured bill, $25.70. **Tradeoff.** The fraction of requests meeting the deadline falls to 96.80%, compared with 99.62% for the base/peak mixed schedule. The [design tradeoffs](docs/balancer-guide.md#advantages-and-disadvantages) explain where startup delays, batching, and pooled latency metrics can change this decision.

## Traffic and chronological split

The generator uses seed 7 and eight 15-minute slots per day. Poisson arrivals vary by slot. Input and output lengths are lognormal, with output lengths increasing later in the window. Days 1–7 fit separate time-of-day means for input and output tokens per second and mean output length per request. Days 8–9 select a schedule. Days 10–11 score the frozen choice. Both policies see identical arrivals and token lengths.

## Search and selection

Rank slots by forecast input rate divided by Nvidia prefill throughput plus forecast output rate divided by Nvidia decode throughput. The three highest-ranked slots form the peak (slots 3–5, counting from 1). Search zero through six base instances of each permitted type, with at least one base worker, and zero through two additional peak workers in every permitted combination. A fleet that permits both chips may choose all Nvidia or all Trainium.

Replay each candidate on validation, discarding candidates above the p95 target. Minimize actual billed cost, breaking cost ties by lower validation p95. Scheduled instance-hours provide a lower bound on the bill because prewarming and draining can add time. Searching in lower-bound order lets the script stop once every remaining schedule must cost more than the best feasible one. The optimum applies to this candidate family. Held-out requests play no part in the choice.

### Fifteen-minute rebalancing

Starting from each validation-selected baseline, change one of the eight slots at a time. Try removing one worker of either type, swapping one Nvidia for one Trainium, or swapping two Trainium for one Nvidia. Keep at least one worker per slot. Score the full two-day validation trace for each trial so queue carryover, startup, and draining affect its score. Apply the feasible change with the largest bill reduction and repeat until none improves cost. Nvidia-only uses the same procedure restricted to Nvidia workers.

This greedy search finds a local solution among these moves. The resulting counts can rise or fall at each boundary. The schedule is learned offline and frozen before testing. A pooled p95 target allows some individual slots to exceed 2 seconds.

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

## Reacting to unexpected traffic

Run `python reactive_balancer.py`. At each 15-minute boundary the controller compares the last five minutes of arriving input tokens per second with the preceding slot's training average. Validation selected a 1.5× trigger and one warm Nvidia reserve. When triggered, it adds one to three temporary Nvidia workers to the upcoming mixed schedule plus reserve. It recomputes the total from scratch at the next boundary. The first slot starts with base plus reserve.

| Trace and policy | Cost across two windows | Pooled p95 | Within 2 s |
| --- | ---: | ---: | ---: |
| Validation spikes · current schedule | $26.07 | 488.019 s | 29.46% |
| Validation spikes · reserve only | $37.90 | 1.044 s | 99.55% |
| Validation spikes · reactive | $40.15 | 0.962 s | 99.62% |
| Held-out spikes · current schedule | $26.17 | 471.320 s | 23.13% |
| Held-out spikes · reserve only | $37.90 | 1.310 s | 98.69% |
| Held-out spikes · reactive | $40.90 | 0.911 s | 99.81% |
| Held-out ordinary · current schedule | $25.70 | 1.540 s | 96.80% |
| Held-out ordinary · reserve only / reactive | $37.90 | 0.609 s | 99.95% |

The experiment retains the seed-7 traces, training forecast, published mixed baseline, and startup and billing rules. For each stress window, three consecutive slots receive additional arrivals sampled from their own request-size distribution. The two validation windows receive 45% and 55% extra arrivals, and the two held-out windows receive 50% and 60%. All policies see identical requests within a comparison. Validation compares six reactive settings (thresholds 1.15, 1.30 and 1.50 with zero or one reserve), selecting the cheapest that passes pooled p95 ≤ 2 seconds. None passed without a reserve. The reserve-only control disables the trigger.

On held-out spikes, reserve alone meets the deadline. Reacting spends another $3.00 and cuts p95 by 399 ms. On ordinary traffic the trigger stays idle, but the reserve costs $12.20 more than the frozen schedule. The frozen schedule's long spike latencies include the accumulated queue. This stress test covers sustained volume increases; output-only spikes may leave the input signal unchanged, and a sudden burst may wait almost 15 minutes plus startup time for additional capacity.

## Longer outputs and queue pressure

Run `python pressure_policy.py` to compare the published input-only controller with an extended controller. Both keep one warm Nvidia reserve, use the same mixed baseline, and make decisions every 15 minutes. Each runs its own queues against identical timestamped requests. Both use the same pooled end-to-end p95 target of 2 seconds.

| Trace | Input only: bill / p95 / within 2 s | Input + output + queue: bill / p95 / within 2 s |
| --- | --- | --- |
| Validation, longer outputs | $37.90 / 1.329 s / 98.57% | $46.15 / 1.048 s / 99.24% |
| Held-out, longer outputs | $37.90 / 1.668 s / 96.87% | $46.90 / 1.043 s / 99.42% |
| Held-out, higher arrival volume | $40.90 / 0.911 s / 99.81% | $41.65 / 0.855 s / 99.87% |
| Held-out, ordinary | $37.90 / 0.609 s / 99.95% | $37.90 / 0.609 s / 99.95% |

**Decision rule.** Each boundary compares input rate and completed-output rate over the preceding five minutes with the preceding slot's training means. Output tokens are credited when a response completes. Unfinished response lengths never enter that counter. A rate at least 1.5 times its reference requests one to three extra Nvidia workers using the existing proportional rule. The queue signal requests one extra per four waiting requests (capped at three), counting arrived requests still waiting to start at the boundary, including assignments on draining workers. The controller takes the largest of the three adjustments to avoid counting the same pressure twice. Queue depth can trigger while slow completions mask output demand. It is a point-in-time signal and can also trigger on a transient backlog.

**Paired experiment.** The longer-output scenario preserves every arrival time and input length. Only realized output lengths change, for three successive slots per day. Multipliers are 1.8 and 2.0 on validation days and 1.9 and 2.1 on held-out days. Reference rates come from the original seven training days. Both rules are fixed across validation and held-out scenarios; the queue trigger is an illustrative heuristic. Bills cover two synthetic two-hour windows per row, including startup and drain.

Both policies passed on the longer-output test. The extended policy spent $9.00 more and reduced p95 by 625 ms. It may be worth that premium when deadline misses are costly; the input-only policy already met this benchmark's stated target. Neither controller can react before the next boundary.

**Use it.** Add all three telemetry arguments to the existing recommendation command. Output rates are tokens per second and queue depth is a count of waiting requests. Omitting all three preserves input-only behavior.

```sh
python reactive_balancer.py recommend --slot 4 --recent-rate 5000 --reference-rate 5000 --threshold 1.5 --reserve 1 --output-rate 1600 --reference-output-rate 800 --queue-depth 8
```

## Validation-tuned output and queue triggers

Run `python pressure_policy.py` to reproduce the search and held-out comparison. The search keeps the published 1.5× input trigger, one warm Nvidia reserve, and 15-minute cadence. It tests all nine combinations of output-rate multiples (1.5, 2.0, 2.5) and waiting requests per extra worker (4, 8, 16). Each candidate must pass pooled p95 ≤ 2 seconds **separately** on ordinary, longer-output, and higher-volume validation traces. Each scenario reuses days 8–9 and the original stress transformations. Among passing candidates, selection minimizes the sum of the three scenario bills, then worst scenario p95, then the numerical thresholds. Test traces are evaluated after selection.

| Output trigger | Validation bill across scenarios | Worst validation p95 |
| --- | ---: | ---: |
| 1.5× | $124.95 | 1.048 s |
| 2.0× | $118.95 | 1.292 s |
| 2.5× | $115.95 | 1.329 s |

All three queue steps tied for each output trigger. The selected pair is **2.5× output and 4 waiting requests per extra worker**. The queue step is a tie-break choice; validation provides no measured advantage for 4 over 8 or 16. The tuned pair is the cheapest in the tested grid.

| Held-out scenario | Input only: bill / p95 | Published multi-signal: bill / p95 | Tuned multi-signal: bill / p95 |
| --- | ---: | ---: | ---: |
| Longer outputs | $37.90 / 1.668 s | $46.90 / 1.043 s | $39.40 / 1.644 s |
| Higher volume | $40.90 / 0.911 s | $41.65 / 0.855 s | $41.65 / 0.855 s |
| Ordinary | $37.90 / 0.609 s | $37.90 / 0.609 s | $37.90 / 0.609 s |
| Sum of scenario bills | $116.70 | $126.45 | $118.95 |

All nine held-out comparisons pass. On longer outputs the tuned policy saves $7.50 versus the published multi-signal policy, with p95 increasing by 601 ms. Input-only remains the least expensive tested baseline across these scenarios. These are alternative synthetic scenarios built from the same two held-out windows; the sum weights each scenario equally and is not a forecast of production spending.

To apply the selected pair, append `--output-trigger 2.5 --queue-step 4` to the multi-signal recommendation command above. Omitting these flags preserves the published behavior.

## When do the extra signals pay for themselves?

Run `python spike_sweep.py` for a paired sensitivity analysis. Each row holds arrivals, input lengths, and realized output lengths identical across the two policies. Only the output length changes across severity settings. Both policies use the published input trigger and reserve; the tuned policy also uses the frozen 2.5× output trigger and four waiting requests per extra worker. The target is pooled end-to-end p95 at most 2 seconds.

The experiment fits the same seven training days and evaluates four fresh two-hour windows (seed-7 days 12–15). Spikes begin at minutes 15, 30, 45, and 60 respectively. Each row reports the total simulated bill across those four windows and p95 across all their requests, including time outside the spike. A 1× row is an ordinary-traffic control. The sweep includes finer steps near 2× to resolve the transition between passing and missing the target. Rows reuse the same windows; they are alternative scenarios, not independent samples.

**Only the tuned policy passed at 2.05× for 60 minutes.** Its extra $6.75 (8.9%) moved p95 from 2.099 s to 1.811 s. At 2× for the same duration input-only still passed for less; at 2.1× both missed. For 15-minute spikes both passed through 2.25× and both missed from 2.5×. For 45-minute spikes both passed through 2.05× and both missed from 2.1×. These are tested points, not universal cutoffs. The controller can only change its target at the next quarter-hour, and new workers still need startup time. A faster response can reduce backlog without bringing pooled p95 under the deadline.

| Spike minutes | Output multiplier | Input only: bill / p95 (s) | Tuned: bill / p95 (s) |
| ---: | ---: | ---: | ---: |
| 15 | 1 | $75.80 / 0.620 | $77.30 / 0.615 |
| 15 | 1.5 | $75.80 / 0.699 | $77.30 / 0.695 |
| 15 | 2 | $75.80 / 0.964 | $78.80 / 0.959 |
| 15 | 2.05 | $75.80 / 1.032 | $79.55 / 1.024 |
| 15 | 2.1 | $75.80 / 1.139 | $78.80 / 1.134 |
| 15 | 2.15 | $75.80 / 1.260 | $80.30 / 1.257 |
| 15 | 2.2 | $75.80 / 1.453 | $79.55 / 1.448 |
| 15 | 2.25 | $75.80 / 1.802 | $79.55 / 1.800 |
| 15 | 2.5 | $75.81 / 14.743 | $81.06 / 13.835 |
| 15 | 2.75 | $75.84 / 44.296 | $84.84 / 39.980 |
| 15 | 3 | $75.89 / 86.686 | $84.89 / 78.424 |
| 15 | 4 | $76.09 / 286.448 | $85.05 / 189.388 |
| 45 | 1 | $75.80 / 0.620 | $77.30 / 0.615 |
| 45 | 1.5 | $75.80 / 0.849 | $77.30 / 0.834 |
| 45 | 2 | $75.80 / 1.717 | $81.05 / 1.614 |
| 45 | 2.05 | $75.80 / 1.936 | $81.80 / 1.658 |
| 45 | 2.1 | $75.80 / 2.280 | $81.05 / 2.134 |
| 45 | 2.15 | $75.80 / 2.661 | $83.30 / 2.268 |
| 45 | 2.2 | $75.80 / 3.366 | $82.55 / 2.849 |
| 45 | 2.25 | $75.80 / 4.394 | $83.30 / 4.227 |
| 45 | 2.5 | $75.84 / 48.875 | $88.56 / 27.934 |
| 45 | 2.75 | $76.04 / 153.420 | $102.84 / 45.077 |
| 45 | 3 | $76.28 / 278.635 | $102.89 / 84.791 |
| 45 | 4 | $78.06 / 836.569 | $103.11 / 229.121 |
| 60 | 1 | $75.80 / 0.620 | $77.30 / 0.615 |
| 60 | 1.5 | $75.80 / 0.907 | $77.30 / 0.892 |
| 60 | 2 | $75.80 / 1.859 | $82.55 / 1.725 |
| 60 | 2.05 | $75.80 / 2.099 | $82.55 / 1.811 |
| 60 | 2.1 | $75.80 / 2.465 | $82.55 / 2.277 |
| 60 | 2.15 | $75.80 / 2.902 | $83.30 / 2.432 |
| 60 | 2.2 | $75.81 / 3.702 | $84.05 / 3.244 |
| 60 | 2.25 | $75.81 / 5.004 | $84.05 / 4.683 |
| 60 | 2.5 | $75.87 / 51.206 | $93.06 / 28.959 |
| 60 | 2.75 | $76.15 / 157.518 | $109.59 / 45.077 |
| 60 | 3 | $76.49 / 311.768 | $109.64 / 84.791 |
| 60 | 4 | $82.01 / 1070.854 | $109.86 / 229.121 |

## Does the premium pay off for requests arriving during the spike?

Run `python spike_sweep.py --spike-only`. The same frozen policies serve the same 36 paired scenarios as above. Requests arriving at or after spike onset and strictly before its end enter the percentile, including those that finish after the spike. Each row pools those requests across the same four test windows and uses nearest-rank p95 from arrival through completion. The 1× control uses the same designated arrival slots. Billing still covers the entire replay, including startup and drain.

**The extra signals bought no additional passes on this grid.** Both policies met 2 seconds in the six 1× and 1.5× rows and missed at every tested multiplier from 2× to 4×. Input-only was cheaper throughout. The [fine-grid follow-up](#fine-grid-spike-arrival-results) tests the intervening range.

The clearest change from the full-window result is the 60-minute, 2.05× spike. Spending $6.75 extra lowered spike-arrival p95 from 2.766 s to 2.490 s. The earlier 1.811 s tuned result included requests outside the spike. For a severe 45-minute, 3× spike, the premium cut p95 from 310.479 s to 117.274 s, a substantial backlog reduction that still missed the deadline. For 15-minute spikes, p95 was identical for both policies throughout: the next scheduled decision comes at the end of the spike, and queued requests retain their original worker assignment.

| Spike minutes | Output multiplier | Input only: bill / spike-arrival p95 (s) | Tuned: bill / spike-arrival p95 (s) |
| ---: | ---: | ---: | ---: |
| 15 | 1 | $75.80 / 0.599 | $77.30 / 0.599 |
| 15 | 1.5 | $75.80 / 1.036 | $77.30 / 1.036 |
| 15 | 2 | $75.80 / 2.883 | $78.80 / 2.883 |
| 15 | 2.05 | $75.80 / 3.401 | $79.55 / 3.401 |
| 15 | 2.1 | $75.80 / 4.794 | $78.80 / 4.794 |
| 15 | 2.15 | $75.80 / 5.464 | $80.30 / 5.464 |
| 15 | 2.2 | $75.80 / 7.403 | $79.55 / 7.403 |
| 15 | 2.25 | $75.80 / 9.858 | $79.55 / 9.858 |
| 15 | 2.5 | $75.81 / 50.068 | $81.06 / 50.068 |
| 15 | 2.75 | $75.84 / 106.624 | $84.84 / 106.624 |
| 15 | 3 | $75.89 / 162.080 | $84.89 / 162.080 |
| 15 | 4 | $76.09 / 395.862 | $85.05 / 395.862 |
| 45 | 1 | $75.80 / 0.632 | $77.30 / 0.622 |
| 45 | 1.5 | $75.80 / 1.052 | $77.30 / 1.029 |
| 45 | 2 | $75.80 / 2.549 | $81.05 / 2.476 |
| 45 | 2.05 | $75.80 / 2.976 | $81.80 / 2.735 |
| 45 | 2.1 | $75.80 / 3.788 | $81.05 / 3.744 |
| 45 | 2.15 | $75.80 / 4.426 | $83.30 / 4.296 |
| 45 | 2.2 | $75.80 / 6.085 | $82.55 / 6.043 |
| 45 | 2.25 | $75.80 / 8.316 | $83.30 / 8.312 |
| 45 | 2.5 | $75.84 / 62.096 | $88.56 / 38.323 |
| 45 | 2.75 | $76.04 / 169.637 | $102.84 / 75.006 |
| 45 | 3 | $76.28 / 310.479 | $102.89 / 117.274 |
| 45 | 4 | $78.06 / 910.603 | $103.11 / 307.471 |
| 60 | 1 | $75.80 / 0.640 | $77.30 / 0.633 |
| 60 | 1.5 | $75.80 / 1.061 | $77.30 / 1.043 |
| 60 | 2 | $75.80 / 2.412 | $82.55 / 2.273 |
| 60 | 2.05 | $75.80 / 2.766 | $82.55 / 2.490 |
| 60 | 2.1 | $75.80 / 3.446 | $82.55 / 3.328 |
| 60 | 2.15 | $75.80 / 4.118 | $83.30 / 3.889 |
| 60 | 2.2 | $75.81 / 5.744 | $84.05 / 5.657 |
| 60 | 2.25 | $75.81 / 7.832 | $84.05 / 7.787 |
| 60 | 2.5 | $75.87 / 60.394 | $93.06 / 37.681 |
| 60 | 2.75 | $76.15 / 168.267 | $109.59 / 70.578 |
| 60 | 3 | $76.49 / 320.234 | $109.64 / 105.989 |
| 60 | 4 | $82.01 / 1107.749 | $109.86 / 281.027 |

## Fine-grid spike-arrival results

Run `python spike_sweep.py --spike-only --fine-grid` for 1.50× through 2.00× inclusive in 0.05× steps. The policies, four trace windows, start slots, arrival-based latency filter, and full-window billing match the spike-only sweep above. Pass/fail uses unrounded pooled p95 ≤ 2 seconds.

**Zero of 33 tested cases yielded a tuned-only pass.** Both passed 25 cases and both missed eight. At 15 minutes both passed through 1.80× and first missed at 1.85×. At 45 and 60 minutes both passed through 1.90× and first missed at 1.95×. The closest tuned-only opportunity was 60 minutes at 1.95×: $3.75 extra across four windows lowered p95 from 2.082 s to 2.020 s, still 20 ms over target. The premium ranged from $1.50 to $6.75. These outcomes apply to the sampled multipliers; a narrower crossover between points remains possible.

| Spike minutes | Output multiplier | Input only: bill / spike p95 (s) | Tuned: bill / spike p95 (s) | Extra cost | Policies passing |
| ---: | ---: | ---: | ---: | ---: | --- |
| 15 | 1.5 | $75.80 / 1.036 | $77.30 / 1.036 | $1.50 | both |
| 15 | 1.55 | $75.80 / 1.111 | $77.30 / 1.111 | $1.50 | both |
| 15 | 1.6 | $75.80 / 1.198 | $77.30 / 1.198 | $1.50 | both |
| 15 | 1.65 | $75.80 / 1.310 | $78.05 / 1.310 | $2.25 | both |
| 15 | 1.7 | $75.80 / 1.386 | $78.05 / 1.386 | $2.25 | both |
| 15 | 1.75 | $75.80 / 1.542 | $77.30 / 1.542 | $1.50 | both |
| 15 | 1.8 | $75.80 / 1.733 | $78.05 / 1.733 | $2.25 | both |
| 15 | 1.85 | $75.80 / 2.005 | $78.80 / 2.005 | $3.00 | neither |
| 15 | 1.9 | $75.80 / 2.346 | $78.05 / 2.346 | $2.25 | neither |
| 15 | 1.95 | $75.80 / 2.579 | $78.80 / 2.579 | $3.00 | neither |
| 15 | 2 | $75.80 / 2.883 | $78.80 / 2.883 | $3.00 | neither |
| 45 | 1.5 | $75.80 / 1.052 | $77.30 / 1.029 | $1.50 | both |
| 45 | 1.55 | $75.80 / 1.121 | $77.30 / 1.093 | $1.50 | both |
| 45 | 1.6 | $75.80 / 1.188 | $77.30 / 1.161 | $1.50 | both |
| 45 | 1.65 | $75.80 / 1.267 | $78.05 / 1.220 | $2.25 | both |
| 45 | 1.7 | $75.80 / 1.349 | $78.05 / 1.297 | $2.25 | both |
| 45 | 1.75 | $75.80 / 1.464 | $77.30 / 1.430 | $1.50 | both |
| 45 | 1.8 | $75.80 / 1.596 | $78.05 / 1.558 | $2.25 | both |
| 45 | 1.85 | $75.80 / 1.756 | $78.80 / 1.680 | $3.00 | both |
| 45 | 1.9 | $75.80 / 1.953 | $78.05 / 1.898 | $2.25 | both |
| 45 | 1.95 | $75.80 / 2.159 | $78.80 / 2.078 | $3.00 | neither |
| 45 | 2 | $75.80 / 2.549 | $81.05 / 2.476 | $5.25 | neither |
| 60 | 1.5 | $75.80 / 1.061 | $77.30 / 1.043 | $1.50 | both |
| 60 | 1.55 | $75.80 / 1.125 | $78.05 / 1.106 | $2.25 | both |
| 60 | 1.6 | $75.80 / 1.191 | $78.05 / 1.170 | $2.25 | both |
| 60 | 1.65 | $75.80 / 1.268 | $78.80 / 1.232 | $3.00 | both |
| 60 | 1.7 | $75.80 / 1.348 | $78.80 / 1.307 | $3.00 | both |
| 60 | 1.75 | $75.80 / 1.455 | $78.05 / 1.428 | $2.25 | both |
| 60 | 1.8 | $75.80 / 1.578 | $78.80 / 1.550 | $3.00 | both |
| 60 | 1.85 | $75.80 / 1.716 | $79.55 / 1.661 | $3.75 | both |
| 60 | 1.9 | $75.80 / 1.888 | $78.80 / 1.850 | $3.00 | both |
| 60 | 1.95 | $75.80 / 2.082 | $79.55 / 2.020 | $3.75 | neither |
| 60 | 2 | $75.80 / 2.412 | $82.55 / 2.273 | $6.75 | neither |

## Spike-only crossover at 0.01× resolution

Run `python spike_sweep.py --spike-only --crossover`. This follow-up uses the same frozen policies and four synthetic windows as the 0.05× grid above. Each row pools end-to-end latency for requests arriving during the spike, including those finishing later. Costs cover all four complete windows. A pass requires unrounded p95 at or below 2 seconds.

The tuned policy alone met the target in four of twelve cases. At 45 minutes, the $2.25 premium bought a pass at 1.91× and 1.92×. At 60 minutes, the $3.75 premium bought a pass at 1.93× and 1.94×. Both policies passed at lower sampled multipliers within each duration and both missed at higher ones. These transitions describe this trace and grid.

| Spike minutes | Output multiplier | Input only: bill / spike p95 (s) | Tuned: bill / spike p95 (s) | Extra cost | Policies passing |
| ---: | ---: | ---: | ---: | ---: | --- |
| 45 | 1.9 | $75.80 / 1.953 | $78.05 / 1.898 | $2.25 | both |
| 45 | 1.91 | $75.80 / 2.003 | $78.05 / 1.951 | $2.25 | tuned only |
| 45 | 1.92 | $75.80 / 2.032 | $78.05 / 1.956 | $2.25 | tuned only |
| 45 | 1.93 | $75.80 / 2.085 | $78.80 / 2.010 | $3.00 | neither |
| 45 | 1.94 | $75.80 / 2.115 | $78.80 / 2.033 | $3.00 | neither |
| 45 | 1.95 | $75.80 / 2.159 | $78.80 / 2.078 | $3.00 | neither |
| 60 | 1.9 | $75.80 / 1.888 | $78.80 / 1.850 | $3.00 | both |
| 60 | 1.91 | $75.80 / 1.938 | $78.80 / 1.896 | $3.00 | both |
| 60 | 1.92 | $75.80 / 1.971 | $78.80 / 1.906 | $3.00 | both |
| 60 | 1.93 | $75.80 / 2.017 | $79.55 / 1.953 | $3.75 | tuned only |
| 60 | 1.94 | $75.80 / 2.040 | $79.55 / 1.975 | $3.75 | tuned only |
| 60 | 1.95 | $75.80 / 2.082 | $79.55 / 2.020 | $3.75 | neither |

## Spike-only crossover across random test seeds

Run `python seed_sweep.py` for 12 fresh test seeds (101–112), six output multipliers from 1.90× through 1.95×, and both durations. Each seed generates four independent two-hour traffic windows. Within a seed all scenarios reuse those four windows, and both policies receive identical requests. The seed-7 training forecast, policy settings, reserve, and onset slots (minutes 15, 30, 45, and 60) are fixed. Only test traffic varies. The original seed-7 test results above are excluded.

Each seed gets its own nearest-rank p95 pooled over requests arriving during its four spikes, including requests finishing after the spike. A tuned-only pass requires input-only p95 > 2 s and tuned p95 ≤ 2 s on the same seed and scenario. The conditional rate divides tuned-only passes by input-only misses. Each premium is the tuned bill minus the input-only bill across all four full windows, including startup and drain. The last column averages this premium only on tuned-only passes. Subtotals weight each multiplier equally; the 144 seed/scenario pairs share 12 independent test seeds, so they should not be read as 144 independent trials.

| Spike | Seed/scenario pairs | Input-only misses | Tuned-only passes | Passes among misses | Mean premium, all pairs | Mean premium, tuned-only passes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 45 min, 1.90× | 12 | 0 | 0 | — | $1.94 | — |
| 45 min, 1.91× | 12 | 0 | 0 | — | $2.00 | — |
| 45 min, 1.92× | 12 | 0 | 0 | — | $2.00 | — |
| 45 min, 1.93× | 12 | 0 | 0 | — | $2.13 | — |
| 45 min, 1.94× | 12 | 0 | 0 | — | $2.06 | — |
| 45 min, 1.95× | 12 | 0 | 0 | — | $2.31 | — |
| 45 min subtotal | 72 | 0 | 0 | — | $2.07 | — |
| 60 min, 1.90× | 12 | 0 | 0 | — | $2.50 | — |
| 60 min, 1.91× | 12 | 0 | 0 | — | $2.62 | — |
| 60 min, 1.92× | 12 | 0 | 0 | — | $2.69 | — |
| 60 min, 1.93× | 12 | 0 | 0 | — | $2.81 | — |
| 60 min, 1.94× | 12 | 0 | 0 | — | $2.75 | — |
| 60 min, 1.95× | 12 | 0 | 0 | — | $3.00 | — |
| 60 min subtotal | 72 | 0 | 0 | — | $2.73 | — |
| All | 144 | 0 | 0 | — | $2.40 | — |

Input-only passed in every new seed/scenario pair. The incremental pass count was zero, and the conditional pass rate is undefined because there were no input-only misses. The extra signals cost $2.40 more per four-window comparison on average. The tuned-only passes seen in the original seed-7 experiment did not recur on these 12 seeds; this sample cannot estimate how often tuning helps given an actual input-only miss.

## Stronger output spikes across the same 12 seeds

Run `python seed_sweep.py --strong`. This extends the previous grid to 13 multipliers from 1.96× to 3.00×. Both policies, the training forecast, spike onsets, and the four test windows per seed are unchanged. Within each row the 12 paired comparisons use seeds 101–112. Only arrivals during the spike count toward each seed's two-second end-to-end p95 target. The bill covers all four complete windows, including startup and drain.

**Reading the table.** “Tuned passes” counts every seed where tuned meets the target. “Tuned-only” counts the subset where input-only misses on that same seed. The conditional percentage uses input-only misses as its denominator. Mean premiums are tuned bill minus input-only bill, first across all pairs and then just the tuned-only passes. A dash means the denominator is zero. Subtotals weight the tested multipliers equally; repeated scenarios on one seed share the same traffic.

| Spike | Pairs | Input-only misses | Tuned passes | Tuned-only | Tuned-only / misses | Mean premium | Mean premium on tuned-only passes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 45 min, 1.96× | 12 | 2 | 10 | 0 | 0% | $2.31 | — |
| 45 min, 1.98× | 12 | 4 | 10 | 2 | 50% | $2.31 | $1.50 |
| 45 min, 2.00× | 12 | 6 | 8 | 2 | 33% | $2.63 | $4.13 |
| 45 min, 2.02× | 12 | 11 | 5 | 4 | 36% | $2.69 | $3.00 |
| 45 min, 2.04× | 12 | 12 | 2 | 2 | 17% | $3.25 | $2.62 |
| 45 min, 2.06× | 12 | 12 | 2 | 2 | 17% | $3.19 | $3.37 |
| 45 min, 2.08× | 12 | 12 | 0 | 0 | 0% | $3.31 | — |
| 45 min, 2.10× | 12 | 12 | 0 | 0 | 0% | $3.44 | — |
| 45 min, 2.15× | 12 | 12 | 0 | 0 | 0% | $3.75 | — |
| 45 min, 2.20× | 12 | 12 | 0 | 0 | 0% | $4.94 | — |
| 45 min, 2.30× | 12 | 12 | 0 | 0 | 0% | $6.94 | — |
| 45 min, 2.50× | 12 | 12 | 0 | 0 | 0% | $16.28 | — |
| 45 min, 3.00× | 12 | 12 | 0 | 0 | 0% | $26.61 | — |
| 45 min subtotal | 156 | 131 | 37 | 12 | 9% | $6.28 | $2.94 |
| 60 min, 1.96× | 12 | 0 | 12 | 0 | — | $3.00 | — |
| 60 min, 1.98× | 12 | 2 | 10 | 0 | 0% | $3.00 | — |
| 60 min, 2.00× | 12 | 5 | 10 | 3 | 60% | $3.31 | $3.75 |
| 60 min, 2.02× | 12 | 10 | 6 | 4 | 40% | $3.37 | $4.31 |
| 60 min, 2.04× | 12 | 11 | 4 | 3 | 27% | $3.94 | $4.25 |
| 60 min, 2.06× | 12 | 12 | 2 | 2 | 17% | $3.81 | $4.50 |
| 60 min, 2.08× | 12 | 12 | 0 | 0 | 0% | $4.00 | — |
| 60 min, 2.10× | 12 | 12 | 0 | 0 | 0% | $4.19 | — |
| 60 min, 2.15× | 12 | 12 | 0 | 0 | 0% | $4.69 | — |
| 60 min, 2.20× | 12 | 12 | 0 | 0 | 0% | $6.00 | — |
| 60 min, 2.30× | 12 | 12 | 0 | 0 | 0% | $8.00 | — |
| 60 min, 2.50× | 12 | 12 | 0 | 0 | 0% | $20.19 | — |
| 60 min, 3.00× | 12 | 12 | 0 | 0 | 0% | $33.16 | — |
| 60 min subtotal | 156 | 124 | 44 | 12 | 10% | $7.74 | $4.19 |
| All | 312 | 255 | 81 | 24 | 9% | $7.01 | $3.56 |

**Where the target first breaks.** At 45 minutes, input-only first missed at 1.96× (2 of 12 seeds); tuned first bought extra passes at 1.98× (2 of 4 misses). At 60 minutes, input-only first missed at 1.98× (2 of 12); tuned first bought extra passes at 2.00× (3 of 5 misses). At 2.06× both durations saw input-only miss all 12 seeds and tuned pass two. Neither policy passed on any seed at the sampled strengths from 2.08× through 3.00×.

Across this grid tuned met the deadline on 24 of 255 input-only misses (9.4%). The average extra bill was $3.56 on those 24 comparisons and $7.01 across all 312 comparisons. Those averages depend on how often each severity appears; this grid deliberately includes severe overloads.

## Forecasting next-slot demand from recent traffic

Run `python demand_forecast.py` to estimate next-slot input and output tokens/s. The optional forecaster has three persistence weights: recent arrivals/s, mean input tokens per arrival, and mean output tokens per completed response. It measures each feature over the last five minutes and divides by the preceding slot's historical norm. Each ratio is shrunk toward one according to its weight. The upcoming slot's seasonal input rate is multiplied by the adjusted arrival and prompt-size ratios; its output rate uses the adjusted arrival and response-size ratios. Missing length samples use a neutral ratio. Output length becomes visible at simulated completion under the input-only serving policy.

The forecast uses seven training windows for seasonal norms, two validation windows to select the weights from 27 combinations of 0, 0.5 and 1, and two held-out windows for scoring. Each validation and held-out window is evaluated in ordinary, 2× response-length and 1.5× arrival-volume forms. Validation minimizes the sum of the two mean absolute errors normalized by training rates. Held-out errors in tokens/s across 42 next-slot predictions were:

| Forecast | Input MAE | Output MAE |
| --- | ---: | ---: |
| Time-slot means | 472.13 | 202.64 |
| Recent traffic with fitted weights | 357.77 | 134.51 |

Validation selected weights of **1 for arrival rate, 0 for mean prompt length and 1 for mean completed response length**. To try another persistence assumption, run `python demand_forecast.py --weights 0.5 0.5 1`. This forecast estimates offered demand. The [forecast-controller comparison](#forecast-controller-versus-current-tuned-policy) measures its effect on fleet cost and p95. The policy confidence intervals below use the original frozen forecast.

## Conditional pass rates across 36 test seeds

Run `python seed_sweep.py --confidence`. The comparison keeps the seed-7 training forecast and both policies fixed, expanding the earlier 12 test seeds to 36 (101–136). The five strengths are spaced by 0.02×, matching the earlier strong-spike grid. Each paired test scores spike-arrival p95 over four full replay windows and uses the same 2-second deadline. Premiums are additional simulated dollars across all four windows.

Each numerator counts seeds where tuned passes and input-only misses. Each denominator counts input-only misses. At an individual strength the 95% interval is a two-sided Wilson score interval over those misses. For a duration subtotal, the estimate is the ratio of summed counts across the five strengths; the percentile interval uses 10,000 bootstrap resamples of whole seeds, retaining all five paired outcomes together (bootstrap seed 819). Intervals are pointwise, conditional on this generator and these fixed policies. The subtotal weights the five tested strengths equally.

| Spike | Seed/scenario pairs | Tuned passes among input-only misses (rate; 95% CI) | Mean premium, all pairs | Mean premium, tuned-only passes |
| --- | ---: | --- | ---: | ---: |
| 45 min, 1.98× | 36 | 2/9 (22.2%; 6.3%–54.7%) | $2.94 | $1.50 |
| 45 min, 2.00× | 36 | 9/19 (47.4%; 27.3%–68.3%) | $3.15 | $4.33 |
| 45 min, 2.02× | 36 | 13/31 (41.9%; 26.4%–59.2%) | $3.29 | $3.87 |
| 45 min, 2.04× | 36 | 4/35 (11.4%; 4.5%–26.0%) | $3.50 | $2.62 |
| 45 min, 2.06× | 36 | 4/36 (11.1%; 4.4%–25.3%) | $3.67 | $2.44 |
| 45 min, all strengths | 180 | 32/130 (24.6%; 17.2%–33.1%) | $3.31 | $3.52 |
| 60 min, 1.98× | 36 | 1/5 (20.0%; 3.6%–62.4%) | $3.62 | $3.75 |
| 60 min, 2.00× | 36 | 7/12 (58.3%; 32.0%–80.7%) | $3.85 | $3.96 |
| 60 min, 2.02× | 36 | 12/24 (50.0%; 31.4%–68.6%) | $3.98 | $4.87 |
| 60 min, 2.04× | 36 | 13/34 (38.2%; 23.9%–55.0%) | $4.19 | $4.44 |
| 60 min, 2.06× | 36 | 7/36 (19.4%; 9.8%–35.0%) | $4.33 | $5.04 |
| 60 min, all strengths | 180 | 40/111 (36.0%; 26.6%–47.1%) | $4.00 | $4.57 |

At 2.00× the observed conditional pass rates were 9/19 for 45 minutes and 7/12 for 60 minutes. By 2.06× input-only missed all 36 seeds for each duration, and tuned passed on four and seven respectively. At 1.98× the conditional denominators were only nine and five seeds, which explains the wide intervals.

## Forecast controller versus current tuned policy

Run `python seed_sweep.py --forecast` to reproduce this comparison. The [deployment guide](docs/how-to.md#use-forecast-based-recommendations) shows how to request replica counts. The forecast controller feeds predicted next-slot input/output rates and their upcoming seasonal references to the existing pressure rule. The current tuned controller instead uses measured input/completed-output rates relative to the preceding slot. Both keep the 1.5× input and 2.5× output triggers, four waiting requests per extra worker, one warm reserve, the existing cap and identical startup, billing and routing rules.

Forecast weights (1, 0, 1) were frozen from the prior validation experiment. At each boundary, the controller observes arrivals and completions in its own last five minutes. The output estimate uses completed response length and the arrival rate, which can diverge from measured throughput when requests queue. Missing length observations use a neutral ratio. Neither decisions nor training use future outputs in the replay.

Both controllers run on the same 36 test seeds (101–136), four full windows per seed, and five output multipliers per duration. A pass means pooled end-to-end p95 ≤ 2 seconds for requests arriving during that seed's four spikes. Bills are means across seeds for all four complete windows. Recovered / lost counts paired disagreements; differences are forecast minus tuned. Brackets show pointwise 95% confidence intervals. Individual-strength pass rates use Wilson intervals; duration pass rates, paired pass-rate differences, and bill differences use 10,000 percentile bootstrap draws of whole seeds (seed 819), keeping both policies and all included strengths together. The five strengths have equal weight in each subtotal.

| Spike | Tuned pass rate [CI] | Forecast pass rate [CI] | Difference, percentage points [CI] | Recovered / lost | Mean bills, tuned / forecast | Mean bill difference, dollars [CI] |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 45 min, 1.98x | 80.6% [65.0%, 90.2%] | 80.6% [65.0%, 90.2%] | +0.0 [+0.0, +0.0] | 0 / 0 | $78.74 / $78.74 | +0.00 [+0.00, +0.00] |
| 45 min, 2.00x | 72.2% [56.0%, 84.2%] | 72.2% [56.0%, 84.2%] | +0.0 [+0.0, +0.0] | 0 / 0 | $78.95 / $78.95 | +0.00 [+0.00, +0.00] |
| 45 min, 2.02x | 50.0% [34.5%, 65.5%] | 50.0% [34.5%, 65.5%] | +0.0 [+0.0, +0.0] | 0 / 0 | $79.09 / $79.09 | +0.00 [+0.00, +0.00] |
| 45 min, 2.04x | 13.9% [6.1%, 28.7%] | 13.9% [6.1%, 28.7%] | +0.0 [+0.0, +0.0] | 0 / 0 | $79.30 / $79.30 | +0.00 [+0.00, +0.00] |
| 45 min, 2.06x | 11.1% [4.4%, 25.3%] | 11.1% [4.4%, 25.3%] | +0.0 [+0.0, +0.0] | 0 / 0 | $79.47 / $79.47 | +0.00 [+0.00, +0.00] |
| 45 min, all | 45.6% [35.6%, 55.6%] | 45.6% [35.6%, 55.6%] | +0.0 [+0.0, +0.0] | 0 / 0 | $79.11 / $79.11 | +0.00 [+0.00, +0.00] |
| 60 min, 1.98x | 88.9% [74.7%, 95.6%] | 88.9% [74.7%, 95.6%] | +0.0 [+0.0, +0.0] | 0 / 0 | $79.43 / $79.43 | +0.00 [+0.00, +0.00] |
| 60 min, 2.00x | 86.1% [71.3%, 93.9%] | 86.1% [71.3%, 93.9%] | +0.0 [+0.0, +0.0] | 0 / 0 | $79.66 / $79.66 | +0.00 [+0.00, +0.00] |
| 60 min, 2.02x | 66.7% [50.3%, 79.8%] | 66.7% [50.3%, 79.8%] | +0.0 [+0.0, +0.0] | 0 / 0 | $79.78 / $79.78 | +0.00 [+0.00, +0.00] |
| 60 min, 2.04x | 41.7% [27.1%, 57.8%] | 41.7% [27.1%, 57.8%] | +0.0 [+0.0, +0.0] | 0 / 0 | $79.99 / $79.99 | +0.00 [+0.00, +0.00] |
| 60 min, 2.06x | 19.4% [9.8%, 35.0%] | 19.4% [9.8%, 35.0%] | +0.0 [+0.0, +0.0] | 0 / 0 | $80.14 / $80.14 | +0.00 [+0.00, +0.00] |
| 60 min, all | 60.6% [50.6%, 70.0%] | 60.6% [50.6%, 70.0%] | +0.0 [+0.0, +0.0] | 0 / 0 | $79.80 / $79.80 | +0.00 [+0.00, +0.00] |

**Observed outcome.** Every one of the 360 paired comparisons had the same pass/fail outcome and the same unrounded bill for the two policies. Each passed 82/180 cases at 45 minutes and 109/180 at 60 minutes. The forecast recovered zero misses and lost zero passes. The earlier improvement in token-rate prediction did not buy a deadline pass or a cost reduction on this grid. The policies share a 2.5× output trigger and the same queue override; different rate estimates can yield the same integer worker target.

All observed paired differences are zero, so a bootstrap of those differences also has zero width. For a finite-sample uncertainty check, treat a seed as a disagreement if any of its ten paired deadline outcomes differs. Zero of 36 seeds disagreed. The exact one-sided 95% upper bound on the probability of any such disagreement on a new independent seed from this generator is 8.0% (1 − 0.05^(1/36)).

## Validation-tuned forecast controller

Run `python tune_forecast.py` to select thresholds on seed-7 validation days 8–9 and then replay seeds 101–136. The forecast weights remain (1, 0, 1). The 12 candidates combine input triggers of 1.3× or 1.5×, output triggers of 1.5×, 1.9× or 2.5×, and queue steps of 2 or 4. Validation covers ordinary traffic, a 1.5× arrival burst, and six output-spike scenarios (1.98×, 2.02× or 2.06× for 45 or 60 minutes). Each scenario pools the two validation windows. Ordinary and volume tests score all arrivals; output tests score only spike arrivals. Rank candidates by number of scenarios passing p95 ≤ 2 s, then total bill, worst p95 and numeric thresholds.

The selected thresholds were **1.5× input, 1.9× output and four waiting requests per extra worker**. This candidate passed 8/8 validation scenarios for $367.70 total, with worst p95 of 1.636 s. The original forecast thresholds (1.5×, 2.5×, 4) passed 6/8 for $318.20. The existing recommendation defaults remain available; explicitly select the new thresholds to deploy that policy.

### Held-out Nvidia and Trainium comparison

The comparator is the published measured-rate policy (1.5× input, 2.5× output, queue step 4). Each duration comprises 36 seeds and five strengths, 1.98×–2.06× in 0.02× steps. For each seed and strength, only arrivals during its four spikes enter p95; the bill covers all four complete windows. Intervals are pointwise 95%. Each strength's two pass rates use Wilson score intervals. Duration-level rates, paired pass-rate differences and paired bill differences use 10,000 bootstrap resamples of entire seeds, keeping both policies and strengths together. Recovered/lost counts are paired deadline disagreements. Differences are forecast minus current.

| Spike | Current pass rate [CI] | Forecast pass rate [CI] | Difference, pp [CI] | Recovered / lost | Mean bills, current / forecast | Bill difference, dollars [CI] |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 45 min, 1.98x | 80.6% [65.0%, 90.2%] | 100.0% [90.4%, 100.0%] | +19.4 [+8.3, +33.3] | 7 / 0 | $78.74 / $92.01 | +13.27 [+12.46, +14.02] |
| 45 min, 2.00x | 72.2% [56.0%, 84.2%] | 100.0% [90.4%, 100.0%] | +27.8 [+13.9, +41.7] | 10 / 0 | $78.95 / $92.93 | +13.98 [+13.31, +14.60] |
| 45 min, 2.02x | 50.0% [34.5%, 65.5%] | 100.0% [90.4%, 100.0%] | +50.0 [+33.3, +66.7] | 18 / 0 | $79.09 / $93.28 | +14.19 [+13.56, +14.77] |
| 45 min, 2.04x | 13.9% [6.1%, 28.7%] | 100.0% [90.4%, 100.0%] | +86.1 [+75.0, +97.2] | 31 / 0 | $79.30 / $93.68 | +14.37 [+13.87, +14.87] |
| 45 min, 2.06x | 11.1% [4.4%, 25.3%] | 100.0% [90.4%, 100.0%] | +88.9 [+77.8, +97.2] | 32 / 0 | $79.47 / $93.91 | +14.44 [+13.83, +14.96] |
| 45 min, all | 45.6% [35.6%, 55.6%] | 100.0% [100.0%, 100.0%] | +54.4 [+44.4, +64.4] | 98 / 0 | $79.11 / $93.16 | +14.05 [+13.49, +14.58] |
| 60 min, 1.98x | 88.9% [74.7%, 95.6%] | 100.0% [90.4%, 100.0%] | +11.1 [+2.8, +22.2] | 4 / 0 | $79.43 / $96.05 | +16.62 [+15.77, +17.44] |
| 60 min, 2.00x | 86.1% [71.3%, 93.9%] | 100.0% [90.4%, 100.0%] | +13.9 [+2.8, +25.0] | 5 / 0 | $79.66 / $97.16 | +17.50 [+16.71, +18.25] |
| 60 min, 2.02x | 66.7% [50.3%, 79.8%] | 100.0% [90.4%, 100.0%] | +33.3 [+19.4, +50.0] | 12 / 0 | $79.78 / $97.59 | +17.81 [+17.04, +18.54] |
| 60 min, 2.04x | 41.7% [27.1%, 57.8%] | 100.0% [90.4%, 100.0%] | +58.3 [+41.7, +75.0] | 21 / 0 | $79.99 / $98.11 | +18.12 [+17.54, +18.71] |
| 60 min, 2.06x | 19.4% [9.8%, 35.0%] | 100.0% [90.4%, 100.0%] | +80.6 [+66.7, +91.7] | 29 / 0 | $80.14 / $98.39 | +18.25 [+17.58, +18.87] |
| 60 min, all | 60.6% [50.6%, 70.0%] | 100.0% [100.0%, 100.0%] | +39.4 [+30.0, +49.4] | 71 / 0 | $79.80 / $97.46 | +17.66 [+17.00, +18.29] |

The validation-selected controller passed all five strengths for all 36 seeds. Relative to current it recovered 98 misses at 45 minutes and 71 at 60 minutes. Because every forecast seed passed, its duration bootstrap interval collapses to 100%. A two-sided exact 95% binomial interval for a seed passing **all five** strengths is 90.3%–100% (36/36), a more informative uncertainty check. Each cost premium applies across four two-hour windows. The two policies differ in both the forecast signal and the selected trigger; this experiment does not isolate the contribution of either change.

### Held-out five-accelerator comparison

Run `python tune_forecast.py --catalog example_accelerators.json`. This second comparison transfers the same validation-selected thresholds and evaluates the same 36 paired seeds, with **Nvidia, AMD, Trainium, TPU and Positron** available to both policies. Each policy supplies its own token mix and capacity target to the same cost allocator, uses its own queues and completion telemetry, and starts each window fresh. It is a test of policy transfer to an illustrative catalog. No vendor runtime or cloud account is needed. The statistics and units match the preceding table.

| Spike | Current pass rate [CI] | Forecast pass rate [CI] | Difference, pp [CI] | Recovered / lost | Mean bills, current / forecast | Bill difference, dollars [CI] |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 45 min, 1.98x | 0.0% [0.0%, 9.6%] | 0.0% [0.0%, 9.6%] | +0.0 [+0.0, +0.0] | 0 / 0 | $84.97 / $98.36 | +13.39 [+12.47, +14.27] |
| 45 min, 2.00x | 0.0% [0.0%, 9.6%] | 0.0% [0.0%, 9.6%] | +0.0 [+0.0, +0.0] | 0 / 0 | $85.04 / $99.35 | +14.32 [+13.61, +14.96] |
| 45 min, 2.02x | 0.0% [0.0%, 9.6%] | 0.0% [0.0%, 9.6%] | +0.0 [+0.0, +0.0] | 0 / 0 | $85.30 / $99.82 | +14.52 [+13.99, +15.01] |
| 45 min, 2.04x | 0.0% [0.0%, 9.6%] | 0.0% [0.0%, 9.6%] | +0.0 [+0.0, +0.0] | 0 / 0 | $85.37 / $100.08 | +14.70 [+14.27, +15.11] |
| 45 min, 2.06x | 0.0% [0.0%, 9.6%] | 0.0% [0.0%, 9.6%] | +0.0 [+0.0, +0.0] | 0 / 0 | $85.41 / $100.37 | +14.95 [+14.52, +15.38] |
| 45 min, all | 0.0% [0.0%, 0.0%] | 0.0% [0.0%, 0.0%] | +0.0 [+0.0, +0.0] | 0 / 0 | $85.22 / $99.59 | +14.38 [+13.87, +14.87] |
| 60 min, 1.98x | 0.0% [0.0%, 9.6%] | 0.0% [0.0%, 9.6%] | +0.0 [+0.0, +0.0] | 0 / 0 | $86.50 / $102.79 | +16.29 [+15.27, +17.24] |
| 60 min, 2.00x | 0.0% [0.0%, 9.6%] | 0.0% [0.0%, 9.6%] | +0.0 [+0.0, +0.0] | 0 / 0 | $86.68 / $104.15 | +17.47 [+16.58, +18.27] |
| 60 min, 2.02x | 0.0% [0.0%, 9.6%] | 0.0% [0.0%, 9.6%] | +0.0 [+0.0, +0.0] | 0 / 0 | $86.93 / $104.71 | +17.78 [+17.02, +18.46] |
| 60 min, 2.04x | 0.0% [0.0%, 9.6%] | 0.0% [0.0%, 9.6%] | +0.0 [+0.0, +0.0] | 0 / 0 | $86.92 / $105.20 | +18.27 [+17.65, +18.83] |
| 60 min, 2.06x | 0.0% [0.0%, 9.6%] | 0.0% [0.0%, 9.6%] | +0.0 [+0.0, +0.0] | 0 / 0 | $87.02 / $105.58 | +18.55 [+18.07, +19.01] |
| 60 min, all | 0.0% [0.0%, 0.0%] | 0.0% [0.0%, 0.0%] | +0.0 [+0.0, +0.0] | 0 / 0 | $86.81 / $104.49 | +17.67 [+17.02, +18.26] |

Both five-pool policies missed the spike-arrival target in every seed/strength pair. The forecast policy spent an additional $14.38 for 45-minute spikes and $17.67 for 60-minute spikes without recovering a deadline pass. Across 36 seeds, a two-sided exact 95% interval for a seed achieving any pass across the tested scenarios is 0%–9.7%. This is a transfer result for synthetic profiles and a throughput-based allocator, not a hardware benchmark. For example, in the first seed-101 window at 1.98× for 45 minutes, the forecast policy starts with three Trainium workers and uses AMD, TPU and Positron later in the window; its spike-arrival p95 is 2.373 s. The allocator prices aggregate throughput, while the deadline is measured per request and includes queue time.

## Latency versus load for five-accelerator allocation

Run `python latency_pool.py` to reproduce the paired allocator comparison. Use `python latency_pool.py --show-curves` to export the calibration points as CSV. The catalog recommendation CLI and one-window demo default to latency-aware allocation. The historical policy sweeps retain their explicit throughput allocator.

**Calibration.** The simulator samples 4,608 paired prompt and response lengths from seed-7 training days 1–7 with replacement (sampling seed 917). For each accelerator and each of ten mean response lengths from 64 to 512 tokens, it rescales the response sizes and simulates a warm, single-worker FIFO queue. It sweeps the Poisson arrival rate from 5% through 95% of the worker's nominal throughput in five-point steps. It discards the first 512 arrivals at each point and measures nearest-rank end-to-end p95 over the remaining 4,096, including queue time. All devices see common sampled lengths and arrival gaps. The safe rate is the highest tested requests/s with p95 ≤ 2 s; zero means no tested rate qualified. These are synthetic calibration curves, not measurements on physical hardware.

| Accelerator | Safe requests/s, 128 output tokens | 192 tokens | 256 tokens |
| --- | ---: | ---: | ---: |
| Nvidia | 2.89 | 2.01 | 1.42 |
| Trainium | 1.23 | 0.44 | 0.00 |
| AMD | 2.58 | 1.73 | 1.18 |
| TPU | 2.22 | 1.28 | 0.82 |
| Positron | 2.79 | 2.00 | 1.58 |

**Decision at each boundary.** Divide predicted input tokens/s by the calibration mean prompt length (787.6 tokens) to estimate arrivals/s. Divide predicted output tokens/s by that arrival rate to estimate response length and round up to the next calibrated bin. The allocator requires enough summed safe capacity to cover both the projected arrival rate and the frozen controller's reference worker target valued on the same curves. It picks the cheapest feasible hourly mix and retains warm capacity up to the new requirement. It reports an error if the response size exceeds calibration or the catalog cannot supply the target. The model assumes representative prompt lengths and additive single-worker capacities; replay tests these approximations with heterogeneous queues and worker startup.

**Paired held-out experiment.** Both arms use the same five-chip catalog, forecast weights (1, 0, 1), thresholds (1.5× input, 1.9× output, four waiting requests), reserve, and earliest-estimated-finish router. Each experiences its own queue and completions. Only allocation changes, including the initial prewarmed mix. The comparator is the previous forecast controller with throughput-based allocation. The 36 test seeds (101–136), four windows per seed, spike strengths, durations and metric match the previous comparison. Each pass is an unrounded spike-arrival p95 ≤ 2 s; bills include startup and drain over the four entire windows.

Intervals are pointwise 95%. Per-strength pass rates use Wilson intervals. Duration pass rates, paired differences in pass rate and paired differences in mean bill use 10,000 bootstrap resamples of whole seeds, keeping the paired policies and included strengths together. Duration summaries weight the five strengths equally. Differences are latency-aware minus throughput-only. Recovered / lost counts the paired deadline disagreements.

| Spike | Throughput pass rate [CI] | Latency-aware pass rate [CI] | Difference, pp [CI] | Recovered / lost | Mean bills, throughput / latency | Bill difference, dollars [CI] |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 45 min, 1.98x | 0.0% [0.0%, 9.6%] | 100.0% [90.4%, 100.0%] | +100.0 [+100.0, +100.0] | 36 / 0 | $98.36 / $95.30 | -3.06 [-3.76, -2.32] |
| 45 min, 2.00x | 0.0% [0.0%, 9.6%] | 97.2% [85.8%, 99.5%] | +97.2 [+91.7, +100.0] | 35 / 0 | $99.35 / $95.99 | -3.37 [-3.89, -2.82] |
| 45 min, 2.02x | 0.0% [0.0%, 9.6%] | 91.7% [78.2%, 97.1%] | +91.7 [+83.3, +100.0] | 33 / 0 | $99.82 / $96.43 | -3.39 [-3.85, -2.92] |
| 45 min, 2.04x | 0.0% [0.0%, 9.6%] | 80.6% [65.0%, 90.2%] | +80.6 [+66.7, +91.7] | 29 / 0 | $100.08 / $97.11 | -2.97 [-3.43, -2.48] |
| 45 min, 2.06x | 0.0% [0.0%, 9.6%] | 55.6% [39.6%, 70.5%] | +55.6 [+38.9, +72.2] | 20 / 0 | $100.37 / $97.74 | -2.62 [-3.17, -2.02] |
| 45 min, all | 0.0% [0.0%, 0.0%] | 85.0% [78.3%, 91.7%] | +85.0 [+78.3, +91.7] | 153 / 0 | $99.59 / $96.51 | -3.08 [-3.48, -2.67] |
| 60 min, 1.98x | 0.0% [0.0%, 9.6%] | 100.0% [90.4%, 100.0%] | +100.0 [+100.0, +100.0] | 36 / 0 | $102.79 / $100.22 | -2.57 [-3.37, -1.77] |
| 60 min, 2.00x | 0.0% [0.0%, 9.6%] | 100.0% [90.4%, 100.0%] | +100.0 [+100.0, +100.0] | 36 / 0 | $104.15 / $101.21 | -2.94 [-3.68, -2.14] |
| 60 min, 2.02x | 0.0% [0.0%, 9.6%] | 100.0% [90.4%, 100.0%] | +100.0 [+100.0, +100.0] | 36 / 0 | $104.71 / $101.82 | -2.89 [-3.50, -2.24] |
| 60 min, 2.04x | 0.0% [0.0%, 9.6%] | 100.0% [90.4%, 100.0%] | +100.0 [+100.0, +100.0] | 36 / 0 | $105.20 / $102.50 | -2.70 [-3.23, -2.15] |
| 60 min, 2.06x | 0.0% [0.0%, 9.6%] | 88.9% [74.7%, 95.6%] | +88.9 [+77.8, +97.2] | 32 / 0 | $105.58 / $103.15 | -2.43 [-3.01, -1.81] |
| 60 min, all | 0.0% [0.0%, 0.0%] | 97.8% [95.6%, 99.4%] | +97.8 [+95.6, +99.4] | 176 / 0 | $104.49 / $101.78 | -2.71 [-3.21, -2.19] |

**Outcome.** With the forecast and router frozen, latency-aware allocation recovered 153 of 180 cases for 45-minute spikes and 176 of 180 for 60-minute spikes. The throughput arm reproduced the previously published bills and missed all 360 cases. Mean savings per four-window comparison were $3.08 and $2.71 respectively. The largest remaining gap was the 45-minute, 2.06× spike: 20/36 seeds passed, versus 32/36 for 60 minutes at the same strength. These are paired simulation results for this catalog and traffic distribution.

A bootstrap of all-zero outcomes gives a zero-width interval for the throughput arm. Across the 36 independent seeds, zero saw any throughput-only pass at any tested strength or duration. A two-sided exact 95% interval for that seed-level event is 0%–9.7%.

## Diagnosing the 45-minute, 2.06× misses

Run `python spike_diagnosis.py` to reproduce the baseline, a fixed capacity-margin intervention and a startup diagnostic. The original seed-7 calibration, five-chip catalog, forecast weights, 1.5×/1.9×/4 scaling thresholds and per-request router are common to both allocator arms. The replay records each request's arrival phase, assigned accelerator, wait until service and realized service time. Those diagnostics are observed after dispatch and never enter routing or forecasting.

### Where the misses occurred

On the 16 original seeds that failed, **69,203 of 70,989 late requests (97.5%) arrived during the first two slots**. For 67,734 (95.4%), service alone took at most two seconds; waiting pushed total latency past the deadline. The deadline is end-to-end, so a long queue can cause an otherwise short request to miss.

| Spike arrival time | Baseline late, in the 16 failed seeds | Baseline late, in the 20 passing seeds | With margin, same 16 failed seeds |
| --- | ---: | ---: | ---: |
| First 15 minutes | 7.26% | 5.84% | 1.24% |
| Minutes 15–30 | 8.99% | 5.60% | 0.79% |
| Minutes 30–45 | 0.44% | 0.45% | 0.48% |

These percentages pool requests within each cohort; the pass/fail decision is made separately for each seed across its four windows. The largest difference between failing and passing seeds occurred in the second slot. By the final slot both cohorts had nearly the same miss fraction. The calibrated capacity is a steady-load estimate. A spike beginning at a decision boundary first encounters a mix selected from pre-spike observations, and scale-ups at subsequent boundaries take time to become ready.

**Startup counterfactual.** Keeping the original allocator and setting every worker's startup time to zero recovered all 16 failures. On those seeds the mean of the 16 seed-level spike p95 values fell from 2.220 s to 1.502 s. This isolates the effect of readiness delay and its downstream queue feedback in the simulator. The implementable fix below retains real simulated startup times.

### Tested fix and cost

The opt-in margin requires 25% more calibrated requests/s before selecting the cheapest feasible integer worker mix at each decision, including initial prewarming. It can change both counts and chip types. It uses no signal about when the spike will start. The same fixed 25% setting was tested on the original seeds and confirmed on 36 separate seeds (201–236); the experiment did not search for the cheapest margin.

| Seeds | Baseline passes [95% CI] | Margin passes [95% CI] | Paired change, percentage points [95% CI] | Mean full bills, baseline / margin | Extra cost [95% CI] |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original 101–136 | 20/36, 55.6% [39.6%, 70.5%] | 36/36, 100% [90.4%, 100%] | +44.4 [27.8, 61.1] | $97.74 / $130.48 | $32.74 [$32.36, $33.11] |
| Fresh 201–236 | 21/36, 58.3% [42.2%, 72.9%] | 36/36, 100% [90.4%, 100%] | +41.7 [27.8, 58.3] | $97.86 / $130.83 | $32.97 [$32.65, $33.29] |

Each pass is based on the unrounded p95 for spike arrivals across four paired windows. Each bill covers all four full two-hour windows. The pass rates use Wilson intervals; the paired pass-rate and cost differences use 10,000 bootstrap resamples of whole seeds. The 25% margin raised the measured bill by about one-third; 36/36 is an observed result on synthetic traces. To enable it for catalog recommendations or the one-window demo, pass `--capacity-margin 0.25` with latency allocation. The default remains zero.

## Validation-selected capacity margin for 45-minute, 2.06× spikes

Run `python tune_margin.py` to reproduce the search and paired confirmation. The five simulated accelerators, latency/load curves, forecast weights, 1.5× / 1.9× / 4 triggers, startup times, reserve and router match the 25% experiment. Only the capacity margin varies.

**Selection rule.** Test every whole percentage from 0% through 25% on 16 separate validation seeds (301–316). Each seed has four two-hour windows with spike starts at minutes 15, 30, 45 and 60. A candidate must attain unrounded spike-arrival p95 ≤ 2 seconds on **every validation seed**. Minimize the mean full four-window bill among qualifying settings, breaking exact cost ties by smaller margin. Integer fleet choices can change abruptly, so every grid point is scored. The selected margin is frozen before comparing it with 25% on 36 new paired seeds (401–436). This estimates the cheapest qualifying setting on the tested grid for this stress scenario.

<details>
<summary>All validation candidates</summary>

| Capacity margin | Passing seeds | Worst seed p95 (s) | Mean bill |
| ---: | ---: | ---: | ---: |
| 0% | 14/16 | 2.0640 | $97.57 |
| 1% | 16/16 | 1.6759 | $110.38 |
| 2% | 16/16 | 1.6794 | $111.33 |
| 3% | 16/16 | 1.6615 | $112.50 |
| 4% | 16/16 | 1.6722 | $112.87 |
| 5% | 16/16 | 1.6419 | $113.33 |
| 6% | 16/16 | 1.5596 | $113.42 |
| 7% | 16/16 | 1.5565 | $114.33 |
| 8% | 16/16 | 1.4318 | $115.41 |
| 9% | 16/16 | 1.9856 | $118.19 |
| 10% | 16/16 | 1.9104 | $118.74 |
| 11% | 16/16 | 1.3701 | $120.83 |
| 12% | 16/16 | 1.3728 | $121.52 |
| 13% | 16/16 | 1.3914 | $122.01 |
| 14% | 16/16 | 1.3763 | $122.96 |
| 15% | 16/16 | 1.3766 | $123.60 |
| 16% | 16/16 | 1.2634 | $120.72 |
| 17% | 16/16 | 1.2640 | $121.42 |
| 18% | 16/16 | 1.1744 | $122.09 |
| 19% | 16/16 | 1.1746 | $123.58 |
| 20% | 16/16 | 1.1711 | $123.61 |
| 21% | 16/16 | 1.2872 | $127.25 |
| 22% | 16/16 | 1.3111 | $131.75 |
| 23% | 16/16 | 1.1588 | $129.84 |
| 24% | 16/16 | 1.1554 | $130.29 |
| 25% | 16/16 | 1.1554 | $130.84 |

</details>

**Validation picked 1%.** It passed 16/16 with worst p95 1.6759 s at $110.38 mean cost. Zero margin cost $97.57 but passed 14/16. The 25% comparator passed 16/16 at $130.84. A 1% capacity increment can change the integer mix materially: the initial target moves from two Nvidia workers at 0% to one Trainium plus two TPU workers at 1%.

| Margin | Fresh seeds passing [95% CI] | Worst seed p95 | Mean four-window bill [95% CI] |
| ---: | ---: | ---: | ---: |
| Validation-selected 1% | 35/36 · 97.2% [85.8%, 99.5%] | 2.2190 s | $110.11 [$109.72, $110.49] |
| Reference 25% | 36/36 · 100% [90.4%, 100%] | 1.1659 s | $130.44 [$130.12, $130.79] |

The 1% margin saved **$20.34 per four-window comparison** (15.6%; paired 95% CI for dollar savings $19.94–$20.74) and lost one pass. Its paired pass-rate change was −2.8 percentage points (95% CI −8.3 to 0.0). Passing validation did not guarantee a pass on every fresh seed. Pass-rate intervals use Wilson scores; mean bills and paired differences use 10,000 whole-seed percentile bootstrap draws. Differences use unrounded paired values. To try the selected setting, use `--capacity-margin 0.01` with the latency allocator. The default margin remains zero.

## Multi-turn prefix caching: forecast and routing ablation

Run `python multiturn_sweep.py` to reproduce the four paired policies. Every arm has identical physical cache behavior. Baseline ignores cache locality in planning and dispatch, but a follow-up that happens to land on a warm worker still gets the prefill saving. Forecast-only changes the demand estimate and allocation; routing-only changes the estimated finish time for each candidate worker; both enables both changes.

**Forecast.** Measure raw and uncached input tokens/s at dispatch for the same arrivals in the preceding five minutes. Multiply the next slot's raw input forecast by the observed uncached/raw fraction (default 1 for an empty window) to forecast prefill tokens/s. Decode demand and total offered arrivals are preserved. The input trigger uses predicted prefill work. Each chip's calibrated safe rate is adjusted by the ratio of estimated service time for the full prompt to that for the uncached prompt. This is a service-time approximation; replay tests the resulting integer mix and tail latency. Each policy sees only its own cache and completion history.

**Router.** Estimate each worker's finish time from its queue, remaining uncached prefill on that particular worker, and expected decode time. An overloaded warm worker can lose to an idle cold worker. Each worker holds up to 65,536 prefix tokens across sessions with least-recently-used eviction. Completion publishes an append-only session prefix including generated tokens. Candidate lookups do not refresh the cache; the selected worker gets credit for the matching prefix present at dispatch. The simulator treats that match as reusable for the assigned request even if another entry is later evicted. Retired workers lose their cache; new workers start cold. This models session-local reuse without cross-session deduplication, remote KV transfer, or a GPU memory allocator.

**Traces and comparison.** Seven synthetic seed-7 training windows fit seasonal raw input, output and arrival rates and calibrate full-prefill curves. Each of 36 fresh seeds (501–536) generates four two-hour traces. Sessions have 3–5 planned turns, 25–70 seconds apart; turns beyond the window are dropped. Follow-ups include the exact preceding conversation plus new input. Output lengths grow by 2.06× for 45 minutes, starting at minutes 15, 30, 45 and 60 in the four windows. Arrivals are fixed externally so all policies receive the same timestamps and requests; the simulator does not delay a follow-up based on its parent's replayed latency. Every arm uses the five pools, 1% capacity margin, (1.5, 1.9, 4) triggers, the same initial fleet, startup and drain. This workload differs from the independent-request margin experiment.

A seed passes if the nearest-rank end-to-end p95 of arrivals during its four spikes is ≤ 2 s. Bills cover all four full windows. The cached fraction is the mean across seeds of reused input tokens divided by raw input tokens over those windows. Pass-rate intervals are pointwise 95% Wilson intervals. Mean bill and paired differences versus baseline use 10,000 percentile bootstrap draws of entire seeds. Comparisons use unrounded values.

| Policy | Mean four-window bill [95% CI] | Paired bill difference vs baseline [95% CI] | Cached input | Mean seed p95, spike / whole (s) | Spike passes [95% CI] | Whole-window passes [95% CI] |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | $133.62 [$133.02, $134.22] | Reference | 3.8% | 2.960 / 1.472 | 0/36 [0%, 9.6%] | 36/36 [90.4%, 100%] |
| Forecast only | $131.59 [$130.97, $132.18] | −$2.03 [−$2.40, −$1.69] | 3.6% | 3.060 / 1.489 | 0/36 [0%, 9.6%] | 36/36 [90.4%, 100%] |
| Routing only | $133.64 [$133.03, $134.24] | +$0.01 [−$0.03, +$0.06] | 24.6% | 2.762 / 1.401 | 0/36 [0%, 9.6%] | 36/36 [90.4%, 100%] |
| Both | $119.00 [$118.47, $119.53] | −$14.63 [−$15.10, −$14.14] | 20.9% | 5.146 / 1.689 | 0/36 [0%, 9.6%] | 34/36 [81.9%, 98.5%] |

Routing alone delivered the highest reuse and lowest mean spike p95, at essentially the baseline bill. Combining the features saved 10.9% versus baseline but increased mean spike p95 by 2.186 s and lost two whole-window passes. These traces support a real cost tradeoff; none of the four configurations demonstrated a two-second spike p95 pass. Differences use unrounded paired bills. The zero observed spike pass rates leave uncertainty about future seeds, as the intervals indicate.

## Why cache-aware planning raised spike latency, and a margin test

Run `python tune_cache_margin.py`. The experiment keeps the multi-turn generator, five-chip catalog, 65,536-token local caches, cache-aware router, forecast weights, and scaling thresholds from the four-arm experiment. The target is unrounded end-to-end p95 ≤ 2 s among arrivals during a 45-minute, 2.06× output spike. Each seed pools arrivals from four spikes at different onset times. The bill includes all four full two-hour windows.

**Diagnostic design.** Replay the original 36 seeds (501–536) with 1% margin in three configurations: routing only, both cache features, and both features with the allocator's cache capacity credit disabled. The third run still forecasts uncached input and uses it for the input-pressure trigger. It removes only the increase in each worker's calibrated requests/s attributed to estimated prefill savings. All three use the same physical prefix cache and dispatch algorithm, with their own resulting assignments and queues. The replay records time waiting and time in service separately.

**What reproduced the regression.** The combined policy multiplied each pool's estimated safe request rate by the modeled speedup from skipping cached prefill. This lets a cheaper fleet satisfy the planner's capacity test. With that credit enabled, mean seed spike p95 was 5.146 s and the mean bill was $119.00. Disabling only the credit, while retaining the uncached-token forecast and the cache-aware router, reproduced the routing-only result: 2.762 s and $133.64. This identifies the capacity conversion as the effective change in this simulation. It does not establish that the uncached-token predictor itself was biased.

| Spike arrival phase | Mean wait, routing only | Mean wait, both | Late requests, routing only / both |
| --- | ---: | ---: | ---: |
| First 15 minutes | 0.277 s | 0.501 s | 54,222 / 97,599 |
| Minutes 15–30 | 2.260 s | 3.196 s | 123,829 / 142,650 |
| Minutes 30–45 | 0.061 s | 0.065 s | 6,932 / 6,510 |

During minutes 15–30 mean service time stayed near 0.43 s in both arms while the wait increased by 0.936 s. Across all phases, 91.8% of late requests under the combined policy had service time at or below 2 s: queueing pushed them over. These are request-level phase means and counts, not components that can be added to reconstruct a percentile. The credit estimates mean service-time savings from observed cache reuse; those savings did not sustain the assumed tail-latency capacity during this spike.

**Selection design.** On 12 disjoint validation seeds (601–612), test margins of 1, 5, 10, 15, 20, 25, 30, 40, 50, 65, 80, and 100 percent for the combined policy. Select among margins deployable on all seeds, first maximizing the number of seeds meeting the spike deadline, then minimizing mean full-window cost. Freeze that single setting before scoring seeds 701–736. The routing-only comparator retains the original 1% margin. This tests the effect of the combined policy and its chosen headroom against that operational baseline.

All validation margins from 1% through 15% were feasible on 12/12 seeds. At 1% and 5% none passed; at 10% one passed; **15% passed all 12** (worst spike p95 1.961 s, mean bill $130.09). At 20% and 25%, only 10 and 9 seeds respectively had feasible targets throughout, although each feasible seed passed. At 30% and above all candidates encountered capacity limits. No validation deadline or catalog violation is counted as a successful seed.

**Fresh-seed capacity handling.** A strict first replay encountered a catalog-limit error at the frozen 15% margin. To score actual latency and cost on every seed, the comparison below retains the last deployable desired counts at infeasible boundaries, then retries normal selection at the next boundary. This fallback was used to complete the evaluation after encountering the error; neither the margin nor the seed cohort changed. It applies to either arm, and we report passes achieved without invoking it separately.

| Fresh-seed policy | Seeds passing [95% CI] | Mean seed spike p95 | Mean full bill [95% CI] | Seeds passing with no fallback |
| --- | ---: | ---: | ---: | ---: |
| Cache-aware routing only, 1% margin | 2/36 · 5.6% [1.5%, 18.1%] | 2.561 s | $133.84 [$132.97, $134.70] | 2/36 |
| Cache-aware forecast + routing, selected 15% | 33/36 · 91.7% [78.2%, 97.1%] | 1.799 s | $130.22 [$129.60, $130.83] | 32/36 |

The selected policy recovered 31 deadline passes and lost zero. Its paired pass-rate gain was **86.1 percentage points** (95% CI 75.0–97.2), with mean savings of **$3.62** per four-window comparison (95% CI $2.95–$4.32). Routing only held its target at one boundary on one seed. The selected policy held its target at two boundaries on two seeds. The proportions are seed-level Wilson intervals; bill means and paired differences use 10,000 percentile bootstrap draws of entire seeds. This didn't test whether a separately tuned margin for routing only could improve its tradeoff.
