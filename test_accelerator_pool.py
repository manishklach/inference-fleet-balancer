"""Regression checks for non-default catalogs and capacity accounting."""
import unittest

from accelerator_pool import AcceleratorPool
from queue_replay_example import replay


class CatalogReplayTests(unittest.TestCase):
    def test_added_chip_startup_service_and_bill(self):
        # The fifth type starts at t=900; the t=901 request waits until t=920.
        chips = [(100, 100, 1, 0)] * 4 + [(200, 50, 3, 20)]
        schedule = [(1, 0, 0, 0, 0), (0, 0, 0, 0, 1)]
        forecast = [(100, 50, 50)] * 2
        bill, latency = replay([[], [(1, 200, 50)]], forecast, schedule, chips=chips)
        self.assertEqual(latency, [21])
        self.assertEqual(bill, 1.0)

    def test_current_workers_and_limits(self):
        profile = dict(prefill=6000, decode=1000, hourly=3, startup=120, limit=2)
        pool = AcceleratorPool({"warm": profile, "custom": dict(profile, hourly=1)})
        self.assertEqual(pool.allocate((2, 0), (6000, 800)), (0, 2))
        self.assertEqual(pool.allocate((2, 0), (6000, 800), (1, 0)), (1, 1))
        with self.assertRaises(ValueError):
            pool.allocate((5, 0), (6000, 800))

class LatencyAllocatorTests(unittest.TestCase):
    def test_curve_contains_queueing_delay(self):
        from latency_pool import load_curve
        # Constant service of 1 second. Alternating arrivals create pairs.
        samples = [(1, 1, gap) for _ in range(400) for gap in (0.1, 1.9)]
        curve = load_curve(samples, (2, 2, 1, 0), 1, 1)
        self.assertEqual(len(curve), 19)
        self.assertAlmostEqual(curve[0][1], 1)
        self.assertGreater(curve[-1][1], 1.8)
        self.assertTrue(all(a[0] < b[0] for a, b in zip(curve, curve[1:])))

    def test_capacity_uses_slo_and_absolute_offered_load(self):
        from latency_pool import LatencyPool
        from queue_replay_example import CHIPS
        # A controlled calibration: one pool cannot serve this mix within 2 s.
        pool = LatencyPool.__new__(LatencyPool)
        profile = dict(prefill=6000, decode=1000, hourly=3, startup=120, limit=4)
        AcceleratorPool.__init__(pool, {"a": profile, "b": dict(profile, hourly=1)})
        pool.capacity_margin = 0
        pool.mean_input = 100
        pool.lengths = (50, 100)
        pool.safe_rates = {CHIPS[0]: (4, 2), CHIPS[1]: (2, 1), pool.chips[1]: (4, 0)}
        self.assertEqual(pool.allocate((1, 0), (500, 260)), (3, 0))
        self.assertEqual(pool.allocate((1, 0), (500, 250)), (0, 2))
        pool.capacity_margin = .25
        self.assertEqual(pool.allocate((1, 0), (500, 260)), (4, 0))
        with self.assertRaises(ValueError):
            pool.allocate((1, 0), (500, 505))
