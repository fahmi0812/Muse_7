"""Tests for FactGate and DeadEndTracker."""
import unittest
from pathlib import Path
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.factgate import FactGate
from core.dead_ends import DeadEndTracker

class TestFactGateAndDeadEnds(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp_dir.name)
        self.db_path = self.data_dir / "muse7.db"
        self.factgate = FactGate(self.db_path)
        self.dead_ends = DeadEndTracker(self.data_dir, threshold=2)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_factgate_witness(self):
        test_file = self.data_dir / "sample.txt"
        test_file.write_text("initial content", encoding="utf-8")

        res = self.factgate.record_evidence(
            evidence_id="ev_001",
            task_name="test_task",
            status="ATTESTED",
            stdout="success output",
            watched_paths=[test_file]
        )
        self.assertEqual(res["status"], "ATTESTED")

        # Verify pristine -> should be ATTESTED
        status, _ = self.factgate.verify_witness("ev_001")
        self.assertEqual(status, "ATTESTED")

        # Modify file -> should become STALE
        test_file.write_text("modified content", encoding="utf-8")
        status, _ = self.factgate.verify_witness("ev_001")
        self.assertEqual(status, "STALE")

    def test_dead_ends_pivot(self):
        task = "failing_task"
        should_piv, _ = self.dead_ends.should_pivot(task)
        self.assertFalse(should_piv)

        self.dead_ends.record_failure(task, "error 1")
        self.dead_ends.record_failure(task, "error 2")

        should_piv, msg = self.dead_ends.should_pivot(task)
        self.assertTrue(should_piv)
        self.assertIn("Failure threshold reached", msg)

if __name__ == "__main__":
    unittest.main()
