"""Tests for TaintGuard."""
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.taint_guard import TaintGuard

class TestTaintGuard(unittest.TestCase):
    def test_scrub_secrets(self):
        tg = TaintGuard()
        raw = "My OpenAI key is sk-proj-1234567890abcdefghijklmnopqrstuvwxyz and GitHub pat is ghp_abcdefghijklmnopqrstuvwxyz0123456789."
        scrubbed = tg.scrub_secrets(raw)
        self.assertNotIn("sk-proj", scrubbed)
        self.assertNotIn("ghp_", scrubbed)
        self.assertIn("[REDACTED:OPENAI_KEY]", scrubbed)
        self.assertIn("[REDACTED:GITHUB_PAT]", scrubbed)

    def test_evaluate_command_policy(self):
        tg = TaintGuard()
        ok, _ = tg.evaluate_command("python3 -m unittest")
        self.assertTrue(ok)

        ok, msg = tg.evaluate_command("swapoff -a")
        self.assertFalse(ok)
        self.assertIn("denied pattern", msg)

        ok, msg = tg.evaluate_command("cat .env")
        self.assertFalse(ok)
        self.assertIn("protected path", msg)

if __name__ == "__main__":
    unittest.main()
