"""Small, hand-computable regressions for the historical replay contract."""
import unittest
from collections import deque
from random import Random
from unittest.mock import Mock, patch

from accelerator_pool import AcceleratorPool, CacheForecastController, CapacityUnavailable
from demand_forecast import predict_rates
from latency_pool import LatencyPool
from pressure_policy import fit_forecast, pressure_target
from queue_replay_example import SLOT, Worker, make_day, make_days, replay
from reactive_balancer import choose_target
from tune_cache_margin import CatalogFallback


class ReplayTests(unittest.TestCase):
    def test_native_overdue_routing_and_observer_parity(self):
        import queue_replay_example as engine
        if engine.kernels is None:
            self.skipTest("native extension is not installed")
        jobs = [[(0, 1, 20), (0, 1, 30), (5, 2, 1), (6, 2, 1)], [(1, 1, 1)]]
        def run():
            events = []
            result = replay(jobs, [(1, 1, 1)] * 2, [(2, 0), (1, 1)],
                            chips=[(1, 1, 3, 1), (2, 2, 1, 5)], overdue_reserve=True,
                            on_request=lambda *args: events.append(args))
            return result, events
        with patch.object(engine, "kernels", None):
            expected = run()
        self.assertEqual(run(), expected)

    def test_retirement_drains_queue_and_bills_boot_and_drain(self):
        chips = [(1, 1, 3600, 5), (1, 1, 3600, 10)]
        jobs = [[(899, 1, 1), (899.5, 2, 1)], [(0.5, 0, 1)]]
        cost, latency = replay(jobs, [(1, 1, 1)] * 2, [(1, 0), (0, 1)], chips=chips)
        self.assertEqual(latency, [2, 4.5, 10.5])
        self.assertEqual(cost, 909 + 900)

    def test_overdue_estimate_uses_only_observable_state(self):
        for actual_end in (12, 1200):
            w = Worker(0, 0, actual_end + 2, deque([(actual_end, 2), (actual_end + 2, 2)]), 4, 0)
            chips = [(1, 1, 1, 0)]
            w.observe(10)
            self.assertEqual(w.estimate(10, chips), 12)
            self.assertEqual(w.estimate(10, chips, True), 14)
            w.observe(actual_end)
            self.assertEqual(w.estimate(actual_end, chips, True), actual_end + 2)

    def test_seed_owned_by_experiment(self):
        rng = Random(7)
        expected = [make_day(rng) for _ in range(2)]
        self.assertEqual(make_days(2), expected)
        self.assertEqual(make_day(), expected[0])
        self.assertNotEqual(expected[0], expected[1])

    def test_forecast_and_integer_pressure(self):
        day = [[(0, 3, 5), (1, 7, 1)]] * 8
        self.assertEqual(fit_forecast([day])[0], (10/SLOT, 6/SLOT, 3))
        self.assertEqual(predict_rates((100, 30), 2, 4, 3, (1, 0, 1)), (200, 180))
        self.assertEqual(choose_target((2, 1), 150, 100, 1.5, 1), (4, 1))
        self.assertEqual(pressure_target((2, 1), 100, 100, 100, 100, 8), (5, 1))

    def test_throughput_cache_controller_rejected_before_dispatch(self):
        pool = AcceleratorPool({"x": dict(prefill=1, decode=1, hourly=1, startup=0, limit=1)})
        with self.assertRaisesRegex(ValueError, "requires latency"):
            CacheForecastController([], [], (1.5, 2, 4), pool)

    def test_cache_controller_starts_with_full_prefill(self):
        pool = Mock(supports_cache_credit=True)
        controller = CacheForecastController([(6000, 800, 100)] * 8, [8] * 8, (1.5, 1.9, 4), pool)
        controller.target_from_counts(4, 6000, 800, 0, arrivals=2400, completions=2400)
        self.assertEqual(pool.allocate.call_args.kwargs["uncached_fraction"], 1)

    def test_uncalibrated_output_uses_fallback_only_for_capacity_errors(self):
        pool = LatencyPool.__new__(LatencyPool)
        pool.mean_input, pool.lengths = 1, (512,)
        with self.assertRaises(CapacityUnavailable):
            pool.allocate((1, 0), (1, 513))
        controller = Mock()
        controller.target_from_counts.side_effect = [CapacityUnavailable("unavailable"), ValueError("invalid")]
        policy = CatalogFallback(controller, (1,), (5,))
        self.assertEqual(policy.target_from_counts(), (5,))
        self.assertEqual(policy.failures, 1)
        with self.assertRaisesRegex(ValueError, "invalid"):
            policy.target_from_counts()
