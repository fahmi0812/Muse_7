"""Tests for Security Scanner and Deterministic Diff Hygiene (`analyze_diff_text`, `scan_git_diff`, `verify --diff`)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.security_scanner import analyze_diff_text, scan_git_diff


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Muse Tester")
    _git(repo, "config", "user.email", "tester@muse7.local")


class TestDiffHygieneScanner(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.repo_root = Path(__file__).resolve().parent.parent
        self.ctl_path = self.repo_root / "cli" / "muse7_ctl.py"

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_analyze_diff_hunk_headers_and_plus_lines_metrics(self) -> None:
        diff_text = "\n".join([
            "diff --git a/app.py b/app.py",
            "index 1111111..2222222 100644",
            "--- a/app.py",
            "+++ b/app.py",
            "@@ -1,3 +1,4 @@",
            " def calc(x: int) -> int:",
            "-    return x + 1",
            "+    # +++ separator line",
            "+    ++++",
            "+    return x + 2",
        ])
        res = analyze_diff_text(diff_text)
        self.assertEqual(res["files_changed"], 1)
        self.assertEqual(res["lines_added"], 3)
        self.assertEqual(res["lines_deleted"], 1)
        self.assertEqual(res["net_delta"], 2)
        self.assertEqual(res["findings"], [])

    def test_analyze_diff_detects_all_suppressions_across_languages(self) -> None:
        # Construct suppression markers dynamically so this test file stays hygiene-clean.
        py_noqa = "".join(["#", " no", "qa"])
        py_type_ig = "".join(["#", " type", ": ig", "nore"])
        py_lint_dis = "".join(["#", " py", "lint: dis", "able=unused-argument"])
        ts_ig = "".join(["// @ts-", "ig", "nore"])
        ts_exp = "".join(["// @ts-", "expect-", "error"])
        es_dis = "".join(["// es", "lint-dis", "able-next-line"])
        rs_allow = "".join(["#[", "al", "low(dead_code)]"])
        go_nolint = "".join(["// ", "no", "lint"])

        diff_text = "\n".join([
            "diff --git a/mod.py b/mod.py",
            "--- a/mod.py",
            "+++ b/mod.py",
            "@@ -1,1 +1,4 @@",
            " x = 1",
            f"+a = 1  {py_noqa}",
            f"+b: int = 's'  {py_type_ig}",
            f"+{py_lint_dis}",
            "diff --git a/web.ts b/web.ts",
            "--- a/web.ts",
            "+++ b/web.ts",
            "@@ -1,1 +1,4 @@",
            " export const v = 1;",
            f"+{ts_ig}",
            f"+{ts_exp}",
            f"+{es_dis}",
            "diff --git a/lib.rs b/lib.rs",
            "--- a/lib.rs",
            "+++ b/lib.rs",
            "@@ -1,1 +1,2 @@",
            " fn ok() {}",
            f"+{rs_allow}",
            "diff --git a/main.go b/main.go",
            "--- a/main.go",
            "+++ b/main.go",
            "@@ -1,1 +1,2 @@",
            " package main",
            f"+var z = 1 {go_nolint}",
        ])
        res = analyze_diff_text(diff_text)
        self.assertEqual(res["files_changed"], 4)
        self.assertEqual(res["lines_added"], 8)
        self.assertEqual(res["lines_deleted"], 0)
        self.assertEqual(res["net_delta"], 8)
        self.assertEqual(len(res["findings"]), 8)
        self.assertTrue(all(f["category"] == "diff_suppression" for f in res["findings"]))

    def test_analyze_diff_detects_swallowed_exceptions_variants(self) -> None:
        exc_kw = "".join(["exc", "ept"])
        pass_kw = "".join(["pa", "ss"])
        catch_kw = "".join(["cat", "ch"])

        diff_text = "\n".join([
            "diff --git a/handlers.py b/handlers.py",
            "--- a/handlers.py",
            "+++ b/handlers.py",
            "@@ -1,3 +1,8 @@",
            " def run() -> None:",
            f"+    {exc_kw} ValueError: {pass_kw}",
            f"+    {exc_kw}: ...",
            f"+    {exc_kw} RuntimeError:",
            f"+        {pass_kw}",
            "     try_something()",
            f"+    {exc_kw} KeyError:",
            f"         {pass_kw}",
            "diff --git a/client.ts b/client.ts",
            "--- a/client.ts",
            "+++ b/client.ts",
            "@@ -1,1 +1,4 @@",
            " try { work(); }",
            f"+{catch_kw} (err) {{}}",
            f"+{catch_kw} (err) {{",
            "+}",
        ])
        res = analyze_diff_text(diff_text)
        swallowed = [f for f in res["findings"] if f["category"] == "swallowed_exception"]
        self.assertEqual(len(swallowed), 6)

    def test_analyze_diff_ignores_markdown_files_for_code_patterns(self) -> None:
        py_noqa = "".join(["#", " no", "qa"])
        exc_kw = "".join(["exc", "ept"])
        pass_kw = "".join(["pa", "ss"])
        diff_text = "\n".join([
            "diff --git a/README.md b/README.md",
            "--- a/README.md",
            "+++ b/README.md",
            "@@ -1,1 +1,3 @@",
            " # Docs",
            f"+Example {py_noqa}",
            f"+{exc_kw} Exception: {pass_kw}",
        ])
        res = analyze_diff_text(diff_text)
        self.assertEqual(res["files_changed"], 1)
        self.assertEqual(res["lines_added"], 2)
        self.assertEqual(res["findings"], [])

    def _run_verify_diff(self, cwd: Path, extra_args: List[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["python3", str(self.ctl_path), "verify", *extra_args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
        )

    def test_cli_verify_diff_e2e_modes_and_fail_closed(self) -> None:
        repo = self.root / "repo"
        _init_git_repo(repo)
        app_py = repo / "app.py"
        app_py.write_text("def ok() -> int:\n    return 1\n", encoding="utf-8")
        _git(repo, "add", "app.py")
        _git(repo, "commit", "-m", "init")

        # 1. Clean repo -> exit 0
        res_clean = self._run_verify_diff(repo, ["--diff", "--strict", "--json"])
        self.assertEqual(res_clean.returncode, 0)
        data_clean: Dict[str, object] = json.loads(res_clean.stdout)
        self.assertEqual(data_clean["status"], "CLEAN")
        self.assertEqual(data_clean["findings"], [])

        # 2. Dirty working tree -> exit 1
        noqa_tok = "".join(["#", " no", "qa"])
        app_py.write_text(f"def ok() -> int:\n    return 1  {noqa_tok}\n", encoding="utf-8")
        res_dirty = self._run_verify_diff(repo, ["--diff", "--strict", "--json"])
        self.assertEqual(res_dirty.returncode, 1)
        data_dirty = json.loads(res_dirty.stdout)
        self.assertEqual(data_dirty["status"], "WARN")
        self.assertGreater(len(data_dirty["findings"]), 0)

        # Restore tracked file and test untracked dirty file -> exit 1
        _git(repo, "checkout", "--", "app.py")
        untracked_py = repo / "scratch.py"
        exc_kw = "".join(["exc", "ept"])
        pass_kw = "".join(["pa", "ss"])
        untracked_py.write_text(
            f"try:\n    x = 1\n{exc_kw} Exception: {pass_kw}\n",
            encoding="utf-8",
        )
        res_untracked = self._run_verify_diff(repo, ["--diff", "--strict", "--json"])
        self.assertEqual(res_untracked.returncode, 1)
        data_untracked = json.loads(res_untracked.stdout)
        self.assertEqual(data_untracked["status"], "WARN")
        self.assertGreaterEqual(data_untracked["untracked_scanned"], 1)
        self.assertGreater(len(data_untracked["findings"]), 0)
        untracked_py.unlink()

        # 3. --base main on committed feature branch -> exit 1
        _git(repo, "checkout", "-b", "muse7/test_branch")
        branch_py = repo / "branch_mod.py"
        type_ig = "".join(["#", " type", ": ig", "nore"])
        branch_py.write_text(f"val: int = 'bad'  {type_ig}\n", encoding="utf-8")
        _git(repo, "add", "branch_mod.py")
        _git(repo, "commit", "-m", "branch change")
        res_base = self._run_verify_diff(repo, ["--diff", "--base", "main", "--strict", "--json"])
        self.assertEqual(res_base.returncode, 1)
        data_base = json.loads(res_base.stdout)
        self.assertEqual(data_base["mode"], "base:main")
        self.assertEqual(data_base["status"], "WARN")
        self.assertGreater(len(data_base["findings"]), 0)

        # 4. Non-git directory fail-closed -> exit 1
        non_git = self.root / "plain_dir"
        non_git.mkdir()
        res_nongit = self._run_verify_diff(non_git, ["--diff", "--strict", "--json"])
        self.assertEqual(res_nongit.returncode, 1)
        data_nongit = json.loads(res_nongit.stdout)
        self.assertEqual(data_nongit["status"], "ERROR")

        # 5. --staged mode -> exit 0 without --strict, mode == staged, and finds staged issues
        staged_py = repo / "staged_mod.py"
        staged_py.write_text(f"v = 1  {noqa_tok}\n", encoding="utf-8")
        _git(repo, "add", "staged_mod.py")
        res_staged = self._run_verify_diff(repo, ["--diff", "--staged", "--json"])
        self.assertEqual(res_staged.returncode, 0)
        data_staged = json.loads(res_staged.stdout)
        self.assertEqual(data_staged["mode"], "staged")
        self.assertEqual(data_staged["status"], "WARN")
        self.assertGreater(len(data_staged["findings"]), 0)
        _git(repo, "reset", "HEAD", "staged_mod.py")
        staged_py.unlink()

        # 6. Invalid CLI flag combinations -> exit 2
        for bad_args in [
            ["--diff", "--evidence-id", "ev_1"],
            ["--diff", "--staged", "--base", "main"],
            ["--strict"],
            ["--diff", "--base", ""],
            ["--diff", "--base", "   "],
        ]:
            res_bad = self._run_verify_diff(repo, bad_args)
            self.assertEqual(res_bad.returncode, 2, f"Expected exit 2 for {bad_args}")

        # Direct unit check of scan_git_diff on non-git dir
        direct_err = scan_git_diff(non_git)
        self.assertEqual(direct_err["status"], "ERROR")


if __name__ == "__main__":
    unittest.main()
