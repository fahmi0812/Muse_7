"""End-to-End Tests for Muse 7 CLI and Hooks."""
import unittest
import subprocess
import os
import json
from pathlib import Path

class TestCliAndHooksE2E(unittest.TestCase):
    def setUp(self):
        self.muse7_root = Path(__file__).resolve().parent.parent
        self.ctl_path = self.muse7_root / "cli" / "muse7_ctl.py"
        self.hook_path = self.muse7_root / "hooks" / "mem_pressure_guard.sh"
        self.smoke_data_dir = self.muse7_root / "tests" / "smoke_data"
        self.env = os.environ.copy()
        self.env["MUSE7_DATA_DIR"] = str(self.smoke_data_dir)

    def tearDown(self):
        import shutil
        if self.smoke_data_dir.exists():
            shutil.rmtree(self.smoke_data_dir)

    def test_cli_init_and_status(self):
        # Init
        res_init = subprocess.run(["python3", str(self.ctl_path), "init"], env=self.env, capture_output=True, text=True)
        self.assertEqual(res_init.returncode, 0)

        # Status JSON
        res_st = subprocess.run(["python3", str(self.ctl_path), "status", "--json"], env=self.env, capture_output=True, text=True)
        data = json.loads(res_st.stdout)
        # Exit code encodes the governor decision: 0=ALLOW_PARALLEL,
        # 2=THROTTLE_WAIT/SERIAL_ONLY, 3=ABORT_PRESSURE (environment-dependent).
        expected_rc = {"ABORT_PRESSURE": 3, "THROTTLE_WAIT": 2, "SERIAL_ONLY": 0}.get(data["action"], 0)
        self.assertEqual(res_st.returncode, expected_rc)
        self.assertIn("self_rss_mib", data)
        self.assertLess(data["self_rss_mib"], 40.0)

    def test_cli_route(self):
        res_rt = subprocess.run(["python3", str(self.ctl_path), "route", "artifact blueprint diagnostics binary APK", "--top", "5", "--json"], env=self.env, capture_output=True, text=True)
        self.assertEqual(res_rt.returncode, 0)
        data = json.loads(res_rt.stdout)
        self.assertGreater(len(data), 0)
        self.assertEqual(data[0]["domain"], "artifact_diagnostics")

    def test_mem_pressure_guard_hook(self):
        res_hook = subprocess.run(["bash", str(self.hook_path)], env=self.env, capture_output=True, text=True)
        # Should exit 0 or 2 (healthy or throttle, never invalid)
        self.assertIn(res_hook.returncode, [0, 2])

    def test_config_budget_size(self):
        agents = (self.muse7_root / "AGENTS.md").read_bytes()
        identity = (self.muse7_root / "IDENTITY.md").read_bytes()
        autonomy = (self.muse7_root / "autonomy.yaml").read_bytes()
        total_size = len(agents) + len(identity) + len(autonomy)
        self.assertLess(total_size, 4096)

if __name__ == "__main__":
    unittest.main()
