"""TaintGuard for Muse 7: secret scrubber, case-insensitive command & path policy evaluation, and bwrap sandbox wrapper."""
import re
import shutil
from pathlib import Path
from typing import List, Tuple

SECRET_PATTERNS = [
    (re.compile(r"sk-[a-zA-Z0-9_\-]{20,}", re.IGNORECASE), "[REDACTED:OPENAI_KEY]"),
    (re.compile(r"ghp_[a-zA-Z0-9]{36}", re.IGNORECASE), "[REDACTED:GITHUB_PAT]"),
    (re.compile(r"github_pat_[a-zA-Z0-9_]{22,}", re.IGNORECASE), "[REDACTED:GITHUB_PAT_NEW]"),
    (re.compile(r"AIza[0-9A-Za-z-_]{35}", re.IGNORECASE), "[REDACTED:GOOGLE_API_KEY]"),
    (re.compile(r"AKIA[0-9A-Z]{16}", re.IGNORECASE), "[REDACTED:AWS_KEY]"),
    (re.compile(r"bearer\s+[a-zA-Z0-9_\-\.]{20,}", re.IGNORECASE), "[REDACTED:BEARER_TOKEN]"),
    (re.compile(r"-----BEGIN (?:RSA|PRIVATE) KEY-----.*?-----END (?:RSA|PRIVATE) KEY-----", re.DOTALL), "[REDACTED:PRIVATE_KEY]"),
]

class TaintGuard:
    def __init__(self, denied_commands: List[str] | None = None, protected_paths: List[str] | None = None):
        self.denied_commands = [d.lower() for d in (denied_commands or ["swapoff", "rm -rf /", "dd if=/dev/zero", "chmod 777 /"])]
        self.protected_paths = protected_paths or [".env", ".env.*", ".git/hooks", ".ssh/id_"]

    def scrub_secrets(self, text: str) -> str:
        scrubbed = text
        for pattern, replacement in SECRET_PATTERNS:
            scrubbed = pattern.sub(replacement, scrubbed)
        return scrubbed

    def evaluate_command(self, cmd_str: str) -> Tuple[bool, str]:
        cmd_lower = cmd_str.lower()
        for denied in self.denied_commands:
            if denied in cmd_lower:
                return False, f"Command contains denied pattern: {denied}"
        for prot in self.protected_paths:
            clean_prot = prot.replace(".*", "").replace("*", "").lower()
            if clean_prot and clean_prot in cmd_lower:
                return False, f"Command touches protected path pattern: {prot}"
        return True, "Command allowed"

    def wrap_with_bwrap(self, cmd: List[str], workspace_dir: Path, data_dir: Path) -> List[str]:
        if shutil.which("bwrap"):
            return [
                "bwrap",
                "--ro-bind", "/", "/",
                "--bind", str(workspace_dir), str(workspace_dir),
                "--bind", str(data_dir), str(data_dir),
                "--dev", "/dev",
                "--proc", "/proc",
                "--unshare-net",
                "--clearenv",
                "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin",
                "--setenv", "OMP_NUM_THREADS", "1",
                "--setenv", "OPENBLAS_NUM_THREADS", "1",
                "--setenv", "MKL_NUM_THREADS", "1",
                "--setenv", "HOME", str(Path.home()),
            ] + cmd
        return cmd
