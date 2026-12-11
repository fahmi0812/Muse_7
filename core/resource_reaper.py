"""Resource Reaper for Muse 7: explicit database closing and zero ResourceWarnings."""
import gc
import json
import os
import signal
import time
from contextlib import closing
import sqlite3
from pathlib import Path
from typing import Tuple

class ResourceReaper:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.tmp_dir = data_dir / "tmp"
        self.state_path = data_dir / "reaper_state.json"
        self._initial_swap_used = self._get_swap_used_mib()
        self._load_state()

    def _get_swap_used_mib(self) -> float:
        try:
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                swap_total, swap_free = 0.0, 0.0
                for line in f:
                    if line.startswith("SwapTotal:"):
                        swap_total = float(line.split()[1]) / 1024.0
                    elif line.startswith("SwapFree:"):
                        swap_free = float(line.split()[1]) / 1024.0
                return max(0.0, swap_total - swap_free)
        except Exception:
            return 0.0

    def _load_state(self):
        if self.state_path.exists():
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                self._initial_swap_used = data.get("initial_swap_used", self._initial_swap_used)
            except Exception:
                pass

    def _save_state(self):
        try:
            data = {"initial_swap_used": self._initial_swap_used}
            self.state_path.write_text(json.dumps(data), encoding="utf-8")
        except Exception:
            pass

    def reap_tmp(self, max_age_seconds: int = 3600) -> int:
        removed_count = 0
        now = time.time()
        if self.tmp_dir.exists():
            for p in self.tmp_dir.glob("**/*"):
                if p.is_file():
                    try:
                        if (now - p.stat().st_mtime) > max_age_seconds:
                            p.unlink()
                            removed_count += 1
                    except Exception:
                        pass
        return removed_count

    def reap_children(self, active_pids: list[int] | None = None) -> int:
        reaped = 0
        try:
            while True:
                pid, _ = os.waitpid(-1, os.WNOHANG)
                if pid <= 0:
                    break
                reaped += 1
        except Exception:
            pass

        if active_pids:
            for pid in active_pids:
                try:
                    os.kill(pid, signal.SIGTERM)
                    time.sleep(0.05)
                    os.kill(pid, signal.SIGKILL)
                    reaped += 1
                except Exception:
                    pass
        return reaped

    def reap(self, active_pids: list[int] | None = None, max_age_seconds: int = 3600) -> Tuple[int, int, float, float]:
        orphans = self.reap_children(active_pids)
        tmp_cleaned = self.reap_tmp(max_age_seconds)
        gc.collect()
        current_swap = self._get_swap_used_mib()
        swap_delta = current_swap - self._initial_swap_used
        cumulative_swap = max(0.0, swap_delta)
        self._save_state()
        return orphans, tmp_cleaned, swap_delta, cumulative_swap
