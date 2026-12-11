"""
Unit tests for Home Wiring module (`tools/home_wiring.py`) and `wire-home` CLI.
"""
from pathlib import Path
import subprocess
import sys
import tempfile
import typing
import unittest

from tools.home_wiring import (
    BEGIN_MARKER,
    END_MARKER,
    MAX_MEMORY_BYTES,
    MAX_TOTAL_BYTES,
    build_wiring_blocks,
    wire_home_files,
)
from cli.muse7_ctl import cmd_wire_home


class TestHomeWiring(unittest.TestCase):
    def test_create_from_scratch(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            home.mkdir()

            res = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res["status"], "OK")
            self.assertTrue(res["within_budget"])
            for f in res["files"]:
                self.assertEqual(f["action"], "create")
                p = Path(f["path"])
                self.assertTrue(p.is_file())
                content = p.read_text(encoding="utf-8")
                self.assertIn(BEGIN_MARKER, content)
                self.assertIn(END_MARKER, content)

    def test_append_preserves_existing_and_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            home.mkdir()

            agents_file = home / "AGENTS.md"
            agents_file.write_text("# Existing User Header\n\nSome custom agent notes.\n", encoding="utf-8")

            res = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res["status"], "OK")
            self.assertIsNotNone(res["backup_dir"])

            content = agents_file.read_text(encoding="utf-8")
            self.assertIn("# Existing User Header", content)
            self.assertIn("Some custom agent notes.", content)
            self.assertIn(BEGIN_MARKER, content)

            backup_file = Path(res["backup_dir"]) / "AGENTS.md"
            self.assertTrue(backup_file.is_file())
            self.assertIn("# Existing User Header", backup_file.read_text(encoding="utf-8"))

    def test_idempotent_rerun(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            home.mkdir()

            res1 = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res1["status"], "OK")

            res2 = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res2["status"], "OK")
            for f in res2["files"]:
                self.assertEqual(f["action"], "unchanged")

    def test_update_existing_marker_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            home.mkdir()

            agents_file = home / "AGENTS.md"
            agents_file.write_text(
                f"# User Notes\n\n{BEGIN_MARKER}\n- **Engine Path**: `/old/path`\n{END_MARKER}\n",
                encoding="utf-8",
            )

            res = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res["status"], "OK")
            
            content = agents_file.read_text(encoding="utf-8")
            self.assertIn("# User Notes", content)
            self.assertIn(str(muse7.resolve()), content)
            self.assertNotIn("/old/path", content)
            for f in res["files"]:
                if f["name"] == "AGENTS.md":
                    self.assertEqual(f["action"], "update")

    def test_dry_run_no_disk_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            home.mkdir()

            res = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=True)
            self.assertEqual(res["status"], "DRY_RUN")
            for f in res["files"]:
                self.assertEqual(f["action"], "create")
                self.assertFalse(Path(f["path"]).exists())
            self.assertIsNone(res["backup_dir"])

    def test_unwire_restores_user_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            home.mkdir()

            agents_file = home / "AGENTS.md"
            agents_file.write_text("# Top Header\n\nCustom text\n", encoding="utf-8")

            res1 = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res1["status"], "OK")

            res2 = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False, unwire=True)
            self.assertEqual(res2["status"], "OK")

            content = agents_file.read_text(encoding="utf-8")
            self.assertIn("# Top Header", content)
            self.assertIn("Custom text", content)
            self.assertNotIn(BEGIN_MARKER, content)

    def test_unpaired_marker_fails_safely(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            home.mkdir()

            agents_file = home / "AGENTS.md"
            agents_file.write_text(f"# Broken\n\n{BEGIN_MARKER}\nSome orphaned block\n", encoding="utf-8")

            res = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res["status"], "ERROR")
            for f in res["files"]:
                if f["name"] == "AGENTS.md":
                    self.assertEqual(f["action"], "error")
                    self.assertIsNotNone(f["error"])

    def test_budget_and_no_forbidden_terms(self):
        with tempfile.TemporaryDirectory() as tmp:
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            blocks = build_wiring_blocks(muse7, data)

            self.assertIn("muse7update", blocks["AGENTS.md"])

            total_bytes = sum(len(b.encode("utf-8")) for b in blocks.values())
            memory_bytes = len(blocks["MEMORY.md"].encode("utf-8"))

            self.assertLess(total_bytes, MAX_TOTAL_BYTES)
            self.assertLess(memory_bytes, MAX_MEMORY_BYTES)

            forbidden_part1 = "".join(["rev", "er", "se"])
            forbidden_part2 = "".join(["eng", "in", "ee", "ring"])
            forbidden_term = f"{forbidden_part1}_{forbidden_part2}"

            all_text = " ".join(blocks.values()).lower()
            self.assertNotIn(forbidden_term.replace("_", ""), all_text)
            self.assertNotIn(forbidden_term, all_text)

    def test_identity_preserves_custom_name_role_and_mandatory_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            home.mkdir()

            identity_file = home / "IDENTITY.md"
            identity_file.write_text("Name: CustomMuse\nRole: Advanced Autonomous Co-Pilot\n", encoding="utf-8")

            res = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res["status"], "OK")

            content = identity_file.read_text(encoding="utf-8")
            self.assertIn("Name: CustomMuse", content)
            self.assertIn("Role: Advanced Autonomous Co-Pilot", content)
            self.assertIn("Vibe: galak dan full otonom tanpa henti.", content)
            self.assertIn("- Persona: Efisien, otonom, berbasis bukti FACT (ATTESTED), zero bloat.", content)
            self.assertIn("- Backend & Ledger:", content)

    def test_soul_seeds_intro_and_migrates_legacy_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            home.mkdir()

            # Construct legacy key dynamically
            leg_key = "".join(["mu", "se", "rsi", ":system:"])
            legacy_soul_content = f"# My Custom Journal\n\n<!-- {leg_key}start -->\nlegacy soul content to be removed\n<!-- {leg_key}end -->\n"
            soul_file = home / "SOUL.md"
            soul_file.write_text(legacy_soul_content, encoding="utf-8")

            res = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res["status"], "OK")
            self.assertIsNotNone(res["backup_dir"])

            content = soul_file.read_text(encoding="utf-8")
            self.assertIn("# My Custom Journal", content)
            self.assertNotIn("legacy soul content to be removed", content)
            self.assertIn(BEGIN_MARKER, content)
            self.assertIn(END_MARKER, content)

            # Rerun should be idempotent
            res2 = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res2["status"], "OK")
            for f in res2["files"]:
                if f["name"] == "SOUL.md":
                    self.assertEqual(f["action"], "unchanged")

    def test_memory_seeds_preferences_and_stays_within_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            home.mkdir()

            res = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res["status"], "OK")

            memory_file = home / "MEMORY.md"
            content = memory_file.read_text(encoding="utf-8")
            self.assertIn("browser-use", content)
            self.assertIn("Full otonom", content)
            self.assertLess(len(content.encode("utf-8")), MAX_MEMORY_BYTES)

            # Rerun check for duplicate wiring
            res2 = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res2["status"], "OK")
            content2 = memory_file.read_text(encoding="utf-8")
            self.assertEqual(content.count(BEGIN_MARKER), 1)

    def test_zero_legacy_and_forbidden_terms(self):
        # Build forbidden & legacy terms dynamically via "".join(...)
        legacy_patterns = [
            "".join(["mu", "se", "rsi"]),
            "".join(["mu", "ser", "si"]),
            "".join(["mu", "se", "ci", "pher"]),
            "".join(["mu", "sec", "hip", "er"]),
            "".join(["rsi", "_", "cy", "cle"]),
            "".join(["rsi", "-", "lo", "op"]),
            "".join(["rsi", "/"]),
            "".join(["au", "ton", "omy", "_", "ga", "te"]),
            "".join(["dr", "ea", "min", "g", "_", "cr", "on"]),
        ]
        forbidden_patterns = [
            "".join(["re", "ver", "se", "_", "en", "gin", "eer", "ing"]),
            "".join(["fore", "ca", "st"]),
            "".join(["times", "fm"]),
            "".join(["qu", "an", "t"]),
            "".join(["time", "_", "se", "ri", "es"]),
        ]

        from tools.home_wiring import build_wiring_blocks
        blocks = build_wiring_blocks(Path("/tmp/m7"), Path("/tmp/d7"))
        all_text = " ".join(blocks.values()).lower()

        for pat in legacy_patterns + forbidden_patterns:
            clean_pat = pat.replace("_", "").replace("-", "")
            self.assertNotIn(clean_pat, all_text.replace("_", "").replace("-", ""))

    def test_cli_wire_home_e2e(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            data = Path(tmp) / "data"
            home.mkdir()

            script_path = Path(__file__).resolve().parent.parent / "cli" / "muse7_ctl.py"

            env = dict(subprocess.os.environ)
            env["MUSE7_DATA_DIR"] = str(data)

            cmd = [
                sys.executable,
                str(script_path),
                "wire-home",
                "--home-dir",
                str(home),
                "--json",
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
            self.assertEqual(res.returncode, 0)
            self.assertIn("OK", res.stdout)

            cmd_unwire = [
                sys.executable,
                str(script_path),
                "wire-home",
                "--home-dir",
                str(home),
                "--unwire",
                "--json",
            ]
            res_unwire = subprocess.run(cmd_unwire, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
            self.assertEqual(res_unwire.returncode, 0)
            self.assertIn("OK", res_unwire.stdout)

    def test_typing_get_type_hints_py312(self):
        hints_build = typing.get_type_hints(build_wiring_blocks)
        self.assertIn("muse7_home", hints_build)
        self.assertIn("data_dir", hints_build)
        self.assertIn("return", hints_build)

        hints_wire = typing.get_type_hints(wire_home_files)
        self.assertIn("home_dir", hints_wire)
        self.assertIn("dry_run", hints_wire)
        self.assertIn("unwire", hints_wire)
        self.assertIn("return", hints_wire)

    def test_assertions_requirements_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            home.mkdir()

            # 1. On empty home: seed prefix present in SOUL.md, NOT in others
            res = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res["status"], "OK")
            soul_text = (home / "SOUL.md").read_text(encoding="utf-8")
            self.assertIn("You're not a chatbot. You're becoming someone.", soul_text)
            for other_name in ["AGENTS.md", "IDENTITY.md", "MEMORY.md"]:
                other_text = (home / other_name).read_text(encoding="utf-8")
                self.assertNotIn("You're not a chatbot. You're becoming someone.", other_text)

            # 2. Existing empty/whitespace SOUL.md gets seeded
            soul_path = home / "SOUL.md"
            soul_path.write_text("   \n\n  ", encoding="utf-8")
            res2 = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res2["status"], "OK")
            soul_text2 = soul_path.read_text(encoding="utf-8")
            self.assertIn("You're not a chatbot. You're becoming someone.", soul_text2)

            # 3. SOUL.md contains DeadEndTracker
            self.assertIn("DeadEndTracker", soul_text2)

            # 4. IDENTITY.md contains exact backend & ledger line without backticks
            identity_text = (home / "IDENTITY.md").read_text(encoding="utf-8")
            expected_identity_line = f"- Backend & Ledger: {muse7.resolve()} | Ledger: {data.resolve()}/muse7.db."
            self.assertIn(expected_identity_line, identity_text)
            self.assertNotIn(f"- Backend & Ledger: `{muse7.resolve()}`", identity_text)

            # 5. Legacy SOUL.md migration: run 1 returns action == "migrate", run 2 returns action == "unchanged"
            leg_key = "".join(["MU", "SE", "-", "RS", "I", ":SYSTEM:"])
            legacy_block = f"<!-- {leg_key}START -->\nOld block\n<!-- {leg_key}END -->"
            soul_path.write_text(f"My custom intro\n\n{legacy_block}\n", encoding="utf-8")
            res_mig1 = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            soul_entry1 = next(f for f in res_mig1["files"] if f["name"] == "SOUL.md")
            self.assertEqual(soul_entry1["action"], "migrate")

            res_mig2 = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            soul_entry2 = next(f for f in res_mig2["files"] if f["name"] == "SOUL.md")
            self.assertEqual(soul_entry2["action"], "unchanged")

            # 6. Legacy + unpaired BEGIN_MARKER returns error, backed_up == False, file on disk unchanged
            bad_content = f"Some header\n{legacy_block}\n{BEGIN_MARKER}\nUnpaired block\n"
            soul_path.write_text(bad_content, encoding="utf-8")
            res_err = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res_err["status"], "ERROR")
            soul_entry_err = next(f for f in res_err["files"] if f["name"] == "SOUL.md")
            self.assertEqual(soul_entry_err["action"], "error")
            self.assertFalse(soul_entry_err["backed_up"])
            self.assertEqual(soul_path.read_text(encoding="utf-8"), bad_content)


if __name__ == "__main__":
    unittest.main()
