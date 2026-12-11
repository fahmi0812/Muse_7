"""Skill Router for Muse 7: explicit database closing and zero ResourceWarnings."""
import json
import re
import sqlite3
import os
from contextlib import closing
from pathlib import Path
from typing import Dict, List, Optional, Tuple

class SkillRouter:
    def __init__(self, db_path: Path, synonyms_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.synonyms = self._load_synonyms(synonyms_path)
        self.init_schema_and_defaults()

    def _load_synonyms(self, path: Path) -> Dict[str, Dict[str, List[str]]]:
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def init_schema_and_defaults(self):
        schema_path = Path(__file__).parent.parent / "memory" / "schema.sql"
        if schema_path.exists():
            sql = schema_path.read_text(encoding="utf-8")
            with closing(self._connect()) as conn:
                conn.executescript(sql)
                conn.commit()

        with closing(self._connect()) as conn:
            count = conn.execute("SELECT COUNT(*) FROM skills_index;").fetchone()[0]
            if count == 0:
                defaults = [
                    ("artifact_diagnostics", "artifact_diagnostics", "Artifact Diagnostics", "Inspect binaries, APKs, and perform blueprint analysis", "skills/artifact_diagnostics", "AVAILABLE"),
                    ("rust_anything", "software_engineering", "Rust Porting & Architecture", "High performance architecture and code refactoring C++ C++20", "skills/rust_anything", "AVAILABLE"),
                    ("owasp_security", "defensive_security", "OWASP Security Review", "Security vulnerability audits and taint guards", "skills/owasp_security", "AVAILABLE"),
                    ("motionmaxxing", "media_motion", "Motion Graphics & Promo", "Professional cinematic video and motion graphics", "skills/motionmaxxing", "AVAILABLE"),
                    ("laporan_generator", "documents_office", "Academic Report Generator", "Professional Indonesian academic documents and thesis formatting", "skills/laporan_generator", "AVAILABLE"),
                ]
                for row in defaults:
                    conn.execute("""
                        INSERT OR REPLACE INTO skills_index (skill_id, domain, name, description, path, status)
                        VALUES (?, ?, ?, ?, ?, ?);
                    """, row)
                conn.commit()

    def build_index(self, custom_skills_dir: Path | None = None):
        self.init_schema_and_defaults()
        
        target_dir = Path(custom_skills_dir) if custom_skills_dir else Path(__file__).parent.parent / "custom-skills"
        if not target_dir.exists():
            return

        skills_to_add = []
        for root, dirs, files in os.walk(target_dir):
            if "SKILL.md" in files:
                skill_md_path = Path(root) / "SKILL.md"
                try:
                    content = skill_md_path.read_text(encoding="utf-8", errors="replace")
                    # Parse frontmatter YAML
                    if content.startswith("---"):
                        parts = content.split("---", 2)
                        if len(parts) >= 3:
                            fm = parts[1]
                            body = parts[2]
                            name = ""
                            domain = "software_engineering"
                            description = ""
                            for line in fm.splitlines():
                                if ":" in line:
                                    k, v = line.split(":", 1)
                                    k = k.strip().lower()
                                    v = v.strip().strip('"\'')
                                    if k == "name":
                                        name = v
                                    elif k == "domain":
                                        domain = v
                                    elif k == "description":
                                        description = v
                            if not name:
                                name = skill_md_path.parent.name
                            if not description:
                                description = body.strip()[:150]
                            
                            skill_id = skill_md_path.parent.name
                            try:
                                rel_path = str(skill_md_path.relative_to(Path(__file__).parent.parent))
                            except ValueError:
                                try:
                                    rel_path = str(skill_md_path.relative_to(target_dir.parent))
                                except ValueError:
                                    rel_path = str(skill_md_path)
                            skills_to_add.append((skill_id, domain, name, description, rel_path, "AVAILABLE"))
                except Exception:
                    pass

        if skills_to_add:
            with closing(self._connect()) as conn:
                for row in skills_to_add:
                    conn.execute("""
                        INSERT INTO skills_index (skill_id, domain, name, description, path, status)
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(skill_id) DO UPDATE SET
                            domain=excluded.domain,
                            name=excluded.name,
                            description=excluded.description,
                            path=excluded.path,
                            status=excluded.status;
                    """, row)
                conn.commit()

    def expand_query(self, query: str) -> str:
        raw_tokens = re.findall(r'[a-zA-Z0-9_\+\-]+', query.lower())
        token_set = set(raw_tokens)
        expanded_set = set(raw_tokens)

        for t in raw_tokens:
            for domain, lang_dict in self.synonyms.items():
                for lang, words in lang_dict.items():
                    if t in words or any(t == w.lower() for w in words):
                        for w in words[:4]:
                            expanded_set.add(w.lower())

        quoted = [f'"{tok}"' for tok in expanded_set if tok]
        if not quoted:
            return '""'
        return " OR ".join(quoted)

    def route(self, query: str, top_k: int = 5) -> List[Dict[str, any]]:
        fts_query = self.expand_query(query)
        fetch_limit = max(top_k * 5, 25)

        with closing(self._connect()) as conn:
            try:
                cur = conn.execute("""
                    SELECT s.skill_id, s.domain, s.name, s.description, s.path, s.status, rank
                    FROM skills_fts f
                    JOIN skills_index s ON f.skill_id = s.skill_id
                    WHERE skills_fts MATCH ? AND s.status = 'AVAILABLE'
                    ORDER BY rank
                    LIMIT ?;
                """, (fts_query, fetch_limit))
                rows = cur.fetchall()
            except sqlite3.OperationalError:
                cur = conn.execute("""
                    SELECT s.skill_id, s.domain, s.name, s.description, s.path, s.status, 0.0 as rank
                    FROM skills_index s
                    WHERE s.status = 'AVAILABLE'
                    LIMIT ?;
                """, (fetch_limit,))
                rows = cur.fetchall()

            results = []
            query_lower = query.lower()

            for r in rows:
                item = dict(r)
                affinity_score = 1.0
                domain = item["domain"]
                if "shopping" in domain.lower() and not any(w in query_lower for w in ["shop", "buy", "belanja", "jual"]):
                    affinity_score = 0.1

                item["affinity_score"] = affinity_score
                results.append(item)

            results.sort(key=lambda x: (x.get("rank", 0.0), -x["affinity_score"]))
            return results[:top_k]
