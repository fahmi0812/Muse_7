"""Capability Registry for Muse 7: explicit database closing and zero ResourceWarnings."""
import importlib.util
import shutil
import sqlite3
import os
from contextlib import closing
from pathlib import Path
from typing import Dict, List, Optional
from core.db import connect_db, ensure_schema

class CapabilityRegistry:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def _connect(self):
        return connect_db(self.db_path)

    def init_schema(self):
        schema_path = Path(__file__).parent.parent / "memory" / "schema.sql"
        ensure_schema(self.db_path, schema_path, schema_version=1)

    def probe_binary(self, name: str) -> str:
        return "AVAILABLE" if shutil.which(name) else "MISSING"

    def probe_python_module(self, module_name: str) -> str:
        try:
            return "AVAILABLE" if importlib.util.find_spec(module_name) else "MISSING"
        except Exception:
            return "MISSING"

    def probe_skill_path(self, skill_md_path: Path) -> str:
        return "AVAILABLE" if skill_md_path.exists() else "MISSING"

    def probe_connector(self, connectors_dir: Path, connector_name: str) -> str:
        return "AVAILABLE" if (connectors_dir / f"{connector_name}.yaml").exists() else "CATALOG_ONLY"

    def probe_all(self, skills_dir: Path, connectors_dir: Path, blocked_names: Optional[List[str]] = None, user_skills_dir: Optional[Path] = None) -> Dict[str, str]:
        self.init_schema()
        blocked = set(blocked_names or ["media.generate_video"])
        catalog = {
            "binary:python3": ("binary", "python3"),
            "binary:git": ("binary", "git"),
            "binary:bwrap": ("binary", "bwrap"),
            "python_module:sqlite3": ("python_module", "sqlite3"),
            "media.generate_video": ("connector", "media.generate_video"),
        }

        # Dynamically scan skills_dir and user_skills_dir
        skill_paths_map: Dict[str, Path] = {}
        dirs_to_scan = []
        if skills_dir and Path(skills_dir).exists():
            dirs_to_scan.append(Path(skills_dir))
        if user_skills_dir and Path(user_skills_dir).exists():
            dirs_to_scan.append(Path(user_skills_dir))

        for d in dirs_to_scan:
            for root, dirs, files in os.walk(d):
                if "SKILL.md" in files:
                    p = Path(root) / "SKILL.md"
                    slug = p.parent.name
                    cap_id = f"skill:{slug}"
                    if cap_id not in skill_paths_map:
                        skill_paths_map[cap_id] = p
                        catalog[cap_id] = ("skill", str(p))

        statuses: Dict[str, str] = {}
        with closing(self._connect()) as conn:
            with conn:
                active_cap_ids = list(catalog.keys())
                for cap_id, (ctype, target) in catalog.items():
                    if cap_id in blocked or target in blocked:
                        status = "BLOCKED_REGION"
                    elif ctype == "binary":
                        status = self.probe_binary(target)
                    elif ctype == "python_module":
                        status = self.probe_python_module(target)
                    elif ctype == "skill":
                        status = self.probe_skill_path(Path(target))
                    elif ctype == "connector":
                        status = self.probe_connector(connectors_dir, target)
                    else:
                        status = "CATALOG_ONLY"

                    statuses[cap_id] = status
                    conn.execute("""
                        INSERT OR REPLACE INTO capabilities (capability_id, type, name, status, details)
                        VALUES (?, ?, ?, ?, ?);
                    """, (cap_id, ctype, target, status, ""))

                # Pruning stale skill capabilities
                placeholders = ','.join(['?'] * len(active_cap_ids)) if active_cap_ids else "''"
                if active_cap_ids:
                    conn.execute(f"DELETE FROM capabilities WHERE type = 'skill' AND capability_id NOT IN ({placeholders});", active_cap_ids)
                else:
                    conn.execute("DELETE FROM capabilities WHERE type = 'skill';")

        return statuses

    def get_summary(self) -> Dict[str, str]:
        try:
            with closing(self._connect()) as conn:
                rows = conn.execute("SELECT capability_id, status FROM capabilities;").fetchall()
                return {r["capability_id"]: r["status"] for r in rows}
        except Exception:
            return {}
