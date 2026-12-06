import unittest
from random import Random

from multiturn_sweep import sessions


class SpikeWindowTests(unittest.TestCase):
    def test_lengthening_spike_preserves_arrivals_and_scales_only_selected_outputs(self):
        base = sessions(Random(41))
        stressed = sessions(Random(41), first=4, spike_slots=4, factor=2.30)
        for i, (original, changed) in enumerate(zip(base, stressed)):
            self.assertEqual([(r[0], r[3]) for r in original], [(r[0], r[3]) for r in changed])
            outputs = [round(r[2] * 2.30) if i >= 4 else r[2] for r in original]
            self.assertEqual(outputs, [r[2] for r in changed])
