"""MemoryStore with explicit database closing, unique session IDs, and zero ResourceWarnings."""
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

class MemoryStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def init_schema(self):
        schema_path = Path(__file__).parent / "schema.sql"
        if schema_path.exists():
            sql = schema_path.read_text(encoding="utf-8")
            with closing(self._connect()) as conn:
                conn.executescript(sql)
                conn.commit()

    def add_entry(self, category: str, content: str, metadata_json: str = "{}", ttl_hours: Optional[float] = 6.0) -> str:
        entry_id = f"mem_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        now = time.time()
        expires_at = (now + (ttl_hours * 3600.0)) if ttl_hours is not None else None
        with closing(self._connect()) as conn:
            conn.execute("""
                INSERT INTO memory_entries (entry_id, category, content, metadata_json, timestamp, expires_at, status)
                VALUES (?, ?, ?, ?, ?, ?, 'active');
            """, (entry_id, category, content, metadata_json, now, expires_at))
            conn.commit()
        return entry_id

    def search(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        import re
        tokens = re.findall(r'[a-zA-Z0-9_\+\-]+', query.lower())
        if not tokens:
            return []
        fts_q = " OR ".join([f'"{t}"' for t in tokens])

        with closing(self._connect()) as conn:
            try:
                cur = conn.execute("""
                    SELECT m.entry_id, m.category, m.content, m.timestamp, rank
                    FROM memory_fts f
                    JOIN memory_entries m ON f.entry_id = m.entry_id
                    WHERE memory_fts MATCH ? AND m.status = 'active'
                    ORDER BY rank
                    LIMIT ?;
                """, (fts_q, limit))
                rows = cur.fetchall()
                return [dict(r) for r in rows]
            except sqlite3.OperationalError:
                return []

    def prune_expired(self) -> int:
        now = time.time()
        with closing(self._connect()) as conn:
            cur = conn.execute("UPDATE memory_entries SET status = 'expired' WHERE expires_at IS NOT NULL AND expires_at <= ? AND status = 'active';", (now,))
            conn.commit()
            return cur.rowcount

    def compact_sessions(self, older_than_hours: float = 24.0) -> Tuple[int, int]:
        cutoff = time.time() - (older_than_hours * 3600.0)
        with closing(self._connect()) as conn:
            rows = conn.execute("""
                SELECT entry_id, category, content, timestamp FROM memory_entries
                WHERE timestamp < ? AND status = 'active';
            """, (cutoff,)).fetchall()
            if not rows:
                return 0, 0

            # Unique session ID guaranteed even within the same millisecond
            session_id = f"session_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
            summary_parts = [f"[{r['category']}] {r['content'][:100]}" for r in rows[:20]]
            total_entries = len(rows)
            summary_text = f"Compacted {total_entries} entries: " + "; ".join(summary_parts)

            conn.execute("""
                INSERT OR REPLACE INTO session_summaries (session_id, summary_text, created_at)
                VALUES (?, ?, ?);
            """, (session_id, summary_text, time.time()))

            conn.execute("UPDATE memory_entries SET status = 'compacted' WHERE timestamp < ? AND status = 'active';", (cutoff,))
            conn.commit()
            return total_entries, total_entries

    def maybe_auto_compact(self, active_threshold: int = 100, older_than_hours: float = 24.0, keep_recent: int = 20) -> Dict[str, Any]:
        with closing(self._connect()) as conn:
            active_rows = conn.execute("""
                SELECT entry_id, category, content, timestamp FROM memory_entries
                WHERE status = 'active'
                ORDER BY timestamp ASC;
            """).fetchall()
            active_count = len(active_rows)

            if active_count > active_threshold:
                keep_n = min(keep_recent, active_threshold)
                compact_n = max(0, active_count - keep_n)
                if compact_n == 0:
                    return {
                        "triggered": False,
                        "trigger_reason": "active_threshold",
                        "compacted_count": 0,
                        "active_count_after": active_count
                    }

                to_compact = active_rows[:compact_n]
                session_id = f"session_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
                summary_parts = [f"[{r['category']}] {r['content'][:100]}" for r in to_compact[:20]]
                total_compacted = len(to_compact)
                summary_text = f"Auto-compacted {total_compacted} entries (threshold {active_threshold}): " + "; ".join(summary_parts)

                conn.execute("""
                    INSERT OR REPLACE INTO session_summaries (session_id, summary_text, created_at)
                    VALUES (?, ?, ?);
                """, (session_id, summary_text, time.time()))

                to_compact_ids = [r['entry_id'] for r in to_compact]
                placeholders = ",".join(["?"] * len(to_compact_ids))
                conn.execute(f"""
                    UPDATE memory_entries SET status = 'compacted'
                    WHERE entry_id IN ({placeholders});
                """, to_compact_ids)
                conn.commit()
                return {
                    "triggered": True,
                    "trigger_reason": "active_threshold",
                    "compacted_count": total_compacted,
                    "active_count_before": active_count,
                    "active_count_after": active_count - total_compacted
                }
            else:
                # Connection is closed here before calling compact_sessions
                pass

        compacted_total, _ = self.compact_sessions(older_than_hours=older_than_hours)
        with closing(self._connect()) as conn:
            active_count_after = conn.execute("SELECT COUNT(*) FROM memory_entries WHERE status = 'active';").fetchone()[0]
            return {
                "triggered": compacted_total > 0,
                "trigger_reason": "age_window",
                "compacted_count": compacted_total,
                "active_count_before": active_count,
                "active_count_after": active_count_after
            }

    def get_stats(self) -> Dict[str, int]:
        with closing(self._connect()) as conn:
            active = conn.execute("SELECT COUNT(*) FROM memory_entries WHERE status = 'active';").fetchone()[0]
            compacted = conn.execute("SELECT COUNT(*) FROM memory_entries WHERE status = 'compacted';").fetchone()[0]
            expired = conn.execute("SELECT COUNT(*) FROM memory_entries WHERE status = 'expired';").fetchone()[0]
            return {"active": active, "compacted": compacted, "expired": expired}
