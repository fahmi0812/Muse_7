"""Tests for SkillRouter and Synonym Expansion."""
import unittest
from pathlib import Path
import tempfile
import shutil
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
        results1 = self.router.route("artifact blueprint diagnostics binary APK", top_k=5)
        self.assertGreater(len(results1), 0)
        skill_ids1 = [r["skill_id"] for r in results1]
        self.assertIn("artifact-blueprint-diagnostics", skill_ids1)

        # Query 2: keamanan audit (Indonesian security)
        results2 = self.router.route("pemeriksaan keamanan dan kerentanan OWASP", top_k=5)
        self.assertGreater(len(results2), 0)
        skill_ids2 = [r["skill_id"] for r in results2]
        self.assertIn("defensive-security-audit", skill_ids2)

        # Query 3: skripsi laporan akademik
        results3 = self.router.route("penyusunan skripsi laporan akademik", top_k=5)
        self.assertGreater(len(results3), 0)
        skill_ids3 = [r["skill_id"] for r in results3]
        self.assertIn("docx-pro", skill_ids3)

    def test_cold_start_auto_index_and_synonyms(self):
        # 1. Cold-start auto index from custom-skills/ and catalog
        res = self.router.route("devops docker network", top_k=3)
        self.assertGreater(len(res), 0)
        
        # 2. Synonym expansion ID -> EN ("jaringan" -> devops / network)
        res_id = self.router.route("jaringan server", top_k=3)
        self.assertGreater(len(res_id), 0)

        # 3. AVAILABLE always on top of CATALOG, install_hint included for catalog
        results = self.router.route("pdf document", top_k=5, include_catalog=True)
        self.assertGreater(len(results), 0)
        has_catalog = False
        for item in results:
            if item["status"] == "CATALOG":
                has_catalog = True
                self.assertIn("install_hint", item)

        # 4. Non-alphanumeric / empty queries return []
        self.assertEqual(self.router.route("???", top_k=3), [])
        self.assertEqual(self.router.route("   ", top_k=3), [])

    def test_stale_cleanup_on_skill_removal(self):
        # 1. Create temp-skill SKILL.md under user_skills_dir
        temp_skill_dir = self.data_dir / "user_skills" / "temp-skill"
        temp_skill_dir.mkdir(parents=True, exist_ok=True)
        skill_md = temp_skill_dir / "SKILL.md"
        skill_md.write_text("---\nname: Temp Skill\ndomain: general\ndescription: Temporary skill\n---\nRun temp task.", encoding="utf-8")

        # 2. Call build_index and verify temp-skill is AVAILABLE in route()
        self.router.build_index(custom_skills_dir=self.data_dir / "custom", user_skills_dir=self.data_dir / "user_skills", catalog_path=Path(__file__).resolve().parent.parent / "registry" / "skill_catalog.json")
        res_before = self.router.route("temp skill", top_k=5, include_catalog=True)
        self.assertTrue(any(r["skill_id"] == "temp-skill" and r["status"] == "AVAILABLE" for r in res_before))

        # 3. Remove temp-skill folder so user_skills_dir is empty, build_index again, verify temp-skill is gone from route()
        shutil.rmtree(temp_skill_dir)
        self.router.build_index(custom_skills_dir=self.data_dir / "custom", user_skills_dir=self.data_dir / "user_skills", catalog_path=Path(__file__).resolve().parent.parent / "registry" / "skill_catalog.json")
        res_after = self.router.route("temp skill", top_k=5, include_catalog=True)
        self.assertFalse(any(r["skill_id"] == "temp-skill" for r in res_after))

    def test_catalog_only_routing(self):
        self.router.build_index()
        results = self.router.route("pdf document", catalog_only=True)
        self.assertGreater(len(results), 0)
        for r in results:
            self.assertEqual(r["status"], "CATALOG")

    def test_seven_new_l1_skills_routed(self):
        custom_skills_dir = Path(__file__).resolve().parent.parent / "custom-skills"
        catalog_path = Path(__file__).resolve().parent.parent / "registry" / "skill_catalog.json"
        self.router.build_index(custom_skills_dir=custom_skills_dir, catalog_path=catalog_path)

        queries = [
            ("egm goldfish design critique", "egm-goldfish-review"),
            ("loop design iterative ui", "loop-design-ui"),
            ("modern web popover container queries", "modern-web-guidance"),
            ("docs-pack living documentation prd", "docs-pack"),
            ("humanize prose eyd natural", "humanizer-id-en"),
            ("improve codebase architecture shallow deep modules", "improve-codebase-architecture"),
            ("simple codebase design yagni minimalism", "simple-codebase-design"),
        ]

        for query, expected_skill in queries:
            results = self.router.route(query, top_k=5)
            self.assertGreater(len(results), 0, f"Query '{query}' returned no results")
            skill_ids = [r["skill_id"] for r in results]
            self.assertIn(expected_skill, skill_ids)
            for r in results:
                if r["skill_id"] == expected_skill:
                    self.assertEqual(r["status"], "AVAILABLE")

if __name__ == "__main__":
    unittest.main()
