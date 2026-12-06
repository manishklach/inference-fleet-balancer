# Reproduce the C++ reserve study locally and on EC2

The study measures two different clocks. Each simulated request has an arrival time and a completion time, which determine whether its trace meets the two-second spike p95 target. The benchmark also measures elapsed time on the real CPU executing the simulator. The speedup graph uses that second clock.

## Build and check a local reference

Use a C++17 compiler and CMake 3.19 or later. The study runs entirely in the executable. Python 3 is used below to launch independent timed processes and compare their outputs. From a Bash shell:

```bash
git clone https://github.com/manishklach/inference-fleet-load-balancer.git
cd inference-fleet-load-balancer
git switch --detach 7b63cae
cmake -S . -B build/release -DCMAKE_BUILD_TYPE=Release
cmake --build build/release --config Release --parallel 4
ctest --test-dir build/release -C Release --output-on-failure
exe=./build/release/fleet-backtest
"$exe" --study --threads 1 --details > serial.jsonl
"$exe" --study --threads 8 --details > parallel.jsonl
cmp serial.jsonl parallel.jsonl
```

A successful `cmp` exits silently. With Visual Studio, the executable is `build\release\Release\fleet-backtest.exe`. For a byte comparison on Windows, use `cmd.exe` redirection for both files and `fc.exe /b serial.jsonl parallel.jsonl`. The default `--study` output omits individual validation scores. Use `--details` on both runs to include them.

## Repeat the Sydney measurement

The published run used Availability Zone `ap-southeast-2a`, AMI `ami-0447ae07d2969fb2e`, Amazon Linux 2023.12.20261204 and a Release build compiled with four build jobs. It bootstrapped via EC2 user data, transferred compressed results via the console, verified their digest locally, then terminated the instance. The interactive steps below use SSH and SCP so you can inspect the files before shutdown.

1. In the EC2 console choose Asia Pacific (Sydney), Amazon Linux 2023 x86_64, and the CPU-only **c7i.2xlarge**. The measured host exposed four cores and two hardware threads per core. Select an SSH key you control, a subnet with internet access, and allow SSH from your own IP. For the commands below, select a public IPv4 address. Set instance-initiated shutdown behavior to **Terminate** and enable deletion of the root volume on termination.
2. Connect as `ec2-user`. Install build tools with `sudo dnf install -y git gcc-c++ cmake python3`. Record `lscpu`, `g++ --version`, and `cat /etc/os-release`. Run the clone, checkout, Release build and checks above. The published run used GNU 11.5.0. Its C++ sources were at `ad09177`; `7b63cae` includes the six-count harness with those same C++ sources.
3. From the checkout, run the complete timed sweep and check the results:

```bash
python3 benchmark_study.py "$exe" 1 2 4 8 16 32 > benchmark.json
python3 - <<'PY'
import hashlib, json
from pathlib import Path
raw = Path("serial.jsonl").read_bytes()
result = json.loads(Path("benchmark.json").read_text())
assert len(raw.splitlines()) == result["records"] == 249
assert hashlib.sha256(raw).hexdigest() == result["sha256"]
assert len(result["trials"]) == 36
for n, seconds in result["medians_seconds"].items():
    print(f'{n:>2} workers  {seconds:.3f} seconds  {result["speedup_by_threads"][n]:.2f}x')
PY
```

4. **Retrieve the results while the instance is running.** On your workstation, set `HOST` to the instance DNS name and `KEY` to your SSH private-key path. Copy both files, then run the same Python verification block locally in the download directory. The first Sydney attempt terminated before console output could be retrieved. The published timings come from the second instance.

```bash
scp -i "$KEY" "ec2-user@$HOST:inference-fleet-load-balancer/benchmark.json" .
scp -i "$KEY" "ec2-user@$HOST:inference-fleet-load-balancer/serial.jsonl" .
```

5. Once both files verify locally, terminate your benchmark instance. With the AWS CLI configured for your account, set `INSTANCE_ID` to the ID from step 1 and run the commands below. Also clean up any security group or key pair you created specifically for the test. Both Sydney benchmark instances reached the terminated state.

```bash
aws ec2 terminate-instances --region ap-southeast-2 --instance-ids "$INSTANCE_ID"
aws ec2 wait instance-terminated --region ap-southeast-2 --instance-ids "$INSTANCE_ID"
```

## What the harness measures and verifies

| Phase | Work performed per timed process |
| --- | --- |
| Training | Generate seven training days with seed 7, fit the forecast and calibrate five accelerator pools. |
| Validation | Evaluate 35%, 38%, 40%, 45%, 50% and 60% reserve on seeds 1801–1824. Rank by number of passes, then by mean bill. Bootstrap the selection 1,000 times. |
| Held-out | Freeze the selected margin and compare it with 35% on seeds 1901–1948. Each seed has four two-hour windows with different onsets of a 45-minute, 2.50× output-length spike. Score pooled spike-arrival latency and bill the full windows. |
| Reporting | Compute Wilson pass-rate intervals and 10,000 paired bootstrap draws. Emit 144 validation rows, 96 held-out rows and nine summary rows. |

The harness launches six blocks of six processes. Each thread count occupies every position once. Wall time includes process launch, training, both cohorts, resampling and output collection. Compilation, CTest, JSON parsing and digest verification are outside the timer. Speedup is the one-thread median divided by the median for that thread count. The graph's vertical bars show observed run ranges, not confidence intervals.

Every worker owns its seed's random stream, requests and replay state. Results are collected in seed order before selection and reporting. During validation, 32 requested threads have only 24 seeds to distribute. On the Sydney host, 16 and 32 software workers share eight vCPUs. A host with 32 physical cores would test a different question.

For the published Linux build, the independent serial digest is `0df3e611aaef16b2d8797843cd66cace23f65eaef10e63c64722e33d9d6d74d4`. On another host, compare every run with a serial run from that build. The Windows comparison used numeric tolerances for the 105 shared archived records (absolute 1e-10, relative 1e-12). The same-host Linux check compared the full byte stream. [Measured timings](ec2-thread-scaling.json) · [Linux serial records](ec2-study-serial.jsonl) · [Benchmark harness](../benchmark_study.py)

## Rebuild the published figure

From a checkout containing the published timing files, run `python -m pip install matplotlib`, then `python docs/figures/plot_thread_scaling.py`. The script reads the local Ryzen and Sydney JSON files and writes `docs/figures/thread-scaling.png`. Keep new measurements in a separate file when comparing hosts. [Scaling graph and tables](../README.md#parallel-performance-across-the-full-study)
