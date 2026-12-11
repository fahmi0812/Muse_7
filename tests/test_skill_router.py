"""Tests for SkillRouter and Synonym Expansion."""
import unittest
from pathlib import Path
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from registry.skill_router import SkillRouter

class TestSkillRouter(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp_dir.name)
        self.db_path = self.data_dir / "muse7.db"
        self.syn_path = Path(__file__).resolve().parent.parent / "registry" / "synonyms_id_en.json"
        self.router = SkillRouter(self.db_path, self.syn_path)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_routing_technical_queries(self):
        # Query 1: artifact diagnostics binary APK
        results1 = self.router.route("artifact diagnostics binary APK", top_k=5)
        self.assertGreater(len(results1), 0)
        skill_ids1 = [r["skill_id"] for r in results1]
        self.assertIn("artifact_diagnostics", skill_ids1)

        # Query 2: keamanan audit (Indonesian security)
        results2 = self.router.route("pemeriksaan keamanan dan kerentanan OWASP", top_k=5)
        self.assertGreater(len(results2), 0)
        skill_ids2 = [r["skill_id"] for r in results2]
        self.assertIn("owasp_security", skill_ids2)

        # Query 3: skripsi laporan akademik
        results3 = self.router.route("penyusunan skripsi laporan akademik", top_k=5)
        self.assertGreater(len(results3), 0)
        skill_ids3 = [r["skill_id"] for r in results3]
        self.assertIn("laporan_generator", skill_ids3)

if __name__ == "__main__":
    unittest.main()
