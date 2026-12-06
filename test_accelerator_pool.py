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
