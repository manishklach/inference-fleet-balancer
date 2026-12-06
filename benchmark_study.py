"""Benchmark and verify full standalone studies. Pass the Release executable as argv[1]."""
import hashlib
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

exe = Path(sys.argv[1]).resolve()
workers = int(sys.argv[2]) if len(sys.argv) > 2 else 4
if workers <= 1:
    raise SystemExit("choose at least two parallel workers")
reference = None
archive = Path(__file__).with_name("docs") / "standalone-reserve-study.jsonl"
archived = [json.loads(line) for line in archive.read_bytes().splitlines()]
trials = []
for order in ([1, workers], [workers, 1], [1, workers], [workers, 1]):
    for threads in order:
        start = time.perf_counter()
        output = subprocess.check_output([exe, "--study", "--threads", str(threads), "--details"])
        elapsed = time.perf_counter() - start
        if reference is None:
            reference = output
            records = [json.loads(line) for line in output.splitlines()]
            validation = [r for r in records if r.get("seed", 0) in range(1801, 1825)]
            expected = {(s, m) for s in range(1801, 1825) for m in (35, 38, 40, 45, 50, 60)}
            if len(validation) != 144 or {(r["seed"], r["margin"]) for r in validation} != expected:
                raise RuntimeError("validation records missing")
            # Standard libraries can round differently across operating systems.
            # The frozen artifact is a Windows reference. Serial/parallel checks are exact everywhere.
            if sys.platform == "win32" and [r for r in records if r not in validation] != archived:
                raise RuntimeError("study differs from archived standalone results")
        if output != reference:
            raise RuntimeError(f"full study output changed at {threads} threads")
        trials.append({"threads": threads, "seconds": elapsed})
medians = {t: statistics.median(r["seconds"] for r in trials if r["threads"] == t) for t in (1, workers)}
print(json.dumps({"trials": trials, "medians_seconds": medians, "speedup": medians[1]/medians[workers],
                  "records": len(reference.splitlines()), "sha256": hashlib.sha256(reference).hexdigest()}, indent=2))
