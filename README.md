# Inference Fleet Load Balancer

A CPU-based simulator for choosing accelerator counts every 15 minutes and routing each inference request to a worker. It evaluates Nvidia, Trainium, AMD, TPU and Positron profiles against a two-second end-to-end p95 target. The prices, service rates, traffic and startup times are synthetic.

**Latest release:** [v0.2.0 — release notes and downloads](https://github.com/manishklach/inference-fleet-load-balancer/releases/tag/v0.2.0). Windows x64 downloads include the standalone study executable and a CPython 3.11 wheel. To build this version from source, check out `v0.2.0` before following the instructions below.

**Start here:** [Build the C++ backtest and reproduce the EC2 benchmark](docs/how-to-benchmark.md) · [Run the Python controller and adapt it for deployment](docs/how-to.md) · [Read the scaling story](docs/blog/scaling-the-cpp-backtest.md)

## Standalone C++ backtest

The complete multi-turn reserve study runs on CPU with a C++17 compiler and CMake 3.19+. The executable generates training and evaluation traffic from seeds, fits the forecast, calibrates the five pools, adjusts capacity every 15 minutes, routes individual requests with prefix caching, and reports spike p95 and the simulated bill. The five synthetic hardware profiles are compiled into this build. Historical experiment drivers and the configurable Python API are still available.

```sh
cmake -S . -B build/standalone -DCMAKE_BUILD_TYPE=Release
cmake --build build/standalone --config Release
ctest --test-dir build/standalone -C Release --output-on-failure
./build/standalone/fleet-backtest --study
```

With Visual Studio on Windows, run `build\standalone\Release\fleet-backtest.exe --study` after the same build and test commands. The standalone path requires no interpreter, extension, downloaded trace or GPU. Run the executable without arguments for the seed-1901 benchmark scenario. For a custom cohort, use e.g. `--seed 2001 --seeds 12 --minutes 60 --factor 2.6 --margins 35,45`. Each seed uses four two-hour windows with different spike start times. The bill covers the full windows, while the two-second p95 target applies to requests arriving during the spikes.

**Study reproduction.** On 24 validation seeds, 45% was the cheapest reserve to pass all 24. On the 48 held-out seeds, it passed 48/48 (95% Wilson CI 92.6–100%) versus 37/48 for 35% (63.5–86.7%). The paired gain was 22.9 percentage points (95% bootstrap CI 12.5–35.4) for an extra simulated $6.88 per seed ($6.19–$7.57). All 96 held-out bill, spike p95 and fallback-count records match the archived study at its published precision. [Standalone study output](docs/standalone-reserve-study.jsonl) · [Archived reference](docs/reserve35-results.txt)

### Parallel performance across the full study

Use `fleet-backtest --study --threads 4` to run four seeds at a time, or `--threads 1` for a serial baseline. By default the executable uses the reported logical CPU count, capped at the number of seeds in the cohort. Custom `--seeds` runs also accept `--threads`. Binary request audits use one worker to preserve trace order. Each active seed holds its own traffic and replay state, so increasing the worker count also increases memory use.

The benchmark timed the **entire process** on a four-core, eight-logical-processor AMD Ryzen 3 5300U (Windows x64, MSVC Release). Each run trained and calibrated once, evaluated six margins on 24 validation seeds, froze the winner, compared two policies on 48 held-out seeds, and computed bootstrap and Wilson intervals. Each thread count ran four times, once in each position within a four-run block. Times include startup, training, both cohorts, resampling and writing the detailed JSON lines.

| Threads | Median full-study wall time | Speedup vs. 1 thread | Time saved by doubling threads |
| ---: | ---: | ---: | ---: |
| 1 | 20.01 s | 1.00× | — |
| 2 | 11.24 s | 1.78× | 43.8% |
| 4 | 7.30 s | 2.74× | 35.0% |
| 8 | 5.13 s | 3.90× | 29.8% |

Gains diminished with each doubling. Scaling continued past the four physical cores: using all eight logical processors saved another 2.17 seconds per study. Eight threads were fastest in every block. These measurements cover up to eight threads on this CPU.

**Exact parity.** All 16 runs produced byte-identical detailed output, with the same SHA-256 digest as the earlier serial benchmark. That covers all 144 validation and 96 held-out seed-policy records (bill, spike p95 and fallback count), plus all nine summary records, including selection, resampling counts and confidence intervals. Workers share the fitted model read-only, and the program aggregates in seed order after each cohort finishes. Add `--details` to inspect individual validation scores. To repeat the timing and byte comparison, run `python benchmark_study.py PATH_TO_EXECUTABLE`. CTest also checks full serial/parallel parity using only the standalone executable and CMake. [Per-run timings and output digest](docs/thread-scaling.json)

#### Sydney EC2 scaling through 32 workers

The CPU-only `c7i.2xlarge` exposed eight vCPUs across four physical Intel Xeon Platinum 8488C cores. The Amazon Linux 2023 Release build ran the same 24-seed validation and 48-seed held-out study six times at each worker count, once in each position within a six-run block. At 16 and 32 workers the worker threads share the same eight vCPUs.

| EC2 workers | Median full-study time | Speedup vs. 1 worker | Observed time range |
| ---: | ---: | ---: | ---: |
| 1 | 15.30 s | 1.00× | 15.20–15.35 s |
| 2 | 8.10 s | 1.89× | 8.07–8.11 s |
| 4 | 4.13 s | 3.70× | 4.12–4.15 s |
| 8 | 2.90 s | 5.27× | 2.89–2.93 s |
| 16 | 3.05 s | 5.02× | 2.98–3.17 s |
| 32 | 2.99 s | 5.11× | 2.94–3.01 s |

The lowest median was **2.90 s at 8 workers**. Compared with eight workers, 16 workers took 4.9% longer and 32 took 3.1% longer. The study evaluates at most 24 seeds concurrently during validation and 32 during the 48-seed held-out phase with the 32-worker setting.

![Full-study speedup on Sydney EC2 through 32 workers and local Ryzen through eight workers](docs/figures/thread-scaling.png)

Each line uses its own host's one-thread median as the baseline. Vertical bars span the observed runs. Shading marks worker counts above the EC2 vCPU count.

All 36 timed runs matched an independent EC2 single-thread run byte for byte across all 249 records, including each validation and held-out score and the bootstrap and confidence-interval summaries. The 105 records also present in the Windows archive passed a numeric comparison (absolute tolerance 1e-10, relative tolerance 1e-12). Reproduce with `python benchmark_study.py PATH_TO_EXECUTABLE 1 2 4 8 16 32`. [EC2 timings and output digest](docs/ec2-thread-scaling.json) · [All 249 Linux records](docs/ec2-study-serial.jsonl) · [Build, benchmark, retrieve results and terminate EC2](docs/how-to-benchmark.md)

### Single-seed performance across implementations

Each build ran seed 1901 with the 35% and 45% policies on the same Ryzen 3 5300U CPU (Windows x64, CPython 3.11.9, MSVC Release). The table gives median single-thread wall time over six trials per build, using each of the six execution orders once. Timing excludes process launch, imports, compilation and the separate audit. Replay time is included in backtest time.

| Median elapsed time | Python | Cython/C++ extension | Standalone C++ | Speedup vs Python | Speedup vs extension |
| --- | ---: | ---: | ---: | ---: | ---: |
| Train and calibrate | 3.343 s | 1.301 s | 0.108 s | 31.04× | 12.08× |
| Request replay | 6.113 s | 1.879 s | 0.145 s | 42.28× | 13.00× |
| Backtest including trace generation and scoring | 6.710 s | 2.433 s | 0.179 s | 37.41× | 13.56× |
| Training plus backtest | 10.078 s | 3.734 s | 0.287 s | 35.16× | 13.03× |

Before timing, the harness compared binary hashes of the generated request inputs and the dispatch results across all three builds. All 342,236 dispatches matched, including accelerator choice, wait, service time, end-to-end latency and each window's bill. On this seed, 35% reserve cost $183.29 at 1.771 s spike p95, and 45% cost $191.01 at 1.637 s. To reproduce the three-way comparison, install the extension with `python -m pip install .`, then run `python benchmark_native.py --standalone PATH_TO_EXECUTABLE`. [Individual timings, hashes and full-precision results](docs/standalone-benchmark.json)

## Run a comparison

```sh
python -m unittest discover -v
python queue_replay_example.py
```

The second command fits the input/output forecast and compares mixed and Nvidia-only fleets on held-out traffic. The mixed 15-minute schedule cost $25.70 at 1.540s p95 versus $27.20 at 1.400s for Nvidia only, across two two-hour windows. The Python reference runs directly from a checkout.

## C++ performance

The native build runs the request loop, pending-work queues, load-curve calibration and fleet search as C++. Cython compiles the forecast, controller, cache and replay modules into CPython extensions. Experiment drivers, synthetic trace generation for multi-turn traffic, and reporting remain available in Python. Source builds require a C++ compiler, such as MSVC Build Tools on Windows or GCC/Clang on Linux.

```sh
python -m pip install .
inference-fleet-load-balancer --help
python benchmark_native.py --check-only
python benchmark_native.py
```

Measured on a Ryzen 3 5300U CPU with 64-bit CPython 3.11.9, Windows and MSVC 14.44 release optimization. Each trial fits the synthetic forecast and five-pool calibration, generates four two-hour multi-turn windows, and evaluates both the 35% and 45% reserve policies under 45-minute, 2.50× spikes. Seed 1901 produces **342,236 request dispatches** across both arms.

| Median wall time, six trials per build | Python | C++ build | Speedup |
| --- | ---: | ---: | ---: |
| Train forecast and calibrate pools | 3.469 s | 1.254 s | 2.77× |
| Request replay only, inside the backtest | 6.012 s | 1.791 s | 3.36× |
| Backtest including trace generation and scoring | 6.666 s | 2.328 s | 2.86× |
| **Training plus backtest** | 10.077 s | 3.622 s | 2.78× |

Each measurement uses one process and one compute thread. Paired trials alternate execution order after an untimed verification run. The full-workload paired speedups ranged from 2.52× to 2.92×. Timing starts after imports and excludes compilation, process launch, verification and result-file I/O. The replay row is part of the backtest row. These times measure simulator execution on this machine.

The verifier requires identical binary digests of every dispatch's arrival offset, accelerator type, queue wait, service time, latency, and each window's bill. Both arms also retain identical spike p95 and total bills. A separate replay matched all 96 archived bill, spike-p95 and fallback-count records for seeds 1901–1948 at the published precision. The checked-in Python source is the reference for the benchmark; `FLEET_BACKEND=cpp` requires the extension and `FLEET_BACKEND=python` disables native kernels. [Raw timings, digest and replay outcomes](docs/native-benchmark.json)

## What the reserve experiments found

| Fresh paired comparison | Baseline passes | Selected policy passes | Mean extra cost per eight-hour trace |
| --- | ---: | ---: | ---: |
| 45 min, 2.06× output, 15% → 17% | 30/36 | 36/36 | $1.67 |
| 45 min, 2.30× output, 17% → 30% | 30/48 | 48/48 | $9.66 |
| 45 min, 2.50× output, 30% → 35% | 24/48 | 40/48 | $3.38 |
| 45 min, 2.50× output, 35% → 45% | 37/48 | 48/48 | $6.88 |

Each row has its own test cohort. A pass requires the pooled p95 of spike arrivals to be at most two seconds. Costs include startup and drain across all four operating windows.

![Paired pass rates for 17% and 30% reserve over spike strength and duration](docs/figures/reserve-sweep.png)

```mermaid
flowchart LR
    T["Observed arrivals, completions, queue and cache"] --> F["Forecast next slot"]
    F --> A["Select warm capacity from calibrated pools"]
    A --> W["Launch or retire workers"]
    W --> R["Route by estimated finish time"]
    R --> T
```

## Review backtest: accounting for unfinished overdue work

The historical router credits an active head request with zero remaining service once its predicted duration elapses. We tested reserving one predicted service duration for an overdue head until its completion is observable. Both policies kept 35% fleet reserve, real simulated startup delays and the catalog-maximum fallback. Seeds 2001–2048 received identical multi-turn traces with four 45-minute, 2.50× output spikes per seed.

| Router | Seeds meeting pooled 2s spike p95 (Wilson 95% CI) | Mean eight-hour bill | Seeds meeting 2s p95 in every spike slot |
| --- | ---: | ---: | ---: |
| Historical estimate | 40/48 · 83.3% (70.4–91.3%) | $179.81 | 0/48 |
| Overdue-head allowance | 45/48 · 93.8% (83.2–97.9%) | $179.23 | 1/48 |

Five seeds gained a pooled pass and zero lost one. The paired gain was 10.4 percentage points (95% CI +2.1 to +20.8); the simulated bill fell by $0.59 per trace (95% CI $0.16–$1.00). Differences use unrounded paired bills and 10,000 whole-seed bootstrap draws. The stricter metric checks all twelve 15-minute spike slots independently. This single stress scenario supports testing the allowance on other traffic. Historical commands retain their frozen estimator.

Run `python review_backtest.py` to reproduce this comparison and `python validate_capacity.py` for the independent multi-worker load check. CPU is sufficient for both. Real accelerator measurements would be needed to calibrate or validate a serving deployment. [Per-seed output](docs/review-backtest.txt)

**Selection sensitivity.** The original 2.50× validation searches selected 35% and 45% again. Repeating selection on 1,000 whole-seed bootstrap samples chose 35% in 999/1,000 draws of its 16-seed cohort. On the later 24-seed cohort, 45% won 616 draws and 38% won 384. The 45% result is sensitive to which validation seeds appear; those frequencies describe the existing samples rather than another independent test.

## Research and operating guides

- [Experiment ledger and reproduction commands](docs/experiments.md)
- [Full results with confidence intervals, graphs and diagrams](EXPERIMENTS.md)
- [Verified review findings and simulator assumptions](docs/review-findings.md)
- [Research retrospective](innovation-research-breakthroughs.md) and [deployment guide](docs/how-to.md)
- [What happened when eight vCPUs ran 32 backtest workers?](docs/blog/scaling-the-cpp-backtest.md)
- [From token forecasts to fleet decisions](docs/blog/from-tokens-to-fleets.md) and [the startup window](docs/blog/the-startup-window.md)

## Earlier experiment links

<a id="how-a-fleet-decision-reaches-a-request"></a>[How a fleet decision reaches a request](EXPERIMENTS.md#how-a-fleet-decision-reaches-a-request)

<a id="what-should-the-fleet-run-during-a-multi-turn-spike"></a>[What should the fleet run during a multi-turn spike?](EXPERIMENTS.md#what-should-the-fleet-run-during-a-multi-turn-spike)

<a id="what-happens-when-the-catalog-runs-out"></a>[What happens when the catalog runs out?](EXPERIMENTS.md#what-happens-when-the-catalog-runs-out)

<a id="why-seven-traces-missed-with-either-fallback"></a>[Why seven traces missed with either fallback](EXPERIMENTS.md#why-seven-traces-missed-with-either-fallback)

<a id="where-does-17-headroom-start-missing"></a>[Where does 17% headroom start missing?](EXPERIMENTS.md#where-does-17-headroom-start-missing)

<a id="why-17-missed-during-45-minute-230-spikes"></a>[Why 17% missed during 45-minute, 2.30× spikes](EXPERIMENTS.md#why-17-missed-during-45-minute-230-spikes)

<a id="when-does-30-reserve-earn-its-premium"></a>[When does 30% reserve earn its premium?](EXPERIMENTS.md#when-does-30-reserve-earn-its-premium)

<a id="why-30-reserve-missed-at-250-for-45-minutes"></a>[Why 30% reserve missed at 2.50× for 45 minutes](EXPERIMENTS.md#why-30-reserve-missed-at-250-for-45-minutes)

<a id="the-eight-misses-at-35-reserve"></a>[The eight misses at 35% reserve](EXPERIMENTS.md#the-eight-misses-at-35-reserve)

<a id="explore-the-project"></a>[Explore the project](EXPERIMENTS.md#explore-the-project)

<a id="run-the-example"></a>[Run the example](EXPERIMENTS.md#run-the-example)

<a id="multi-accelerator-fleet"></a>[Multi-accelerator fleet](EXPERIMENTS.md#multi-accelerator-fleet)

<a id="reproduced-results"></a>[Reproduced results](EXPERIMENTS.md#reproduced-results)

<a id="held-out-latency-against-the-deadline"></a>[Held-out latency against the deadline](EXPERIMENTS.md#held-out-latency-against-the-deadline)

<a id="traffic-and-chronological-split"></a>[Traffic and chronological split](EXPERIMENTS.md#traffic-and-chronological-split)

<a id="search-and-selection"></a>[Search and selection](EXPERIMENTS.md#search-and-selection)

<a id="fifteen-minute-rebalancing"></a>[Fifteen-minute rebalancing](EXPERIMENTS.md#fifteen-minute-rebalancing)

<a id="router-simulator-and-billing"></a>[Router, simulator, and billing](EXPERIMENTS.md#router-simulator-and-billing)

<a id="interpreting-and-adapting-the-example"></a>[Interpreting and adapting the example](EXPERIMENTS.md#interpreting-and-adapting-the-example)

<a id="reacting-to-unexpected-traffic"></a>[Reacting to unexpected traffic](EXPERIMENTS.md#reacting-to-unexpected-traffic)

<a id="longer-outputs-and-queue-pressure"></a>[Longer outputs and queue pressure](EXPERIMENTS.md#longer-outputs-and-queue-pressure)

<a id="validation-tuned-output-and-queue-triggers"></a>[Validation-tuned output and queue triggers](EXPERIMENTS.md#validation-tuned-output-and-queue-triggers)

<a id="when-do-the-extra-signals-pay-for-themselves"></a>[When do the extra signals pay for themselves?](EXPERIMENTS.md#when-do-the-extra-signals-pay-for-themselves)

<a id="does-the-premium-pay-off-for-requests-arriving-during-the-spike"></a>[Does the premium pay off for requests arriving during the spike?](EXPERIMENTS.md#does-the-premium-pay-off-for-requests-arriving-during-the-spike)

<a id="fine-grid-spike-arrival-results"></a>[Fine-grid spike-arrival results](EXPERIMENTS.md#fine-grid-spike-arrival-results)

<a id="spike-only-crossover-at-001-resolution"></a>[Spike-only crossover at 0.01× resolution](EXPERIMENTS.md#spike-only-crossover-at-001-resolution)

<a id="spike-only-crossover-across-random-test-seeds"></a>[Spike-only crossover across random test seeds](EXPERIMENTS.md#spike-only-crossover-across-random-test-seeds)

<a id="stronger-output-spikes-across-the-same-12-seeds"></a>[Stronger output spikes across the same 12 seeds](EXPERIMENTS.md#stronger-output-spikes-across-the-same-12-seeds)

<a id="forecasting-next-slot-demand-from-recent-traffic"></a>[Forecasting next-slot demand from recent traffic](EXPERIMENTS.md#forecasting-next-slot-demand-from-recent-traffic)

<a id="conditional-pass-rates-across-36-test-seeds"></a>[Conditional pass rates across 36 test seeds](EXPERIMENTS.md#conditional-pass-rates-across-36-test-seeds)

<a id="forecast-controller-versus-current-tuned-policy"></a>[Forecast controller versus current tuned policy](EXPERIMENTS.md#forecast-controller-versus-current-tuned-policy)

<a id="validation-tuned-forecast-controller"></a>[Validation-tuned forecast controller](EXPERIMENTS.md#validation-tuned-forecast-controller)

<a id="held-out-nvidia-and-trainium-comparison"></a>[Held-out Nvidia and Trainium comparison](EXPERIMENTS.md#held-out-nvidia-and-trainium-comparison)

<a id="held-out-five-accelerator-comparison"></a>[Held-out five-accelerator comparison](EXPERIMENTS.md#held-out-five-accelerator-comparison)

<a id="latency-versus-load-for-five-accelerator-allocation"></a>[Latency versus load for five-accelerator allocation](EXPERIMENTS.md#latency-versus-load-for-five-accelerator-allocation)

<a id="diagnosing-the-45-minute-206-misses"></a>[Diagnosing the 45-minute, 2.06× misses](EXPERIMENTS.md#diagnosing-the-45-minute-206-misses)

<a id="where-the-misses-occurred"></a>[Where the misses occurred](EXPERIMENTS.md#where-the-misses-occurred)

<a id="tested-fix-and-cost"></a>[Tested fix and cost](EXPERIMENTS.md#tested-fix-and-cost)

<a id="validation-selected-capacity-margin-for-45-minute-206-spikes"></a>[Validation-selected capacity margin for 45-minute, 2.06× spikes](EXPERIMENTS.md#validation-selected-capacity-margin-for-45-minute-206-spikes)

<a id="multi-turn-prefix-caching-forecast-and-routing-ablation"></a>[Multi-turn prefix caching: forecast and routing ablation](EXPERIMENTS.md#multi-turn-prefix-caching-forecast-and-routing-ablation)

<a id="why-cache-aware-planning-raised-spike-latency-and-a-margin-test"></a>[Why cache-aware planning raised spike latency, and a margin test](EXPERIMENTS.md#why-cache-aware-planning-raised-spike-latency-and-a-margin-test)
