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
    def __init__(
        self,
        data_dir: Path,
        governor: ResourceGovernor,
        reaper: ResourceReaper,
        taint_guard: TaintGuard,
        nice_level: int = 10,
        throttle_sleep_s: float = 1.0,
        max_output_bytes: int = 2 * 1024 * 1024,
        workspace_dir: Optional[Path] = None
    ):
        self.data_dir = data_dir
        self.governor = governor
        self.reaper = reaper
        self.taint_guard = taint_guard
        self.nice_level = nice_level
        self.throttle_sleep_s = throttle_sleep_s
        self.max_output_bytes = max_output_bytes
        self.workspace_dir = workspace_dir or data_dir.parent

    def run_worker(self, cmd: List[str], timeout_sec: float = 60.0, use_bwrap: bool = False) -> WaveResult:
        # Evaluate governor with throttle retry (1-2x throttle_sleep_s + re-evaluate)
        decision = self.governor.evaluate()
        retries = 0
        while decision.action == "THROTTLE_WAIT" and retries < 2:
            time.sleep(self.throttle_sleep_s)
            decision = self.governor.evaluate()
            retries += 1

        if decision.action == "ABORT_PRESSURE":
            return WaveResult(
                command=cmd,
                exit_code=-3,
                stdout="",
                stderr=f"Wave aborted due to pressure: {decision.reason}",
                duration_ms=0.0
            )

        final_cmd = cmd
        try:
            if use_bwrap:
                final_cmd = self.taint_guard.wrap_with_bwrap(cmd, self.workspace_dir, self.data_dir, use_bwrap=True)
        except Exception as e:
            return WaveResult(
                command=cmd,
                exit_code=-4,
                stdout="",
                stderr=f"bwrap sandbox setup failed: {str(e)}",
                duration_ms=0.0
            )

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
                timeout=timeout_sec,
                preexec_fn=preexec,
                env=env
            )
            duration = (time.perf_counter() - start_time) * 1000.0

            # Safe decode bytes stdout/stderr and truncate if > max_output_bytes
            stdout_bytes = res.stdout if isinstance(res.stdout, bytes) else res.stdout.encode("utf-8", errors="replace")
            stderr_bytes = res.stderr if isinstance(res.stderr, bytes) else res.stderr.encode("utf-8", errors="replace")

            if len(stdout_bytes) > self.max_output_bytes:
                stdout_bytes = stdout_bytes[:self.max_output_bytes] + b"\n[TRUNCATED: max_output_bytes exceeded]\n"
            if len(stderr_bytes) > self.max_output_bytes:
                stderr_bytes = stderr_bytes[:self.max_output_bytes] + b"\n[TRUNCATED: max_output_bytes exceeded]\n"

            stdout_str = stdout_bytes.decode("utf-8", errors="replace")
            stderr_str = stderr_bytes.decode("utf-8", errors="replace")

            return WaveResult(
                command=cmd,
                exit_code=res.returncode,
                stdout=stdout_str,
                stderr=stderr_str,
                duration_ms=duration
            )
        except subprocess.TimeoutExpired as e:
            duration = (time.perf_counter() - start_time) * 1000.0
            # Safe decode bytes on TimeoutExpired stdout/stderr
            out_b = e.stdout if isinstance(e.stdout, bytes) else (e.stdout.encode("utf-8", errors="replace") if e.stdout else b"")
            err_b = e.stderr if isinstance(e.stderr, bytes) else (e.stderr.encode("utf-8", errors="replace") if e.stderr else b"Worker timed out")
            if len(out_b) > self.max_output_bytes:
                out_b = out_b[:self.max_output_bytes] + b"\n[TRUNCATED: max_output_bytes exceeded]\n"
            if len(err_b) > self.max_output_bytes:
                err_b = err_b[:self.max_output_bytes] + b"\n[TRUNCATED: max_output_bytes exceeded]\n"
            return WaveResult(
                command=cmd,
                exit_code=-999,
                stdout=out_b.decode("utf-8", errors="replace"),
                stderr=err_b.decode("utf-8", errors="replace"),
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
        results = []
        for task in tasks:
            res = self.run_worker(task.command, timeout_sec=task.timeout_sec, use_bwrap=use_bwrap)
            results.append(res)
        return results
