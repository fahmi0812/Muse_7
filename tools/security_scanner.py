"""Defensive Security Scanner with Redaction & Unsafe Sink Detection."""
import os
import re
import math
from pathlib import Path
from typing import Any

def shannon_entropy(data: str) -> float:
    if not data:
        return 0.0
    entropy = 0.0
    length = len(data)
    counts = [0] * 256
    for c in data:
        counts[ord(c) % 256] += 1
    for count in counts:
        if count > 0:
            p = count / length
            entropy -= p * math.log2(p)
    return round(entropy, 3)

def redact_token(token: str) -> str:
    """Mask sensitive token while preserving format indicators."""
    if len(token) <= 8:
        return "****"
    return token[:4] + "*" * (len(token) - 8) + token[-4:]

def scan_path(target: Path, max_files: int = 500) -> dict[str, Any]:
    """Scan target path for secrets, high entropy tokens, unsafe sinks, and credential file exposures."""
    path = Path(target)
    if not path.exists():
        raise FileNotFoundError(f"Target path does not exist: {path}")

    files_scanned = 0
    findings: list[dict[str, Any]] = []
    
    # Risk counters
    critical_count = 0
    high_count = 0
    medium_count = 0
    low_count = 0

    # Patterns for static risky sinks
    python_sinks = [
        (re.compile(r"\beval\s*\("), "Python eval() sink execution"),
        (re.compile(r"\bexec\s*\("), "Python exec() sink execution"),
        (re.compile(r"\bos\.system\s*\("), "Python os.system() command execution"),
        (re.compile(r"shell\s*=\s*True"), "Subprocess execution with shell=True"),
        (re.compile(r"\bpickle\.loads\s*\("), "Unsafe pickle deserialization"),
        (re.compile(r"\byaml\.load\s*\((?!.*Loader\s*=\s*(yaml\.)?SafeLoader)"), "Unsafe YAML load without SafeLoader")
    ]

    js_sinks = [
        (re.compile(r"\beval\s*\("), "JavaScript eval() sink execution"),
        (re.compile(r"\bnew\s+Function\s*\("), "JavaScript new Function() execution"),
        (re.compile(r"\binnerHTML\s*="), "JavaScript innerHTML DOM assignment"),
        (re.compile(r"\bchild_process\.exec\s*\("), "Node.js child_process.exec() execution")
    ]

    bash_sinks = [
        (re.compile(r"curl\s+[^|]+\|\s*(bash|sh|zsh)"), "Remote curl piped to shell execution"),
        (re.compile(r"chmod\s+777"), "Overly permissive chmod 777")
    ]

    # Credential exposure patterns
    cred_filenames = re.compile(r"^(\.env(\..*)?|id_rsa|id_ed25519|.*\.pem)$")

    targets_to_scan = []
    if path.is_file():
        if path.suffix.lower() != ".pyc":
            targets_to_scan.append(path)
            files_scanned = 1
    elif path.is_dir():
        for root, dirs, files in os.walk(path):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git", "node_modules")]
            for file in files:
                if files_scanned >= max_files:
                    break
                if file.endswith(".pyc"):
                    continue
                targets_to_scan.append(Path(root) / file)
                files_scanned += 1

    for fp in targets_to_scan:
        if fp.is_dir():
            continue
        
        fname = fp.name
        # 1. Check credential exposure (DO NOT READ CONTENT)
        if cred_filenames.match(fname):
            try:
                st = fp.stat()
                perms = oct(st.st_mode)[-3:]
                critical_count += 1
                findings.append({
                    "file": str(fp),
                    "category": "credential_exposure",
                    "severity": "CRITICAL",
                    "description": f"Sensitive credential or environment file detected: {fname} (permissions: {perms}). Content was NOT read.",
                    "line": 0
                })
            except Exception:
                pass
            continue

        # 2. Read file content for static checks
        try:
            st = fp.stat()
            if st.st_size > 5 * 1024 * 1024:
                continue
            with open(fp, "rb") as f:
                header = f.read(4096)
            if b"\x00" in header:
                continue
            content = fp.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue

        suffix = fp.suffix.lower()
        lines = content.splitlines()

        for line_idx, line in enumerate(lines, 1):
            # Check sinks
            if suffix == ".py":
                for pat, desc in python_sinks:
                    if pat.search(line):
                        high_count += 1
                        findings.append({
                            "file": str(fp),
                            "line": line_idx,
                            "category": "unsafe_sink",
                            "severity": "HIGH",
                            "description": desc,
                            "snippet": line.strip()[:100]
                        })
            elif suffix in [".js", ".ts", ".jsx", ".tsx"]:
                for pat, desc in js_sinks:
                    if pat.search(line):
                        high_count += 1
                        findings.append({
                            "file": str(fp),
                            "line": line_idx,
                            "category": "unsafe_sink",
                            "severity": "HIGH",
                            "description": desc,
                            "snippet": line.strip()[:100]
                        })
            elif suffix in [".sh", ".bash"]:
                for pat, desc in bash_sinks:
                    if pat.search(line):
                        critical_count += 1
                        findings.append({
                            "file": str(fp),
                            "line": line_idx,
                            "category": "unsafe_sink",
                            "severity": "CRITICAL",
                            "description": desc,
                            "snippet": line.strip()[:100]
                        })

            # Check high entropy tokens / secrets
            words = line.split()
            for word in words:
                clean_w = word.strip("\"'`,;{}[]()")
                if len(clean_w) >= 20 and not clean_w.startswith("http://") and not clean_w.startswith("https://"):
                    ent = shannon_entropy(clean_w)
                    if ent >= 4.5:
                        medium_count += 1
                        redacted = redact_token(clean_w)
                        findings.append({
                            "file": str(fp),
                            "line": line_idx,
                            "category": "high_entropy_secret",
                            "severity": "MEDIUM",
                            "description": f"High entropy token detected (entropy={ent}): {redacted}",
                            "redacted_token": redacted
                        })

    # Compute risk score (0-100)
    risk_score = min(100.0, critical_count * 25.0 + high_count * 10.0 + medium_count * 3.0 + low_count * 1.0)

    return {
        "target": str(path.resolve()),
        "files_scanned": files_scanned,
        "risk_score": round(risk_score, 1),
        "summary": {
            "critical": critical_count,
            "high": high_count,
            "medium": medium_count,
            "low": low_count
        },
        "findings": findings
    }
