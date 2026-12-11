"""Dead-End Tracker for Muse 7: append-only scrubbed log taking data_dir correctly as base path."""
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from core.taint_guard import TaintGuard

class DeadEndTracker:
    def __init__(self, data_dir: Path, threshold: int = 3, ttl_hours: float = 24.0):
        self.data_dir = Path(data_dir)
        self.log_path = self.data_dir / "dead_ends.jsonl"
        self.threshold = threshold
        self.ttl_hours = ttl_hours
        self.taint_guard = TaintGuard()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def record_failure(self, task_key: str, error_msg: str, permanent: bool = False):
        scrubbed_msg = self.taint_guard.scrub_secrets(error_msg)
        entry = {
            "task_key": task_key,
            "error_msg": scrubbed_msg,
            "permanent": permanent,
            "timestamp": time.time()
        }
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    def count_failures(self, task_key: str) -> Tuple[int, bool]:
        if not self.log_path.exists() or not self.log_path.is_file():
            return 0, False
        
        now = time.time()
        cutoff = now - (self.ttl_hours * 3600.0)
        count = 0
        is_perm = False
        task_failures: List[Dict[str, Any]] = []

        try:
            with open(self.log_path, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        data = json.loads(line)
                    except Exception:
                        continue
                    
                    if data.get("task_key") == task_key:
                        ts = float(data.get("timestamp", 0))
                        perm = bool(data.get("permanent", False))
                        
                        # Check TTL (unless permanent)
                        if not perm and ts < cutoff:
                            continue
                        
                        count += 1
                        if perm:
                            is_perm = True
                        task_failures.append(data)
        except Exception:
            pass

        # Check identical error 2x within TTL
        if len(task_failures) >= 2:
            last_err = task_failures[-1].get("error_msg", "").strip().lower()
            prev_err = task_failures[-2].get("error_msg", "").strip().lower()
            if last_err and prev_err and last_err == prev_err:
                is_perm = True

        return count, is_perm

    def should_pivot(self, task_key: str) -> Tuple[bool, str]:
        count, is_perm = self.count_failures(task_key)
        if is_perm:
            return True, f"Permanent dead-end flagged for task {task_key}"
        if count >= self.threshold:
            return True, f"Failure threshold reached ({count}/{self.threshold}) for task {task_key}"
        return False, f"Continue task {task_key} ({count} previous failures)"

    def reset_task(self, task_key: Optional[str] = None) -> int:
        """Reset failures for a specific task_key or all tasks. Returns number of removed/skipped entries."""
        if not self.log_path.exists() or not self.log_path.is_file():
            return 0
        
        entries = []
        removed = 0
        try:
            with open(self.log_path, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        data = json.loads(line)
                    except Exception:
                        continue
                    
                    if task_key is None or data.get("task_key") == task_key:
                        removed += 1
                    else:
                        entries.append(line.strip())
        except Exception:
            return 0

        # Rewrite file with remaining entries
        with open(self.log_path, "w", encoding="utf-8") as f:
            for line in entries:
                f.write(line + "\n")

        return removed
