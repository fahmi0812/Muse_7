"""Tests for Resource Governor."""
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.resource_governor import ResourceGovernor, GovDecision

class TestResourceGovernor(unittest.TestCase):
    def test_governor_evaluation(self):
        gov = ResourceGovernor()
        decision = gov.evaluate()
        self.assertIsInstance(decision, GovDecision)
        self.assertIn(decision.action, ["ALLOW_PARALLEL", "SERIAL_ONLY", "THROTTLE_WAIT", "ABORT_PRESSURE"])
        self.assertGreaterEqual(decision.self_rss_mib, 0.0)

    def test_custom_limits_mock(self):
        gov = ResourceGovernor({
            "mem_abort_mib": 10,
            "mem_throttle_mib": 20,
            "mem_serial_mib": 50,
            "balloon_caution_mib": 4000,
            "psi_some_abort": 90.0,
            "psi_some_throttle": 80.0,
            "psi_some_serial": 70.0,
            "swap_abort_pct": 99.0,
            "max_parallel_workers": 3
        })
        # Override parse_meminfo to simulate auditmuse2 pressure (MemAvailable=448 MiB, Balloon=6140)
        gov.parse_meminfo = lambda: {"MemAvailable": 448.0, "MemTotal": 8192.0, "Balloon": 6140.0, "SwapTotal": 2048.0, "SwapFree": 1024.0}
        gov.parse_psi_memory = lambda: 56.56

        decision = gov.evaluate()
        # With MemAvailable=448 (< 600 mib serial) and Balloon=6140 (> 4000), should be SERIAL_ONLY
        self.assertEqual(decision.action, "SERIAL_ONLY")
        self.assertEqual(decision.concurrency, 1)

if __name__ == "__main__":
    unittest.main()
