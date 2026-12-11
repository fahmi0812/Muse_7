"""FactGate for Muse 7: SQLite evidence ledger & SHA-256 witness verification with explicit connection closing."""
import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Dict, List, Optional, Tuple

class FactGate:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self):
        with closing(self._connect()) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS evidence_ledger (
                    evidence_id TEXT PRIMARY KEY,
                    task_name TEXT NOT NULL,
                    status TEXT NOT NULL, -- ATTESTED, STALE, FAILED, BLOCKED
                    stdout_sha256 TEXT NOT NULL,
                    watched_files_json TEXT NOT NULL,
                    timestamp REAL NOT NULL
                );
            """)
            conn.commit()

    def compute_sha256(self, content: str | bytes) -> str:
        sha = hashlib.sha256()
        if isinstance(content, str):
            content = content.encode("utf-8")
        sha.update(content)
        return sha.hexdigest()

    def compute_file_sha256(self, path: Path) -> str:
        sha = hashlib.sha256()
        try:
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    sha.update(chunk)
            return sha.hexdigest()
        except Exception:
            return "MISSING"

    def record_evidence(self, evidence_id: str, task_name: str, status: str, stdout: str, watched_paths: List[Path]) -> Dict[str, str]:
        stdout_hash = self.compute_sha256(stdout)
        file_hashes = {str(p): self.compute_file_sha256(p) for p in watched_paths}
        import json
        files_json = json.dumps(file_hashes)
        import time
        ts = time.time()

        with closing(self._connect()) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO evidence_ledger (evidence_id, task_name, status, stdout_sha256, watched_files_json, timestamp)
                VALUES (?, ?, ?, ?, ?, ?);
            """, (evidence_id, task_name, status, stdout_hash, files_json, ts))
            conn.commit()

        return {
            "evidence_id": evidence_id,
            "status": status,
            "stdout_sha256": stdout_hash,
            "files_checked": str(len(watched_paths))
        }

    def verify_witness(self, evidence_id: str) -> Tuple[str, str]:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT task_name, status, stdout_sha256, watched_files_json FROM evidence_ledger WHERE evidence_id = ?;", (evidence_id,)).fetchone()
            if not row:
                return "NOT_FOUND", f"Evidence {evidence_id} not found in ledger"

            import json
            file_hashes: Dict[str, str] = json.loads(row["watched_files_json"])
            for p_str, expected_hash in file_hashes.items():
                p = Path(p_str)
                current_hash = self.compute_file_sha256(p)
                if current_hash != expected_hash:
                    conn.execute("UPDATE evidence_ledger SET status = 'STALE' WHERE evidence_id = ?;", (evidence_id,))
                    conn.commit()
                    return "STALE", f"File {p_str} modified (hash mismatch)"

            return row["status"], "Witness verified successfully"

    def verify_all(self) -> List[Tuple[str, str]]:
        results = []
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT evidence_id FROM evidence_ledger;").fetchall()
            for r in rows:
                ev_id = r["evidence_id"]
                status, msg = self.verify_witness(ev_id)
                results.append((ev_id, status))
        return results
