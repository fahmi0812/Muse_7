"""Tests for Wave Coordinator."""
import unittest
from pathlib import Path
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.wave_coordinator import WaveCoordinator, WaveResult, WaveTask
from core.resource_governor import ResourceGovernor
from core.resource_reaper import ResourceReaper
from core.taint_guard import TaintGuard

class TestWaveCoordinator(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp_dir.name)
        self.gov = ResourceGovernor()
        self.reaper = ResourceReaper(self.data_dir)
        self.tg = TaintGuard()
        self.coord = WaveCoordinator(self.data_dir, self.gov, self.reaper, self.tg)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_run_worker_success(self):
        res = self.coord.run_worker(["python3", "-c", "print('hello wave')"])
        self.assertIsInstance(res, WaveResult)
        self.assertEqual(res.exit_code, 0)
        self.assertIn("hello wave", res.stdout)

    def test_run_worker_timeout(self):
        res = self.coord.run_worker(["sleep", "5"], timeout_sec=0.2)
        self.assertEqual(res.exit_code, -999)

if __name__ == "__main__":
    unittest.main()
