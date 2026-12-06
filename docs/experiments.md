# Experiment ledger

Run the historical Python commands from a checkout with Python 3.11. For the standalone reproduction of the multi-turn reserve study, see the [C++ build, results and three-way benchmark](../README.md#standalone-c-backtest). The code owns the frozen scenario parameters; the catalog is [example_accelerators.json](../example_accelerators.json). Charts and full historical tables live in the [results archive](../EXPERIMENTS.md). A seed identifies a traffic stream, so repeated spike strengths on the same seed are paired observations.

| Question | Command after `python` | Split or frozen comparison | Evidence |
| --- | --- | --- | --- |
| Mixed vs Nvidia-only, base/peak vs eight slots | `queue_replay_example.py` | Seed 7, seven training days, two validation, two test | [Four schedules](../EXPERIMENTS.md#reproduced-results) |
| Arrival bursts, warm reserve | `reactive_balancer.py` | Same split, matched bursts | [Latency and bill](../EXPERIMENTS.md#reacting-to-unexpected-traffic) |
| Input vs completed outputs and queue triggers | `pressure_policy.py` | Same split, validation grid | [Trigger selection](../EXPERIMENTS.md#validation-tuned-output-and-queue-triggers) |
| Duration, spike-only and crossover grids | `spike_sweep.py` with `--spike-only`, optionally `--fine-grid` or `--crossover` | Seed 7, four test windows | [Spike-only tables](../EXPERIMENTS.md#does-the-premium-pay-off-for-requests-arriving-during-the-spike) |
| Generalization and conditional rescues | `seed_sweep.py`, `--strong`, or `--confidence` | 101–112 or 101–136 | [Conditional pass rates](../EXPERIMENTS.md#conditional-pass-rates-across-36-test-seeds) |
| Forecast errors and fleet decisions | `demand_forecast.py`, then `seed_sweep.py --forecast` | Seed 7 training; 101–136 for fleet test | [Forecast controller](../EXPERIMENTS.md#forecast-controller-versus-current-tuned-policy) |
| Tuned controller on two vs five pools | `tune_forecast.py` with and without `--catalog example_accelerators.json` | Same validation and 101–136 test | [Transfer experiment](../EXPERIMENTS.md#validation-tuned-forecast-controller) |
| Load curves vs throughput | `latency_pool.py` | 101–136, same router and forecast | [Load curves](../EXPERIMENTS.md#latency-versus-load-for-five-accelerator-allocation) |
| Single-turn startup and margin | `spike_diagnosis.py`, `tune_margin.py` | 101–136/201–236 diagnosis; 301–316 validation, 401–436 test | [Margin result](../EXPERIMENTS.md#validation-selected-capacity-margin-for-45-minute-206-spikes) |
| Cache ablation and margin | `multiturn_sweep.py`, `tune_cache_margin.py` | 501–536 ablation, 601–612 validation, 701–736 test | [Cache regressions](../EXPERIMENTS.md#multi-turn-prefix-caching-forecast-and-routing-ablation) |
| Equal tuning and fallback | `compare_cache_policies.py`, then add `--fallback` | 801–836; 901–936 | [Results](cache-policy-results.txt) |
| 15% vs 17% reserve | `tune_spike_reserve.py` | 1001–1016 validation; 1101–1136 test | [Results](spike-reserve-results.txt) |
| 15/17 and 17/30 stress grids | `stress_reserve.py` or `stress_reserve.py --strong`; add `--report-only` for saved records | 1201–1248; 1501–1548 | [15/17](reserve-stress.csv) · [17/30](strong-reserve-stress.csv) |
| 17% vs selected 30%, 2.30× | `tune_spike_reserve.py --strong` | 1301–1316; 1401–1448 | [Results](strong-reserve-results.txt) |
| 30% vs selected 35%, 2.50× | `tune_spike_reserve.py --extreme --output docs/extreme-reserve.csv` | 1601–1616; 1701–1748 | [Unrounded records](extreme-reserve.csv) |
| 35% vs selected 45%, 2.50× | `tune_spike_reserve.py --reserve35` | 1801–1824; 1901–1948 | [Results](reserve35-results.txt) |
| Overdue service sensitivity, 35%, 2.50× | `review_backtest.py` | 2001–2048; pooled spike and worst spike slot | [Results](review-backtest.txt) |
| Additive capacity on warm fleets | `validate_capacity.py` | Held-out service sample 31415; arrivals 31000–31009 | [Calibration check](multiworker-calibration.txt) |

The [C++ benchmark guide](how-to-benchmark.md) covers the 36-run Sydney scaling experiment, the timing boundary, paired policy scoring and result retrieval. [Linux serial output](ec2-study-serial.jsonl) · [All trial times](ec2-thread-scaling.json)

For traceability, use the Git revision with the archived results; the review started at `5a0e0b3`. The [artifact checksum index](artifact-sha256.json) records SHA-256 digests of the synthetic catalog and result files after normalizing line endings to LF. Run `python verify_artifacts.py` to check them. Earlier studies with tables only are preserved in the results archive.
