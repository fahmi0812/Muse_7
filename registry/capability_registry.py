"""Capability Registry for Muse 7: explicit database closing and zero ResourceWarnings."""
import importlib.util
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Dict, List, Optional

class CapabilityRegistry:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def _connect(self):
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def init_schema(self):
        schema_path = Path(__file__).parent.parent / "memory" / "schema.sql"
        if schema_path.exists():
            sql = schema_path.read_text(encoding="utf-8")
            with closing(self._connect()) as conn:
                conn.executescript(sql)
                conn.commit()

    def probe_binary(self, name: str) -> str:
        return "AVAILABLE" if shutil.which(name) else "MISSING"

    def probe_python_module(self, module_name: str) -> str:
        try:
            return "AVAILABLE" if importlib.util.find_spec(module_name) else "MISSING"
        except Exception:
            return "MISSING"

    def probe_skill(self, skills_dir: Path, skill_name: str) -> str:
        return "AVAILABLE" if (skills_dir / skill_name / "SKILL.md").exists() else "MISSING"

    def probe_connector(self, connectors_dir: Path, connector_name: str) -> str:
        return "AVAILABLE" if (connectors_dir / f"{connector_name}.yaml").exists() else "CATALOG_ONLY"

    def probe_all(self, skills_dir: Path, connectors_dir: Path, blocked_names: List[str] | None = None) -> Dict[str, str]:
        self.init_schema()
        blocked = set(blocked_names or ["media.generate_video"])
        catalog = {
            "binary:python3": ("binary", "python3"),
            "binary:git": ("binary", "git"),
            "binary:bwrap": ("binary", "bwrap"),
            "python_module:sqlite3": ("python_module", "sqlite3"),
            "skill:artifact_diagnostics": ("skill", "artifact_diagnostics"),
            "skill:rust_anything": ("skill", "rust_anything"),
            "skill:owasp_security": ("skill", "owasp_security"),
            "skill:motionmaxxing": ("skill", "motionmaxxing"),
            "skill:laporan_generator": ("skill", "laporan_generator"),
            "media.generate_video": ("connector", "media.generate_video"),
        }

        statuses: Dict[str, str] = {}
        with closing(self._connect()) as conn:
            for cap_id, (ctype, target) in catalog.items():
                if cap_id in blocked or target in blocked:
                    status = "BLOCKED_REGION"
                elif ctype == "binary":
                    status = self.probe_binary(target)
                elif ctype == "python_module":
                    status = self.probe_python_module(target)
                elif ctype == "skill":
                    status = self.probe_skill(skills_dir, target)
                elif ctype == "connector":
                    status = self.probe_connector(connectors_dir, target)
                else:
                    status = "CATALOG_ONLY"

                statuses[cap_id] = status
                conn.execute("""
                    INSERT OR REPLACE INTO capabilities (capability_id, type, name, status, details)
                    VALUES (?, ?, ?, ?, ?);
                """, (cap_id, ctype, target, status, ""))
            conn.commit()
        return statuses

    def get_summary(self) -> Dict[str, str]:
        try:
            with closing(self._connect()) as conn:
                rows = conn.execute("SELECT capability_id, status FROM capabilities;").fetchall()
                return {r["capability_id"]: r["status"] for r in rows}
        except Exception:
            return {}
