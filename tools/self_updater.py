"""
Self-Updater Module for Muse 7.
Manages command shims, adaptation packets, self-update workflow, git pull, stashing, post-update tests, and rollbacks.
"""

from datetime import datetime
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.taint_guard import TaintGuard
from core.dead_ends import DeadEndTracker
from tools.home_wiring import wire_home_files


def install_command_shim(
    muse7_home: Path,
    home_dir: Optional[Path] = None,
    dry_run: bool = False,
    install_global: Optional[bool] = None,
    uninstall: bool = False,
) -> Dict[str, Any]:
    """Installs or uninstalls `muse7update` command shim locally and optionally globally."""
    resolved_home = Path(home_dir).resolve() if home_dir else Path.home().resolve()
    resolved_muse = Path(muse7_home).resolve()
    source_script = resolved_muse / "scripts" / "muse7update"

    if not source_script.is_file():
        return {
            "status": "SKIPPED",
            "reason": f"Source script {source_script} does not exist",
            "local_shim": None,
            "global_shim": None,
        }

    local_bin = resolved_home / ".local" / "bin"
    local_shim = local_bin / "muse7update"
    global_shim = Path("/usr/local/bin/muse7update")

    actions_performed: List[str] = []
    errors: List[str] = []

    # 1. Local shim
    if uninstall:
        if local_shim.is_symlink() or local_shim.is_file():
            try:
                if not dry_run:
                    local_shim.unlink()
                actions_performed.append("removed_local_shim")
            except Exception as e:
                errors.append(f"Failed to remove local shim: {e}")
    else:
        if not dry_run:
            local_bin.mkdir(parents=True, exist_ok=True)
            if local_shim.is_symlink() or local_shim.is_file():
                local_shim.unlink()
            try:
                local_shim.symlink_to(source_script)
                actions_performed.append("symlinked_local_shim")
            except Exception:
                # Fallback wrapper script POSIX
                wrapper_content = f"""#!/usr/bin/env bash
exec "{source_script}" "$@"
"""
                local_shim.write_text(wrapper_content, encoding="utf-8")
                local_shim.chmod(0o755)
                actions_performed.append("wrote_wrapper_local_shim")

    # 2. Global shim (/usr/local/bin/muse7update)
    should_install_global = False
    if install_global is True:
        should_install_global = True
    elif install_global is None and not uninstall:
        no_global_env = os.environ.get("MUSE7_NO_GLOBAL_SHIM") != "1"
        is_default_home = resolved_home == Path.home().resolve()
        is_writable = os.access(global_shim.parent, os.W_OK) if global_shim.parent.exists() else False
        if not is_writable and not global_shim.parent.exists():
            try:
                global_shim.parent.mkdir(parents=True, exist_ok=True)
                is_writable = os.access(global_shim.parent, os.W_OK)
            except Exception:
                is_writable = False
        should_install_global = is_default_home and no_global_env and is_writable

    if uninstall:
        if global_shim.is_symlink() or global_shim.is_file():
            # Only remove if it points to Muse 7 or is a Muse shim
            is_muse_shim = False
            try:
                if global_shim.is_symlink():
                    target = os.readlink(global_shim)
                    if "Muse_7" in target or "Muse 7" in target or str(resolved_muse) in target:
                        is_muse_shim = True
                else:
                    content = global_shim.read_text(encoding="utf-8", errors="ignore")
                    if str(resolved_muse) in content or "muse7update" in content:
                        is_muse_shim = True
            except Exception:
                pass
            if is_muse_shim:
                try:
                    if not dry_run:
                        global_shim.unlink()
                    actions_performed.append("removed_global_shim")
                except Exception as e:
                    errors.append(f"Failed to remove global shim: {e}")
    elif should_install_global:
        # Never overwrite non-Muse existing binaries
        can_install_global = True
        if global_shim.exists() and not global_shim.is_symlink():
            try:
                content = global_shim.read_text(encoding="utf-8", errors="ignore")
                if "muse7" not in content.lower():
                    can_install_global = False
            except Exception:
                can_install_global = False
        elif global_shim.is_symlink():
            try:
                target = os.readlink(global_shim)
                if "Muse" not in target and "muse7" not in target:
                    can_install_global = False
            except Exception:
                pass

        if can_install_global:
            try:
                if not dry_run:
                    if global_shim.is_symlink() or global_shim.is_file():
                        global_shim.unlink()
                    try:
                        global_shim.symlink_to(source_script)
                        actions_performed.append("symlinked_global_shim")
                    except Exception:
                        wrapper_content = f"""#!/usr/bin/env bash
exec "{source_script}" "$@"
"""
                        global_shim.write_text(wrapper_content, encoding="utf-8")
                        global_shim.chmod(0o755)
                        actions_performed.append("wrote_wrapper_global_shim")
            except Exception as e:
                errors.append(f"Failed to install global shim: {e}")

    status = "ERROR" if errors else ("DRY_RUN" if dry_run else "OK")
    return {
        "status": status,
        "actions": actions_performed,
        "local_shim": str(local_shim),
        "global_shim": str(global_shim) if global_shim.parent.exists() else None,
        "errors": errors,
    }


def build_adaptation_packet(
    muse7_home: Path,
    data_dir: Path,
    stage: str,
    error_summary: str,
    command_results: Optional[List[Dict[str, Any]]] = None,
    git_info: Optional[Dict[str, Any]] = None,
    prev_commit: Optional[str] = None,
    target_commit: Optional[str] = None,
    max_attempts: int = 3,
) -> Dict[str, Any]:
    """Builds and stores a structured adaptation packet with taint scrubbing and dead-end tracking."""
    guard = TaintGuard()
    scrubbed_summary = guard.scrub_secrets(error_summary)

    tracker = DeadEndTracker(data_dir, threshold=max_attempts)
    task_key = f"self_update:{target_commit or stage}"
    tracker.record_failure(task_key, scrubbed_summary, permanent=False)
    attempt_count, is_perm = tracker.count_failures(task_key)
    should_pivot, pivot_reason = tracker.should_pivot(task_key)

    failed_checks_text = ""
    if command_results:
        raw_checks = json.dumps(command_results, indent=2)
        failed_checks_text = guard.scrub_secrets(raw_checks)
        if len(failed_checks_text) > 2000:
            failed_checks_text = failed_checks_text[-2000:]

    env_info = {
        "python_version": sys.version,
        "platform": sys.platform,
        "cwd": str(Path.cwd()),
    }

    invariant_rules = [
        "100% Python 3.12+ stdlib + SQLite + POSIX Bash (0 external deps)",
        "Eksplisit from typing import ... tanpa __future__ annotations",
        "0 kata terlarang di seluruh repo",
        "cli/__init__.py TIDAK BOLEH diberi chmod +x",
    ]

    recommended_actions = [
        "Review last_adaptation_packet.json and dead_ends.jsonl",
        "Run `python3 cli/muse7_ctl.py doctor --fix --json`",
        "Execute rollback if repeated adaptation failures occur: `python3 cli/muse7_ctl.py update --rollback`",
    ]

    packet = {
        "packet_version": "1.0",
        "stage": stage,
        "prev_commit": prev_commit,
        "target_commit": target_commit,
        "error_summary": scrubbed_summary,
        "git_status": git_info or {},
        "failed_checks": failed_checks_text,
        "environment": env_info,
        "attempt_count": attempt_count,
        "max_attempts": max_attempts,
        "pivot_to_rollback": should_pivot,
        "pivot_reason": pivot_reason,
        "invariant_rules": invariant_rules,
        "recommended_actions": recommended_actions,
        "timestamp": datetime.now().isoformat(),
    }

    data_dir_path = Path(data_dir)
    data_dir_path.mkdir(parents=True, exist_ok=True)
    packet_path = data_dir_path / "last_adaptation_packet.json"
    try:
        packet_path.write_text(json.dumps(packet, indent=2), encoding="utf-8")
    except Exception:
        pass

    return packet


def _run_git_cmd(args: List[str], cwd: Path, timeout: int = 30) -> Tuple[int, str, str]:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        res = subprocess.run(
            ["git"] + args,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            env=env,
        )
        return res.returncode, res.stdout.strip(), res.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", "Git command timed out"
    except Exception as e:
        return 1, "", str(e)


def _refresh_permissions(muse7_home: Path) -> None:
    for root, dirs, files in os.walk(muse7_home):
        root_path = Path(root)
        if ".git" in root_path.parts:
            continue
        for f in files:
            f_path = root_path / f
            rel = f_path.relative_to(muse7_home)
            # Check executable targets: hooks/*.sh, scripts/*.sh, scripts/muse7update, cli/*.py EXCEPT cli/__init__.py
            is_exec = False
            parts = rel.parts
            if parts and parts[0] == "cli" and f == "__init__.py":
                is_exec = False
            elif (parts and parts[0] in ("hooks", "scripts")) or (parts and parts[0] == "cli" and f.endswith(".py")):
                is_exec = True

            try:
                mode = f_path.stat().st_mode
                if is_exec:
                    os.chmod(f_path, mode | 0o111)
                else:
                    # Clear execute bits if accidentally set, except keep non-cli scripts if needed, but per spec cli/__init__.py must not have +x
                    if parts and parts[0] == "cli" and f == "__init__.py":
                        os.chmod(f_path, mode & ~0o111)
            except Exception:
                pass


def run_self_update(
    muse7_home: Optional[Path] = None,
    data_dir: Optional[Path] = None,
    home_dir: Optional[Path] = None,
    remote: str = "origin",
    branch: str = "main",
    check_only: bool = False,
    dry_run: bool = False,
    no_wire: bool = False,
    no_tests: bool = False,
    install_shim: bool = True,
) -> Dict[str, Any]:
    """Executes the complete self-update workflow for Muse 7."""
    resolved_muse = (
        Path(muse7_home).resolve()
        if muse7_home
        else Path(os.environ.get("MUSE7_HOME", Path(__file__).resolve().parent.parent))
    )
    resolved_home = Path(home_dir).resolve() if home_dir else Path.home().resolve()
    resolved_data = (
        Path(data_dir).resolve()
        if data_dir
        else Path(os.environ.get("MUSE7_DATA_DIR", resolved_home / ".muse7"))
    )
    resolved_data.mkdir(parents=True, exist_ok=True)

    # Validate remote & branch (reject leading dash)
    if remote.startswith("-") or branch.startswith("-"):
        return {
            "status": "ERROR",
            "exit_code": 1,
            "error": "Invalid remote or branch name starting with dash",
        }

    # Verify git repo
    code, stdout, stderr = _run_git_cmd(["rev-parse", "--is-inside-work-tree"], resolved_muse)
    if code != 0 or stdout != "true":
        return {
            "status": "ERROR",
            "exit_code": 1,
            "error": f"Not a valid git repository at {resolved_muse}: {stderr}",
        }

    # Get prev_commit
    code, prev_commit, _ = _run_git_cmd(["rev-parse", "HEAD"], resolved_muse)
    if code != 0:
        prev_commit = "unknown"

    # Get working tree status
    code, status_out, _ = _run_git_cmd(["status", "--porcelain"], resolved_muse)
    dirty = bool(status_out.strip())

    # Fetch remote
    code, _, fetch_err = _run_git_cmd(["fetch", "--quiet", remote, branch], resolved_muse, timeout=45)
    if code != 0:
        packet = build_adaptation_packet(
            resolved_muse, resolved_data, "git_fetch", f"Git fetch failed: {fetch_err}",
            prev_commit=prev_commit, target_commit=branch
        )
        return {
            "status": "NEEDS_ADAPTATION",
            "exit_code": 4,
            "error": f"Git fetch failed: {fetch_err}",
            "adaptation_packet": packet,
        }

    # Get remote commit
    code, remote_commit, _ = _run_git_cmd(["rev-parse", f"{remote}/{branch}"], resolved_muse)
    if code != 0:
        remote_commit = branch

    if check_only:
        up_to_date = (prev_commit == remote_commit)
        return {
            "status": "UP_TO_DATE" if up_to_date else "UPDATE_AVAILABLE",
            "exit_code": 0,
            "prev_commit": prev_commit,
            "remote_commit": remote_commit,
            "remote": remote,
            "branch": branch,
        }

    stashed = False
    stash_msg = f"muse7update-auto-stash-{datetime.now().strftime('%Y%m%d_%H%M%S')}"

    if prev_commit == remote_commit:
        if dry_run:
            return {
                "status": "DRY_RUN",
                "exit_code": 0,
                "message": "Already up to date. Dry-run previewing wiring and shim.",
                "prev_commit": prev_commit,
                "remote_commit": remote_commit,
            }
        # Refresh permissions & wire/shim without touching last_update_state.json
        _refresh_permissions(resolved_muse)
        try:
            init_env = dict(os.environ)
            init_env["MUSE7_HOME"] = str(resolved_muse)
            init_env["MUSE7_DATA_DIR"] = str(resolved_data)
            subprocess.run(
                [sys.executable, str(resolved_muse / "cli" / "muse7_ctl.py"), "init", "--json"],
                cwd=str(resolved_muse),
                env=init_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
                check=False,
            )
        except Exception:
            pass
        wiring_res = {} if no_wire else wire_home_files(resolved_home, resolved_muse, resolved_data, dry_run=False, install_shim=False)
        shim_res = {} if not install_shim else install_command_shim(resolved_muse, resolved_home, dry_run=False)
        return {
            "status": "UP_TO_DATE",
            "exit_code": 0,
            "prev_commit": prev_commit,
            "remote_commit": remote_commit,
            "wiring": wiring_res,
            "shim": shim_res,
        }

    # Update available (prev_commit != remote_commit)
    if dry_run:
        code, diff_out, _ = _run_git_cmd(["diff", "--stat", prev_commit, remote_commit], resolved_muse)
        return {
            "status": "DRY_RUN",
            "exit_code": 0,
            "message": "Update available. Dry-run diff preview.",
            "prev_commit": prev_commit,
            "target_commit": remote_commit,
            "diff_stat": diff_out,
        }

    # Save state before updating
    state_data = {
        "prev_commit": prev_commit,
        "target_commit": remote_commit,
        "remote": remote,
        "branch": branch,
        "stashed": False,
        "timestamp": datetime.now().isoformat(),
    }
    state_path = resolved_data / "last_update_state.json"

    if dirty:
        code, _, stash_err = _run_git_cmd(["stash", "push", "-m", stash_msg], resolved_muse)
        if code != 0:
            packet = build_adaptation_packet(
                resolved_muse, resolved_data, "git_stash", f"Git stash failed: {stash_err}",
                prev_commit=prev_commit, target_commit=remote_commit
            )
            return {
                "status": "NEEDS_ADAPTATION",
                "exit_code": 4,
                "error": f"Git stash failed: {stash_err}",
                "adaptation_packet": packet,
            }
        stashed = True
        state_data["stashed"] = True

    try:
        state_path.write_text(json.dumps(state_data, indent=2), encoding="utf-8")
    except Exception:
        pass

    # Pull fast-forward
    code, _, pull_err = _run_git_cmd(["pull", "--ff-only", remote, branch], resolved_muse, timeout=45)
    if code != 0:
        if stashed:
            _run_git_cmd(["stash", "pop"], resolved_muse)
        packet = build_adaptation_packet(
            resolved_muse, resolved_data, "git_pull", f"Git pull --ff-only failed: {pull_err}",
            prev_commit=prev_commit, target_commit=remote_commit
        )
        return {
            "status": "NEEDS_ADAPTATION",
            "exit_code": 4,
            "error": f"Git pull --ff-only failed: {pull_err}",
            "adaptation_packet": packet,
        }

    if stashed:
        code, _, pop_err = _run_git_cmd(["stash", "pop"], resolved_muse)
        # Check conflict
        c_code, c_out, _ = _run_git_cmd(["diff", "--name-only", "--diff-filter=U"], resolved_muse)
        if code != 0 or (c_code == 0 and c_out.strip()):
            packet = build_adaptation_packet(
                resolved_muse, resolved_data, "git_stash_pop", f"Git stash pop conflict: {pop_err or c_out}",
                prev_commit=prev_commit, target_commit=remote_commit
            )
            return {
                "status": "NEEDS_ADAPTATION",
                "exit_code": 4,
                "error": f"Git stash pop conflict: {pop_err or c_out}",
                "adaptation_packet": packet,
            }

    # Refresh permissions
    _refresh_permissions(resolved_muse)

    # Wire home & install shim
    wiring_res = {} if no_wire else wire_home_files(resolved_home, resolved_muse, resolved_data, dry_run=False, install_shim=False)
    shim_res = {} if not install_shim else install_command_shim(resolved_muse, resolved_home, dry_run=False)

    # Post-update checks
    command_results: List[Dict[str, Any]] = []
    env_update = dict(os.environ)
    env_update["MUSE7_HOME"] = str(resolved_muse)
    env_update["MUSE7_DATA_DIR"] = str(resolved_data)
    env_update["OMP_NUM_THREADS"] = "1"

    checks = [
        ("init", [sys.executable, str(resolved_muse / "cli" / "muse7_ctl.py"), "init"]),
        ("doctor", [sys.executable, str(resolved_muse / "cli" / "muse7_ctl.py"), "doctor", "--fix", "--json"]),
    ]
    if not no_tests:
        checks.append(("tests", [sys.executable, "-W", "error::ResourceWarning", "-m", "unittest", "discover", "-s", str(resolved_muse / "tests")]))

    mem_guard_script = resolved_muse / "hooks" / "mem_pressure_guard.sh"
    if mem_guard_script.is_file():
        checks.append(("mem_guard", ["bash", str(mem_guard_script)]))

    check_failed = False
    for name, cmd in checks:
        try:
            res = subprocess.run(
                cmd,
                cwd=str(resolved_muse),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=60,
                env=env_update,
            )
            passed = res.returncode == 0
            if name == "mem_guard" and res.returncode in (0, 2):
                passed = True

            command_results.append({
                "check": name,
                "command": " ".join(cmd),
                "exit_code": res.returncode,
                "passed": passed,
                "stdout": res.stdout[-500:],
                "stderr": res.stderr[-500:],
            })
            if not passed:
                check_failed = True
                break
        except Exception as e:
            command_results.append({
                "check": name,
                "command": " ".join(cmd),
                "exit_code": 1,
                "passed": False,
                "error": str(e),
            })
            check_failed = True
            break

    if check_failed:
        packet = build_adaptation_packet(
            resolved_muse, resolved_data, "post_update_checks", "Post-update checks or tests failed",
            command_results=command_results, prev_commit=prev_commit, target_commit=remote_commit
        )
        return {
            "status": "NEEDS_ADAPTATION",
            "exit_code": 4,
            "error": "Post-update checks failed",
            "command_results": command_results,
            "adaptation_packet": packet,
        }

    return {
        "status": "OK",
        "exit_code": 0,
        "prev_commit": prev_commit,
        "target_commit": remote_commit,
        "wiring": wiring_res,
        "shim": shim_res,
        "command_results": command_results,
    }


def rollback_update(
    muse7_home: Optional[Path] = None,
    data_dir: Optional[Path] = None,
    home_dir: Optional[Path] = None,
    target_commit: Optional[str] = None,
    no_wire: bool = False,
    install_shim: bool = True,
) -> Dict[str, Any]:
    """Rolls back the update to the previous commit recorded in last_update_state.json or target_commit."""
    resolved_muse = (
        Path(muse7_home).resolve()
        if muse7_home
        else Path(os.environ.get("MUSE7_HOME", Path(__file__).resolve().parent.parent))
    )
    resolved_home = Path(home_dir).resolve() if home_dir else Path.home().resolve()
    resolved_data = (
        Path(data_dir).resolve()
        if data_dir
        else Path(os.environ.get("MUSE7_DATA_DIR", resolved_home / ".muse7"))
    )

    commit_to_rollback = target_commit
    state_path = resolved_data / "last_update_state.json"
    if not commit_to_rollback and state_path.is_file():
        try:
            state_data = json.loads(state_path.read_text(encoding="utf-8"))
            commit_to_rollback = state_data.get("prev_commit")
        except Exception:
            pass

    if not commit_to_rollback:
        return {
            "status": "ERROR",
            "exit_code": 1,
            "error": "No rollback target commit found in last_update_state.json or arguments",
        }

    # Check merge conflict filter
    code, c_out, _ = _run_git_cmd(["diff", "--name-only", "--diff-filter=U"], resolved_muse)
    if code == 0 and c_out.strip():
        _run_git_cmd(["reset", "--merge"], resolved_muse)

    # Stash uncommitted changes if any
    code, status_out, _ = _run_git_cmd(["status", "--porcelain"], resolved_muse)
    stashed = False
    if status_out.strip():
        _run_git_cmd(["stash", "push", "-m", f"muse7update-pre-rollback-{datetime.now().strftime('%Y%m%d_%H%M%S')}"], resolved_muse)
        stashed = True

    # Reset keep to commit_to_rollback (WITHOUT reset --hard)
    code, _, err = _run_git_cmd(["reset", "--keep", commit_to_rollback], resolved_muse)
    if code != 0:
        return {
            "status": "ERROR",
            "exit_code": 1,
            "error": f"Git reset --keep failed: {err}",
        }

    # Refresh permissions
    _refresh_permissions(resolved_muse)

    # Re-wire & re-shim
    wiring_res = {} if no_wire else wire_home_files(resolved_home, resolved_muse, resolved_data, dry_run=False, install_shim=install_shim)
    shim_res = {} if not install_shim else install_command_shim(resolved_muse, resolved_home, dry_run=False)

    # Post rollback init & doctor fix
    env_update = dict(os.environ)
    env_update["MUSE7_HOME"] = str(resolved_muse)
    env_update["MUSE7_DATA_DIR"] = str(resolved_data)
    
    checks_list = [
        subprocess.run([sys.executable, str(resolved_muse / "cli" / "muse7_ctl.py"), "init"], cwd=str(resolved_muse), env=env_update, capture_output=True),
        subprocess.run([sys.executable, str(resolved_muse / "cli" / "muse7_ctl.py"), "doctor", "--fix", "--json"], cwd=str(resolved_muse), env=env_update, capture_output=True)
    ]
    rollback_status = "ROLLED_BACK"
    for r in checks_list:
        if r.returncode != 0:
            rollback_status = "ERROR"

    return {
        "status": rollback_status,
        "exit_code": 0 if rollback_status == "ROLLED_BACK" else 1,
        "target_commit": commit_to_rollback,
        "stashed_changes": stashed,
        "wiring": wiring_res,
        "shim": shim_res,
    }
