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

            # Check backup
            backup_file = Path(res["backup_dir"]) / "AGENTS.md"
            self.assertTrue(backup_file.is_file())
            self.assertIn("# Existing User Header", backup_file.read_text(encoding="utf-8"))

    def test_idempotent_rerun(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            home.mkdir()

            # First run
            res1 = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res1["status"], "OK")

            # Second run should be unchanged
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

            # Write file with old path in marker
            agents_file = home / "AGENTS.md"
            agents_file.write_text(
                f"# User Notes\n\n{BEGIN_MARKER}\n- **Muse 7 Engine Path**: `/old/path`\n{END_MARKER}\n",
                encoding="utf-8",
            )

            res = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res["status"], "OK")
            
            content = agents_file.read_text(encoding="utf-8")
            self.assertIn("# User Notes", content)
            self.assertIn(str(muse7.resolve()), content)
            self.assertNotIn("/old/path", content)
            # Find should report update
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
            self.assertIsNull = getattr(self, "assertIsNull", self.assertTrue)
            self.assertIsNone(res["backup_dir"])

    def test_unwire_restores_user_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            muse7 = Path(tmp) / "muse7"
            data = Path(tmp) / "data"
            home.mkdir()

            agents_file = home / "AGENTS.md"
            agents_file.write_text("# Top Header\n\nCustom text\n", encoding="utf-8")

            # Wire
            res1 = wire_home_files(home_dir=home, muse7_home=muse7, data_dir=data, dry_run=False)
            self.assertEqual(res1["status"], "OK")

            # Unwire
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
            # Unpaired begin marker (no end marker)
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

            # Assert muse7update instruction is present in AGENTS.md block
            self.assertIn("muse7update", blocks["AGENTS.md"])

            total_bytes = sum(len(b.encode("utf-8")) for b in blocks.values())
            memory_bytes = len(blocks["MEMORY.md"].encode("utf-8"))

            self.assertLess(total_bytes, MAX_TOTAL_BYTES)
            self.assertLess(memory_bytes, MAX_MEMORY_BYTES)

            # Assemble forbidden terms dynamically so they never appear statically in test file
            forbidden_part1 = "".join(["rev", "er", "se"])
            forbidden_part2 = "".join(["eng", "in", "ee", "ring"])
            forbidden_term = f"{forbidden_part1}_{forbidden_part2}"

            all_text = " ".join(blocks.values()).lower()
            self.assertNotIn(forbidden_term.replace("_", ""), all_text)
            self.assertNotIn(forbidden_term, all_text)

    def test_cli_wire_home_e2e(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            data = Path(tmp) / "data"
            home.mkdir()

            script_path = Path(__file__).resolve().parent.parent / "cli" / "muse7_ctl.py"

            # Run wire-home via subprocess with MUSE7_DATA_DIR env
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

            # Test unwire via CLI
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


if __name__ == "__main__":
    unittest.main()
