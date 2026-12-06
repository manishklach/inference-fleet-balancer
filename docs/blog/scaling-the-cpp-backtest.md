# What happened when eight vCPUs ran 32 backtest workers?

Eight workers ran our full inference-fleet study in **2.90 seconds**. Sixteen took **3.05 seconds** and 32 took **2.99 seconds**. We ran the extra configurations because the simulator had plenty of independent seeds to schedule. The question was whether giving the scheduler more runnable work would buy anything after all eight virtual CPUs were occupied.

The work began with a fleet decision. Across five synthetic accelerator pools, would a larger reserve get more multi-turn traces under a two-second spike p95? Training, replay and validation had to finish before we could answer. Moving the simulator to standalone C++ brought a matched single-seed workload from 10.078 seconds in Python to 0.287 seconds on a Ryzen laptop. That left another opportunity. The four traffic windows for seed 1901 can run at the same time as those for seed 1902. [Single-seed benchmark and parity checks](../../README.md#single-seed-performance-across-implementations)

## Where the curve bends

We rented a Sydney c7i.2xlarge with four physical Intel cores and eight logical processors. Each invocation fitted the forecast, calibrated the pools, tried six reserve margins on 24 validation seeds, then compared two margins on 48 fresh seeds. At one, two and four workers, median time fell from **15.30 to 8.10 to 4.13 seconds**. Using both hardware threads on each core brought it down another 1.23 seconds.

![Median speedup relative to one worker on each CPU](../figures/thread-scaling.png)

The fastest eight-worker run took 2.89 seconds and the slowest took 2.93. Even the fastest 32-worker run took 2.94 seconds. All six worker settings ran six times in a balanced order. Eight was the best setting for this host and workload. The experiment did not isolate scheduling overhead, cache contention or memory bandwidth, so the timings alone cannot attribute the slowdown to any one of them. [Every trial and its run order](../ec2-thread-scaling.json)

## A faster answer has to be the same answer

A rounded pass rate could hide a changed routing or billing result. We kept the fitted model read-only, gave each seed its own replay state, and collected results in seed order. Then we compared the complete study output with an independent one-worker execution. Across 36 timed runs, all 249 records matched byte for byte, including fallback counts, full-precision costs and p95s, bootstrap selections and confidence intervals.

The policy conclusion survived. A 45% reserve passed 48 of 48 held-out traces versus 37 at 35%, at an extra simulated $6.88 per seed. That is the cost of the simulated fleet serving the four windows. The benchmark's 2.90 seconds is elapsed time on the EC2 CPU used to evaluate the policy. Keeping both measurements visible lets a reader answer two separate questions: which policy to choose, and how long the next experiment will take. [Reserve study results](../../README.md#standalone-c-backtest) · [Reproduce the EC2 experiment](../how-to-benchmark.md)
