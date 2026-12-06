"""Paired wall-clock benchmark of the reference and native fleet backtest."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
from statistics import median
import struct
import subprocess
import sys
import sysconfig
from time import perf_counter

ROOT = Path(__file__).resolve().parent
ARMS = (("catalog-max", 35), ("catalog-max", 45))


def measure(args):
    os.environ["FLEET_BACKEND"] = args.worker
    if args.worker == "cpp":
        sys.path.insert(0, str(args.native_dir.resolve()))
    import queue_replay_example
    import tune_cache_margin as experiment
    if (Path(queue_replay_example.__file__).suffix == ".py") != (args.worker == "python"):
        raise RuntimeError("Use a clean source checkout and a separate --native-dir")
    original = experiment.replay
    digest = hashlib.sha256()
    replay_seconds = 0.0
    requests = 0

    def measured(*pos, **kw):
        nonlocal replay_seconds, requests
        if args.verify:
            def record(slot, offset, kind, wait, service):
                digest.update(struct.pack("<ididd", slot, offset, kind, wait, service))
            kw["on_request"] = record
        begin = perf_counter()
        bill, lags = original(*pos, **kw)
        replay_seconds += perf_counter() - begin
        requests += len(lags)
        if args.verify:
            digest.update(struct.pack("<d", bill))
            digest.update(struct.pack(f"<{len(lags)}d", *lags))
        return bill, lags

    experiment.replay = measured
    begin = perf_counter()
    run = experiment.trained_replay()
    calibrated = perf_counter()
    result = run(args.seed, ARMS, hold_last=True, factor=2.50)
    end = perf_counter()
    return dict(training=calibrated-begin, replay=replay_seconds, backtest=end-calibrated,
                total=end-begin, requests=requests, digest=digest.hexdigest(),
                outcomes=[result[k][:2] for k in ARMS])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native-dir", type=Path, default=None)
    parser.add_argument("--check-only", action="store_true", help="Verify outputs without timing trials")
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--seed", type=int, default=1901)
    parser.add_argument("--worker", choices=("python", "cpp"), help=argparse.SUPPRESS)
    parser.add_argument("--verify", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.native_dir is None:
        local = ROOT / "build/native-lib"
        args.native_dir = local if local.is_dir() else Path(sysconfig.get_path("platlib"))
    if args.worker:
        print(json.dumps(measure(args)))
        return
    if args.rounds < 2:
        parser.error("use at least two paired rounds")

    def trial(backend, verify=False):
        command = [sys.executable, __file__, "--native-dir", str(args.native_dir),
                   "--seed", str(args.seed), "--worker", backend]
        if verify:
            command.append("--verify")
        return json.loads(subprocess.check_output(command, text=True))

    checks = [trial(b, True) for b in ("python", "cpp")]
    for key in ("digest", "requests", "outcomes"):
        if checks[0][key] != checks[1][key]:
            raise RuntimeError(f"Parity failure for {key}: {checks[0][key]} vs {checks[1][key]}")
    if args.check_only:
        print(f"Matched {checks[0]['requests']} requests, bills and outcomes: {checks[0]['digest']}")
        return
    runs = {"python": [], "cpp": []}
    for i in range(args.rounds):
        for backend in (("cpp", "python") if i % 2 else ("python", "cpp")):
            row = trial(backend)
            if row["outcomes"] != checks[0]["outcomes"] or row["requests"] != checks[0]["requests"]:
                raise RuntimeError("Timed trial changed the workload or outcomes")
            runs[backend].append({k: row[k] for k in ("training", "replay", "backtest", "total")})
    summary = {}
    for metric in runs["cpp"][0]:
        py, cpp = (median(r[metric] for r in runs[b]) for b in ("python", "cpp"))
        summary[metric] = {"python_s": py, "cpp_s": cpp, "speedup": py/cpp}
    print(json.dumps(dict(seed=args.seed, rounds=args.rounds, python=sys.version, os=platform.platform(),
                          requests=checks[0]["requests"], sha256=checks[0]["digest"],
                          outcomes=checks[0]["outcomes"], medians=summary, trials=runs), indent=2))


if __name__ == "__main__":
    main()
