"""Dead-End Tracker for Muse 7: append-only scrubbed log taking data_dir correctly as base path."""
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from core.taint_guard import TaintGuard

class DeadEndTracker:
    def __init__(self, data_dir: Path, threshold: int = 3):
        self.data_dir = Path(data_dir)
        self.log_path = self.data_dir / "dead_ends.jsonl"
        self.threshold = threshold
        self.taint_guard = TaintGuard()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def record_failure(self, task_key: str, error_msg: str, permanent: bool = False):
        scrubbed_msg = self.taint_guard.scrub_secrets(error_msg)
        import time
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
        count = 0
        is_perm = False
        try:
            with open(self.log_path, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if data.get("task_key") == task_key:
                        count += 1
                        if data.get("permanent"):
                            is_perm = True
        except Exception:
            pass
        return count, is_perm

    def should_pivot(self, task_key: str) -> Tuple[bool, str]:
        count, is_perm = self.count_failures(task_key)
        if is_perm:
            return True, f"Permanent dead-end flagged for task {task_key}"
        if count >= self.threshold:
            return True, f"Failure threshold reached ({count}/{self.threshold}) for task {task_key}"
        return False, f"Continue task {task_key} ({count} previous failures)"
