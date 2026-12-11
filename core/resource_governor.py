"""Resource Governor for Muse 7: parses /proc/meminfo and /proc/pressure/memory."""
import os
import resource
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Tuple

@dataclass
class GovDecision:
    action: str  # ALLOW_PARALLEL, SERIAL_ONLY, THROTTLE_WAIT, ABORT_PRESSURE
    concurrency: int
    reason: str
    mem_available_mib: float
    psi_some_avg10: float
    swap_usage_pct: float
    self_rss_mib: float

class ResourceGovernor:
    def __init__(self, limits: dict | None = None):
        self.limits = limits or {
            "mem_abort_mib": 150,
            "mem_throttle_mib": 300,
            "mem_serial_mib": 600,
            "balloon_caution_mib": 4096,
            "psi_some_abort": 40.0,
            "psi_some_throttle": 15.0,
            "psi_some_serial": 3.0,
            "swap_abort_pct": 85.0,
            "max_parallel_workers": 3
        }

    def get_self_rss_mib(self) -> float:
        try:
            usage = resource.getrusage(resource.RUSAGE_SELF)
            # ru_maxrss is in KB on Linux, bytes on macOS
            rss_kb = usage.ru_maxrss
            if os.uname().sysname == "Darwin":
                return rss_kb / (1024 * 1024)
            return rss_kb / 1024.0
        except Exception:
            return 0.0

    def parse_meminfo(self) -> Dict[str, float]:
        info: Dict[str, float] = {}
        try:
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    parts = line.split(":")
                    if len(parts) == 2:
                        key = parts[0].strip()
                        val_str = parts[1].strip().split()[0]
                        info[key] = float(val_str) / 1024.0  # MiB
        except Exception:
            info["MemAvailable"] = 4096.0
            info["MemTotal"] = 8192.0
            info["SwapTotal"] = 2048.0
            info["SwapFree"] = 1024.0
        return info

    def parse_psi_memory(self) -> float:
        try:
            with open("/proc/pressure/memory", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("some"):
                        # some avg10=0.00 avg60=0.00 avg300=0.00 total=0
                        parts = line.split()
                        for p in parts:
                            if p.startswith("avg10="):
                                return float(p.split("=")[1])
        except Exception:
            pass
        return 0.0

    def evaluate(self) -> GovDecision:
        mem = self.parse_meminfo()
        avail = mem.get("MemAvailable", 4096.0)
        total = mem.get("MemTotal", 8192.0)
        swap_total = mem.get("SwapTotal", 2048.0)
        swap_free = mem.get("SwapFree", 1024.0)
        swap_used = max(0.0, swap_total - swap_free)
        swap_pct = (swap_used / swap_total * 100.0) if swap_total > 0 else 0.0
        balloon = mem.get("Balloon", 0.0)

        psi = self.parse_psi_memory()
        self_rss = self.get_self_rss_mib()

        # Decision thresholds
        if avail < self.limits["mem_abort_mib"] or psi >= self.limits["psi_some_abort"] or swap_pct >= self.limits["swap_abort_pct"]:
            return GovDecision(
                action="ABORT_PRESSURE",
                concurrency=0,
                reason=f"Critical memory pressure: MemAvailable={avail:.1f}MiB, PSI={psi:.2f}%, SwapUsage={swap_pct:.1f}%",
                mem_available_mib=avail,
                psi_some_avg10=psi,
                swap_usage_pct=swap_pct,
                self_rss_mib=self_rss
            )

        if avail < self.limits["mem_throttle_mib"] or psi >= self.limits["psi_some_throttle"]:
            return GovDecision(
                action="THROTTLE_WAIT",
                concurrency=1,
                reason=f"High memory pressure: MemAvailable={avail:.1f}MiB, PSI={psi:.2f}%",
                mem_available_mib=avail,
                psi_some_avg10=psi,
                swap_usage_pct=swap_pct,
                self_rss_mib=self_rss
            )

        if avail < self.limits["mem_serial_mib"] or balloon > self.limits["balloon_caution_mib"] or psi >= self.limits["psi_some_serial"]:
            return GovDecision(
                action="SERIAL_ONLY",
                concurrency=1,
                reason=f"Moderate pressure / Balloon active ({balloon:.0f}MiB): MemAvailable={avail:.1f}MiB",
                mem_available_mib=avail,
                psi_some_avg10=psi,
                swap_usage_pct=swap_pct,
                self_rss_mib=self_rss
            )

        return GovDecision(
            action="ALLOW_PARALLEL",
            concurrency=self.limits["max_parallel_workers"],
            reason=f"Healthy memory state: MemAvailable={avail:.1f}MiB, PSI={psi:.2f}%",
            mem_available_mib=avail,
            psi_some_avg10=psi,
            swap_usage_pct=swap_pct,
            self_rss_mib=self_rss
        )
