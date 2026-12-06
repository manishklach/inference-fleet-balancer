"""Test an overdue-head estimate on paired fresh multi-turn traces."""
from concurrent.futures import ProcessPoolExecutor
from functools import partial

from forecast_comparison import summarize_forecast
from tune_cache_margin import trained_replay


def compare(seed, run):
    key = ("catalog-max", 35)
    return [run(seed, [key], factor=2.5, hold_last=True, overdue_reserve=mode,
                score_slots=True)[key] for mode in (False, True)]


if __name__ == "__main__":
    with ProcessPoolExecutor(max_workers=6) as workers:
        rows = list(workers.map(partial(compare, run=trained_replay()), range(2001, 2049)))
    print("seed,baseline_cost,baseline_p95,baseline_worst_slot,overdue_cost,overdue_p95,overdue_worst_slot")
    paired = []
    for seed, (a, b) in enumerate(rows, 2001):
        print(seed, *(value for cost, p95, counts in (a, b)
                      for value in (cost, p95, counts["worst_slot_p95"])), sep=",")
        paired.append([(45, 2.5, a[1] <= 2, b[1] <= 2, a[0], b[0])])
    summarize_forecast(paired, 45, 2.5)
    for index, label in enumerate(("historical", "overdue")):
        passes = sum(pair[index][2]["worst_slot_p95"] <= 2 for pair in rows)
        print(f"{label}: {passes}/{len(rows)} traces passed every spike slot")
