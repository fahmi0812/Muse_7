"""Doctor tool for Muse 7: self-healing, resource health checks, database WAL mode integrity checks, dead ends verification, capability probes, and auto-maintenance fixing."""
import time
import os
import shutil
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.config import Muse7Config, load_config
from core.resource_governor import ResourceGovernor
from core.resource_reaper import ResourceReaper
from core.dead_ends import DeadEndTracker
from memory.ledger_fts5 import MemoryStore
from registry.capability_registry import CapabilityRegistry
from registry.skill_router import SkillRouter

def run_doctor(cfg: Optional[Muse7Config] = None, fix: bool = False) -> Dict[str, Any]:
    if cfg is None:
        cfg = load_config()

    checks: Dict[str, Any] = {}
    actions_taken: List[str] = []
    fixes_applied = actions_taken
    overall_status = "HEALTHY"

    if fix:
        try:
            db_path = cfg.db_path
            store = MemoryStore(db_path)
            store.init_schema()
            actions_taken.append("Initialized MemoryStore schema and WAL mode")

            custom_skills = cfg.home / "custom-skills"
            router = SkillRouter(db_path, cfg.synonyms_path)
            router.build_index(cfg.skills_dir, cfg.user_skills_dir, cfg.catalog_path)
            actions_taken.append("Rebuilt SkillRouter index")

            cap_reg = CapabilityRegistry(db_path)
            cap_reg.probe_all(cfg.skills_dir, cfg.connectors_dir, blocked_names=cfg.autonomy.get("blocked_capabilities", ["media.generate_video"]), user_skills_dir=cfg.user_skills_dir)
            actions_taken.append("Probed and updated CapabilityRegistry status")

            reaper = ResourceReaper(cfg.data_dir)
            reaper.reap(max_age_seconds=60.0)
            tmp_sub = cfg.data_dir / "tmp"
            if tmp_sub.exists() and tmp_sub.is_dir():
                for subf in tmp_sub.iterdir():
                    if subf.is_file():
                        try:
                            if subf.stat().st_mtime < (time.time() - 60.0):
                                subf.unlink(missing_ok=True)
                        except Exception as exc:
                            fixes_applied.append(f"FAILED: tmp cleanup {subf.name}: {exc}")

            try:
                store.prune_expired()
            except TypeError:
                try:
                    store.prune_expired(0.0)
                except Exception as exc:
                    fixes_applied.append(f"FAILED: prune_expired failed: {exc}")

            memory_cfg = cfg.autonomy.get("memory", {})
            compact_after = memory_cfg.get("compact_after_hours", 24.0)
            compact_threshold = memory_cfg.get("compact_active_threshold", 100)
            store.maybe_auto_compact(active_threshold=compact_threshold, older_than_hours=compact_after)
            actions_taken.append("Reaped temporary resources and compacted sessions")

            dead_ends_path = cfg.dead_ends_path
            if dead_ends_path.exists() and dead_ends_path.is_dir():
                shutil.rmtree(dead_ends_path)
            dead_ends_path.parent.mkdir(parents=True, exist_ok=True)
            if not dead_ends_path.exists():
                dead_ends_path.touch(exist_ok=True)
            actions_taken.append("Ensured dead_ends path exists as regular file")
        except Exception as exc:
            fixes_applied.append(f"FAILED: doctor fix routine failed: {exc}")

    gov = ResourceGovernor(cfg.get_resource_limits())
    decision = gov.evaluate()
    
    self_rss_mib = 0.0
    try:
        with open(f"/proc/{os.getpid()}/status", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    parts = line.split()
                    if len(parts) >= 2:
                        self_rss_mib = float(parts[1]) / 1024.0
                    break
    except Exception:
        try:
            import resource
            rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            self_rss_mib = float(rss_kb) / 1024.0 if os.uname().sysname == "Linux" else float(rss_kb) / (1024.0 * 1024.0)
        except Exception:
            pass

    resources_ok = (decision.action != "ABORT_PRESSURE") and (self_rss_mib < 40.0)
    checks["resources"] = {
        "status": "OK" if resources_ok else "DEGRADED",
        "self_rss_mib": round(self_rss_mib, 2),
        "governor_allowed": decision.action != "ABORT_PRESSURE",
        "reason": decision.reason
    }
    if not resources_ok:
        overall_status = "DEGRADED"

    data_dir_str = str(cfg.data_dir.resolve())
    in_tmp = data_dir_str.startswith("/tmp") or data_dir_str.startswith("/var/tmp")
    checks["data_dir"] = {
        "status": "WARN" if in_tmp else "OK",
        "path": data_dir_str,
        "warning": "Data directory located in /tmp" if in_tmp else None
    }

    sqlite_ok = True
    sqlite_details = {}
    db_path = cfg.db_path
    try:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        from core.db import connect_db
        with closing(connect_db(db_path)) as conn:
            conn.row_factory = sqlite3.Row
            jm = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            ic = conn.execute("PRAGMA integrity_check;").fetchone()[0]
            sqlite_details["journal_mode"] = str(jm).lower()
            sqlite_details["integrity_check"] = str(ic).lower()
            if str(ic).lower() != "ok" or str(jm).lower() != "wal":
                sqlite_ok = False
    except Exception as e:
        sqlite_ok = False
        sqlite_details["error"] = str(e)

    checks["sqlite"] = {
        "status": "OK" if sqlite_ok else "UNHEALTHY",
        "details": sqlite_details
    }
    if not sqlite_ok:
        overall_status = "UNHEALTHY"

    dead_ends_ok = True
    dead_ends_path = cfg.dead_ends_path
    if dead_ends_path.exists():
        if dead_ends_path.is_dir():
            dead_ends_ok = False
    checks["dead_ends"] = {
        "status": "OK" if dead_ends_ok else "UNHEALTHY",
        "path": str(dead_ends_path),
        "is_regular_file": not dead_ends_path.exists() or dead_ends_path.is_file()
    }
    if not dead_ends_ok:
        overall_status = "UNHEALTHY"

    cap_reg = CapabilityRegistry(db_path)
    if fix:
        caps_probe = cap_reg.probe_all(cfg.skills_dir, cfg.connectors_dir, blocked_names=cfg.autonomy.get("blocked_capabilities", ["media.generate_video"]), user_skills_dir=cfg.user_skills_dir)
    else:
        caps_probe = cap_reg.get_summary()
        if not caps_probe:
            caps_probe = cap_reg.probe_all(cfg.skills_dir, cfg.connectors_dir, blocked_names=cfg.autonomy.get("blocked_capabilities", ["media.generate_video"]), user_skills_dir=cfg.user_skills_dir)
    
    bwrap_path = shutil.which("bwrap")
    gh_status = "NOT_CHECKED"
    try:
        res = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True, timeout=5)
        gh_status = "LOGGED_IN" if res.returncode == 0 else "NOT_LOGGED_IN"
    except Exception:
        gh_status = "UNAVAILABLE"

    checks["capabilities"] = {
        "status": "OK",
        "probed_count": len(caps_probe),
        "bwrap_available": bwrap_path is not None,
        "github_cli_status": gh_status
    }

    home_dir = cfg.home
    budget_files = [home_dir / "AGENTS.md", home_dir / "IDENTITY.md", home_dir / "autonomy.yaml"]
    total_bytes = 0
    file_sizes = {}
    for bf in budget_files:
        if bf.exists() and bf.is_file():
            sz = bf.stat().st_size
            total_bytes += sz
            file_sizes[bf.name] = sz
        else:
            file_sizes[bf.name] = 0

    budget_ok = total_bytes < 4096
    checks["config_budget"] = {
        "status": "OK" if budget_ok else "UNHEALTHY",
        "total_bytes": total_bytes,
        "limit_bytes": 4096,
        "file_sizes": file_sizes
    }
    if not budget_ok:
        overall_status = "UNHEALTHY"

    return {
        "overall_status": overall_status,
        "checks": checks,
        "fix_applied": fix,
        "actions_taken": actions_taken
    }
