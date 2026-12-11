import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Optional

_SCHEMA_INIT_CACHE: set[tuple[str, int]] = set()

def connect_db(db_path: Path, timeout: float = 10.0) -> sqlite3.Connection:
    """Open an SQLite connection with WAL mode, busy timeout, and row factory."""
    resolved = db_path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved), timeout=timeout)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout = 10000;")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
    except sqlite3.Error:
        pass
    return conn

def ensure_schema(db_path: Path, schema_path: Path, schema_version: int = 1) -> None:
    """Ensure schema is initialized and at least schema_version, using in-process cache."""
    resolved = db_path.resolve()
    cache_key = (str(resolved), schema_version)
    if cache_key in _SCHEMA_INIT_CACHE:
        return

    with closing(connect_db(resolved)) as conn:
        cursor = conn.execute("PRAGMA user_version;")
        row = cursor.fetchone()
        current_version = int(row[0]) if row and row[0] is not None else 0

        # Check if core tables exist
        tables_exist = False
        try:
            tbl_res = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('memory_entries', 'evidence_ledger', 'skills_index', 'capabilities');"
            ).fetchall()
            tables_exist = len(tbl_res) >= 1
        except sqlite3.Error:
            tables_exist = False

        if current_version < schema_version or not tables_exist:
            if schema_path.exists():
                script = schema_path.read_text(encoding="utf-8")
                conn.executescript(script)
            conn.execute(f"PRAGMA user_version = {schema_version};")
            conn.commit()
        else:
            if current_version < schema_version:
                conn.execute(f"PRAGMA user_version = {schema_version};")
                conn.commit()

    _SCHEMA_INIT_CACHE.add(cache_key)
