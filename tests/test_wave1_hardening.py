"""Comprehensive unit tests for Gelombang 1 Hardening."""
import unittest
import tempfile
import sqlite3
import subprocess
import sys
import os
import json
from pathlib import Path
from contextlib import closing

from core.db import connect_db, ensure_schema
from memory.ledger_fts5 import MemoryStore
from core.dead_ends import DeadEndTracker
from core.config import parse_simple_yaml, Muse7Config
from core.taint_guard import TaintGuard
from core.wave_coordinator import WaveCoordinator
from core.resource_governor import ResourceGovernor
from core.resource_reaper import ResourceReaper

class TestWave1Hardening(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_db_wal_and_schema_cache(self):
        db_path = self.tmp_path / "test.db"
        schema_path = self.tmp_path / "schema.sql"
        schema_path.write_text("CREATE TABLE IF NOT EXISTS memory_entries (entry_id TEXT PRIMARY KEY, category TEXT, content TEXT, metadata_json TEXT, timestamp REAL, expires_at REAL, status TEXT);", encoding="utf-8")

        ensure_schema(db_path, schema_path, schema_version=1)
        with closing(connect_db(db_path)) as conn:
            ver = conn.execute("PRAGMA user_version;").fetchone()[0]
            self.assertEqual(ver, 1)
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            self.assertEqual(mode.lower(), "wal")

        # Rerun to test cache hit
        ensure_schema(db_path, schema_path, schema_version=1)

    def test_memory_store_features(self):
        db_path = self.tmp_path / "mem.db"
        store = MemoryStore(db_path)

        # 1. Add entry
        eid = store.add_entry(category="tech", content="Python 3.12 architecture and SQLite WAL", ttl_hours=24.0)
        self.assertTrue(eid.startswith("mem_"))

        # 2. Search FTS5
        results = store.search("sqlite", limit=5)
        self.assertTrue(any(r["entry_id"] == eid for r in results))

        # 3. Session summary match
        with closing(store._connect()) as conn:
            conn.execute("INSERT OR REPLACE INTO session_summaries (session_id, summary_text, created_at) VALUES ('session_test_123', 'Important legacy memory about autonomous agents and coordination', 1000.0);")
            conn.commit()

        sum_results = store.search("autonomous agents", limit=5)
        self.assertTrue(any(r["entry_id"] == "session_test_123" for r in sum_results))

        # 4. Forget entry
        forgotten = store.forget_entry(eid)
        self.assertTrue(forgotten)
        self.assertEqual(store.search("sqlite", limit=5), [])

        # 5. Prune expired with hard delete & checkpoint
        store.add_entry(category="expired_cat", content="old stuff", ttl_hours=-1.0)
        pruned = store.prune_expired(hard_delete_older_than_hours=0.0)
        self.assertGreaterEqual(pruned, 1)

    def test_dead_ends_ttl_and_identical_loop(self):
        tracker = DeadEndTracker(self.tmp_path, threshold=3, ttl_hours=24.0)
        task_key = "test_task"

        # Record identical error 2x
        tracker.record_failure(task_key, "Connection timeout error")
        tracker.record_failure(task_key, "Connection timeout error")

        should_piv, reason = tracker.should_pivot(task_key)
        self.assertTrue(should_piv)

        # Test corrupt JSONL line resilience
        log_path = self.tmp_path / "dead_ends.jsonl"
        with open(log_path, "a", encoding="utf-8") as f:
            f.write("{corrupt json line\n")

        # Count should still work without crashing
        count, perm = tracker.count_failures(task_key)
        self.assertGreaterEqual(count, 2)

        # Reset task
        removed = tracker.reset_task(task_key)
        self.assertGreater(removed, 0)
        count_after, _ = tracker.count_failures(task_key)
        self.assertEqual(count_after, 0)

    def test_config_inline_comments(self):
        yaml_content = """
        server:
          host: localhost # inline comment
          port: 8080 # another comment
          debug: true
        """
        parsed = parse_simple_yaml(yaml_content)
        self.assertEqual(parsed["server"]["host"], "localhost")
        self.assertEqual(parsed["server"]["port"], 8080)
        self.assertTrue(parsed["server"]["debug"])

    def test_taint_guard_policies(self):
        tg = TaintGuard()

        # False positives allowed
        ok1, _ = tg.evaluate_command("rm -rf /tmp/build_cache")
        self.assertTrue(ok1)
        ok2, _ = tg.evaluate_command("cp .env.example .env")
        self.assertTrue(ok2)
        ok3, _ = tg.evaluate_command("python3 setup.env.sh")
        self.assertTrue(ok3)

        # Bypasses / forbidden blocked
        bad1, _ = tg.evaluate_command("rm -rf /")
        self.assertFalse(bad1)
        bad2, _ = tg.evaluate_command("rm -fr /")
        self.assertFalse(bad2)
        bad3, _ = tg.evaluate_command("swapoff -a")
        self.assertFalse(bad3)
        bad4, _ = tg.evaluate_command("dd  if=/dev/zero of=/dev/sda")
        self.assertFalse(bad4)
        bad5, _ = tg.evaluate_command("chmod 777 /")
        self.assertFalse(bad5)
        bad6, _ = tg.evaluate_command("cat .env")
        self.assertFalse(bad6)
        bad7, _ = tg.evaluate_command("cat .env /tmp/out")
        self.assertFalse(bad7)
        bad8, _ = tg.evaluate_command("cat .env # example")
        self.assertFalse(bad8)

    def test_wave_coordinator_features(self):
        limits = Muse7Config().get_resource_limits()
        gov = ResourceGovernor(limits)
        reaper = ResourceReaper(self.tmp_path)
        tg = TaintGuard()
        coord = WaveCoordinator(self.tmp_path, gov, reaper, tg, throttle_sleep_s=0.1)

        # Run successful command
        res = coord.run_worker([sys.executable, "-c", "print('hello wave')"])
        self.assertEqual(res.exit_code, 0)
        self.assertIn("hello wave", res.stdout)

        # bwrap fail-closed when bwrap missing and use_bwrap=True
        res_bwrap = coord.run_worker([sys.executable, "-c", "print('bwrap test')"], use_bwrap=True)
        if not shutil_which("bwrap"):
            self.assertEqual(res_bwrap.exit_code, -4)

    def test_cli_e2e_mem_and_dead_ends(self):
        ctl_path = Path(__file__).resolve().parent.parent / "cli" / "muse7_ctl.py"
        env = os.environ.copy()
        env["MUSE7_DATA_DIR"] = str(self.tmp_path)

        # 1. mem-add
        res_add = subprocess.run([sys.executable, str(ctl_path), "mem-add", "--content", "Test E2E memory content", "--category", "test", "--json"], capture_output=True, text=True, env=env)
        self.assertEqual(res_add.returncode, 0, f"mem-add failed: {res_add.stderr}")
        data_add = json.loads(res_add.stdout)
        self.assertEqual(data_add["status"], "ADDED")
        self.assertTrue(data_add["entry_id"].startswith("mem_"))

        # 2. mem-search
        res_search = subprocess.run([sys.executable, str(ctl_path), "mem-search", "E2E memory", "--json"], capture_output=True, text=True, env=env)
        self.assertEqual(res_search.returncode, 0, f"mem-search failed: {res_search.stderr}")
        data_search = json.loads(res_search.stdout)
        self.assertGreaterEqual(len(data_search), 1)
        self.assertIn("E2E memory", data_search[0]["content"])

        # 3. mem-forget
        res_forget = subprocess.run([sys.executable, str(ctl_path), "mem-forget", "--hard-delete-hours", "0.0", "--json"], capture_output=True, text=True, env=env)
        self.assertEqual(res_forget.returncode, 0, f"mem-forget failed: {res_forget.stderr}")
        data_forget = json.loads(res_forget.stdout)
        self.assertEqual(data_forget["status"], "PRUNED")

        # 4. dead-end-reset
        res_der = subprocess.run([sys.executable, str(ctl_path), "dead-end-reset", "--task-key", "test_task_123", "--json"], capture_output=True, text=True, env=env)
        self.assertEqual(res_der.returncode, 0, f"dead-end-reset failed: {res_der.stderr}")
        data_der = json.loads(res_der.stdout)
        self.assertEqual(data_der["status"], "RESET")
        self.assertEqual(data_der["task_key"], "test_task_123")

def shutil_which(name):
    import shutil
    return shutil.which(name)
