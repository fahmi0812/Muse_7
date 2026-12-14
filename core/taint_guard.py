"""TaintGuard for Muse 7: secret scrubber, robust boundary command & path policy evaluation, and fail-closed bwrap sandbox."""
import os
import re
import shlex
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
        self.denied_commands = [d.lower() for d in (denied_commands or ["swapoff", "dd if=/dev/zero", "chmod 777 /"])]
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

        if re.search(r'\bswapoff\b', cmd_lower):
            return False, "Command contains denied pattern: swapoff"
        
        # rm root regex check: rm -rf /, rm -fr /, rm -r -f /
        if re.search(r'\brm\b\s+(?:-[a-z]*r[a-z]*f[a-z]*|-[a-z]*f[a-z]*r[a-z]*|-r\s+-f|-f\s+-r)\s+(?:/|\s*$|\s+/)(?:\s|$)', cmd_lower) or re.search(r'\brm\b\s+-[rf]+\s+/\s*$', cmd_lower):
            return False, "Command contains denied pattern: rm -rf /"

        rm_match = re.search(r'\brm\b\s+.*?\s+([/\w\.\-\~]+)', cmd_str)
        if rm_match:
            t = rm_match.group(1).strip().strip('"\'')
            if t in ("/", "/.") or (t.startswith("/") and len(Path(t).parts) == 1):
                if re.search(r'\b-[a-z]*[rf][a-z]*\b', cmd_lower):
                    return False, "Command contains denied pattern: rm -rf /"

        if re.search(r'\bdd\b.*?\bif\s*=\s*/dev/zero\b', cmd_lower):
            return False, "Command contains denied pattern: dd if=/dev/zero"

        if re.search(r'\bchmod\b\s+(?:[0-7]{3,4}\s+)?/\s*$', cmd_lower) or re.search(r'\bchmod\b\s+0?777\b\s+/\s*$', cmd_lower):
            return False, "Command contains denied pattern: chmod 777 /"

        # Per-token protected_paths check with shlex.split and fallback, stripping comment `# ...`
        cleaned_cmd = cmd_str
        if "#" in cleaned_cmd:
            cleaned_cmd = cleaned_cmd.split("#", 1)[0]

        try:
            tokens = shlex.split(cleaned_cmd)
        except Exception:
            tokens = cleaned_cmd.split()

        allowed_exceptions = {".env.example", ".env.sample", ".env.template", "setup.env.sh"}
        protected_variants: List[str] = []
        for prot in self.protected_paths:
            raw = prot.strip()
            if not raw or raw in (".env", ".env.*"):
                continue
            raw_clean = raw.rstrip("/") if raw != "/" else "/"
            if raw_clean not in protected_variants:
                protected_variants.append(raw_clean)
            if raw_clean.startswith("~/"):
                no_tilde = raw_clean[2:]
                if no_tilde and no_tilde not in protected_variants:
                    protected_variants.append(no_tilde)
            expanded = os.path.expanduser(raw_clean).rstrip("/")
            if expanded and expanded not in protected_variants:
                protected_variants.append(expanded)

        for tok in tokens:
            tok_clean = tok.strip("\"'")
            tok_base = Path(tok_clean).name.lower()
            if tok_base == ".env":
                if cmd_lower.startswith("cp ") and (".env.example" in cmd_lower or ".env.sample" in cmd_lower or ".env.template" in cmd_lower):
                    continue
                return False, f"Command touches protected path token: {tok}"
            if tok_base.startswith(".env."):
                if tok_base not in allowed_exceptions:
                    return False, f"Command touches protected path token: {tok}"
            if ".ssh/id_" in tok_clean or ".git/hooks" in tok_clean:
                return False, f"Command touches protected path: {tok}"

            tok_expanded = os.path.expanduser(tok_clean) if tok_clean.startswith("~") else tok_clean

            for variant in protected_variants:
                if variant in tok_clean or variant in tok_expanded:
                    return False, f"Command touches protected path: {tok}"

        return True, "Command allowed"

    def wrap_with_bwrap(self, cmd: List[str], workspace_dir: Path, data_dir: Path, use_bwrap: bool = True) -> List[str]:
        if use_bwrap and not shutil.which("bwrap"):
            raise RuntimeError("bwrap binary not found (fail-closed)")
        
        if use_bwrap:
            bwrap_bin = "bwrap"
            ws_resolved = workspace_dir.resolve()
            data_resolved = data_dir.resolve()
            return [
                bwrap_bin,
                "--ro-bind", "/", "/",
                "--bind", str(ws_resolved), str(ws_resolved),
                "--bind", str(data_resolved), str(data_resolved),
                "--dev", "/dev",
                "--proc", "/proc",
                "--unshare-net",
                "--clearenv",
                "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin",
                "--setenv", "MUSE7_DATA_DIR", str(data_resolved),
                "--setenv", "OMP_NUM_THREADS", "1",
                "--setenv", "OPENBLAS_NUM_THREADS", "1",
                "--setenv", "MKL_NUM_THREADS", "1",
                "--setenv", "HOME", str(Path.home()),
            ] + cmd
        return cmd
