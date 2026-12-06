import unittest

from demand_forecast import uncached_share
from prefix_cache import PrefixCache
from queue_replay_example import replay


class CacheTests(unittest.TestCase):
    def test_local_completion_eviction_and_retirement(self):
        cache = PrefixCache(True, token_limit=120)
        a, b = object(), object()
        cache.keep_workers([a, b])
        job = (0, 100, 10, "s", 0)
        follow = (2, 130, 10, "s", 110)
        cache.on_finish(a, job, 1)
        cache.advance(.99)
        self.assertEqual(cache.hit(a, follow), 0)
        cache.advance(1)
        self.assertEqual((cache.hit(a, follow), cache.hit(b, follow)), (110, 0))
        cache.on_finish(a, (0, 30, 10, "other", 0), 2)
        cache.advance(2)
        self.assertEqual(cache.hit(a, follow), 0)
        cache.on_finish(a, job, 3)
        cache.keep_workers([b])
        cache.advance(3)
        self.assertNotIn(a, cache.entries)

    def test_routing_waits_for_a_short_queue_and_spills_when_busy(self):
        def run(aware, filler):
            trace = [[(0, 100, 10, "s", 0), (2, filler, 10, "other", 0),
                      (2.1, 120, 10, "s", 110)]]
            cache = PrefixCache(aware)
            _, lags = replay(trace, [(1, 1, 10)], [(2,)], chips=[(100, 100, 1, 0)], cache=cache)
            return lags[-1], cache.saved
        self.assertEqual(run(False, 50)[1], 0)
        latency, saved = run(True, 50)
        self.assertAlmostEqual(latency, .7)
        self.assertEqual(saved, 110)
        self.assertEqual(run(True, 300)[1], 0)

    def test_blind_worker_still_reuses_and_rates_have_no_future_tokens(self):
        cache = PrefixCache(False)
        jobs = [[(0, 100, 10, 1, 0), (5, 120, 10, 1, 110)]]
        _, lags = replay(jobs, [(1, 1, 10)], [(1,)], chips=[(100, 100, 1, 0)], cache=cache)
        self.assertAlmostEqual(lags[-1], .2)
        self.assertEqual(cache.recent_uncached(6, 2), 5)
        self.assertEqual(uncached_share(120, 10), 1/12)
        self.assertEqual(uncached_share(0, 0), 1)

    def test_forecast_uses_observed_uncached_share_without_shrinking_decode(self):
        from unittest.mock import Mock
        from accelerator_pool import CacheForecastController
        pool = Mock()
        pool.allocate.return_value = (3, 1)
        policy = CacheForecastController([(6000, 800, 100)] * 8, [8] * 8, (1.5, 1.9, 4), pool)
        policy.observe_prefill(6000, 2400)
        result = policy.target_from_counts(4, 6000, 800, 0, arrivals=2400, completions=2400)
        self.assertEqual(result, (3, 1))
        args, kwargs = pool.allocate.call_args
        self.assertEqual(args[1], (6000, 800))
        self.assertEqual(kwargs["uncached_fraction"], .4)
        with self.assertRaises(ValueError):
            policy.observe_prefill(100, 101)
