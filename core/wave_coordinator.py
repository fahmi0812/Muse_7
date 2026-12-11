"""Wave Coordinator for Muse 7: multi-worker execution via ThreadPoolExecutor matching governor concurrency."""
import concurrent.futures
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from core.resource_governor import ResourceGovernor, GovDecision
from core.resource_reaper import ResourceReaper
from core.taint_guard import TaintGuard

@dataclass
class WaveTask:
    command: List[str]
    timeout_sec: float = 60.0

@dataclass
class WaveResult:
    command: List[str]
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: float

class WaveCoordinator:
    def __init__(self, data_dir: Path, governor: ResourceGovernor, reaper: ResourceReaper, taint_guard: TaintGuard, nice_level: int = 10):
        self.data_dir = data_dir
        self.governor = governor
        self.reaper = reaper
        self.taint_guard = taint_guard
        self.nice_level = nice_level

    def run_worker(self, cmd: List[str], timeout_sec: float = 60.0, use_bwrap: bool = False) -> WaveResult:
        decision = self.governor.evaluate()
        if decision.action == "ABORT_PRESSURE":
            return WaveResult(
                command=cmd,
                exit_code=-3,
                stdout="",
                stderr=f"Wave aborted due to pressure: {decision.reason}",
                duration_ms=0.0
            )

        final_cmd = cmd
        if use_bwrap:
            final_cmd = self.taint_guard.wrap_with_bwrap(cmd, self.data_dir.parent, self.data_dir)

        env = os.environ.copy()
        env["OMP_NUM_THREADS"] = "1"
        env["OPENBLAS_NUM_THREADS"] = "1"
        env["MKL_NUM_THREADS"] = "1"
        env["NUMEXPR_NUM_THREADS"] = "1"
        env["MUSE7_DATA_DIR"] = str(self.data_dir)

        def preexec():
            try:
                os.nice(self.nice_level)
            except Exception:
                pass

        start_time = time.perf_counter()
        try:
            res = subprocess.run(
                final_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=timeout_sec,
                preexec_fn=preexec,
                env=env
            )
            duration = (time.perf_counter() - start_time) * 1000.0
            return WaveResult(
                command=cmd,
                exit_code=res.returncode,
                stdout=res.stdout,
                stderr=res.stderr,
                duration_ms=duration
            )
        except subprocess.TimeoutExpired as e:
            duration = (time.perf_counter() - start_time) * 1000.0
            return WaveResult(
                command=cmd,
                exit_code=-999,
                stdout=e.stdout or "",
                stderr=e.stderr or "Worker timed out",
                duration_ms=duration
            )
        except Exception as e:
            duration = (time.perf_counter() - start_time) * 1000.0
            return WaveResult(
                command=cmd,
                exit_code=-1,
                stdout="",
                stderr=str(e),
                duration_ms=duration
            )

    def run_wave(self, tasks: List[WaveTask], use_bwrap: bool = False) -> List[WaveResult]:
        if not tasks:
            return []

        decision = self.governor.evaluate()
        if decision.action == "ABORT_PRESSURE":
            return [WaveResult(command=t.command, exit_code=-3, stdout="", stderr="Abort pressure", duration_ms=0.0) for t in tasks]

        concurrency = decision.concurrency if decision.action == "ALLOW_PARALLEL" else 1
        concurrency = max(1, min(concurrency, len(tasks)))

        results: List[WaveResult] = []
        if concurrency == 1 or len(tasks) == 1:
            for task in tasks:
                res = self.run_worker(task.command, timeout_sec=task.timeout_sec, use_bwrap=use_bwrap)
                results.append(res)
                self.reaper.reap()
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as executor:
                futures = [executor.submit(self.run_worker, task.command, task.timeout_sec, use_bwrap) for task in tasks]
                for f in concurrent.futures.as_completed(futures):
                    try:
                        results.append(f.result())
                    except Exception as e:
                        results.append(WaveResult(command=[], exit_code=-1, stdout="", stderr=str(e), duration_ms=0.0))
            self.reaper.reap()

        return results
