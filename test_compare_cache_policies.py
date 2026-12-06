import unittest

from compare_cache_policies import select


class MarginSelectionTests(unittest.TestCase):
    def test_require_deployability_then_maximize_passes_then_minimize_bill(self):
        arms = [("routing", n) for n in (0, 1, 5, 10)]
        rows = [dict(zip(arms, values)) for values in (
            (None, (1, 2.01, {}), (4, 2, {}), (6, 1.5, {})),
            ((1, 1, {}), (1, 1, {}), (4, 2, {}), (6, 1.5, {})),
        )]
        self.assertEqual(select(rows, arms), (-2, 4, ("routing", 5)))

    def test_all_infeasible(self):
        with self.assertRaisesRegex(ValueError, "No margin deployable"):
            select([{("both", 20): None}], [("both", 20)])
