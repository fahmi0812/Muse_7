"""FactGate for Muse 7: SQLite evidence ledger, anti-forgery, anti-laundering, & SHA-256 witness verification."""
import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from core.db import connect_db

COMMAND_KIND_RANK: Dict[str, int] = {"other": 1, "test": 2}

_SHELL_NAMES: Set[str] = {"sh", "bash", "dash", "zsh", "ksh", "ash"}
_TRIVIAL_COMMANDS: Set[str] = {
    "rg", "grep", "egrep", "fgrep", "cat", "head", "tail",
    "ls", "find", "echo", "printf", "true", ":", "pwd", "which",
}
_INTERPRETERS: Set[str] = {
    "node", "nodejs", "perl", "ruby", "php", "lua", "bun", "deno",
    "sh", "bash", "dash", "zsh", "ksh", "ash",
}
_PYTHON_NAME_RE = re.compile(r"^python\d*(?:\.\d+)*$")
_PYTHON_ARG_FLAGS: Set[str] = {"-W", "-X", "-Q", "--check-hash-based-pycs"}
_TEST_RUNNERS: Set[str] = {"pytest", "py.test", "nose2", "vitest", "jest"}
_TEST_PYTHON_MODULES: Set[str] = {"unittest", "pytest", "nose2"}
_ZERO_EXIT_ARG_RE = re.compile(r"^(?:0+|\$\(\(\s*0+\s*\)\))$")
_MAX_SHELL_DEPTH = 4


def _is_python_prog(prog: str) -> bool:
    return prog == "python" or bool(_PYTHON_NAME_RE.match(prog))


def _split_env_string(raw: str, rest: List[str]) -> List[str]:
    import shlex
    try:
        tokens = shlex.split(raw)
    except ValueError:
        tokens = raw.split()
    while tokens and "=" in tokens[0] and not tokens[0].startswith("=") and "/" not in tokens[0].split("=", 1)[0]:
        tokens.pop(0)
    return tokens + rest


def _unwrap_command_prefixes(cmd_args: List[str]) -> List[str]:
    """Unwrap common wrapper prefixes (env, nice, timeout, bwrap ... --) to reveal the underlying command."""
    args = list(cmd_args)
    while args:
        prog = os.path.basename(args[0])
        if prog == "env":
            i = 1
            split_extra: Optional[List[str]] = None
            while i < len(args):
                tok = args[i]
                if tok == "--":
                    i += 1
                    break
                if tok in ("-S", "--split-string") and i + 1 < len(args):
                    split_extra = _split_env_string(args[i + 1], args[i + 2:])
                    break
                if tok.startswith("-S") and len(tok) > 2:
                    split_extra = _split_env_string(tok[2:], args[i + 1:])
                    break
                if tok.startswith("--split-string="):
                    split_extra = _split_env_string(tok.split("=", 1)[1], args[i + 1:])
                    break
                if tok in ("-u", "--unset", "-C", "--chdir") and i + 1 < len(args):
                    i += 2
                    continue
                if tok.startswith("-"):
                    i += 1
                    continue
                if "=" in tok and not tok.startswith("=") and "/" not in tok.split("=", 1)[0]:
                    i += 1
                    continue
                break
            args = split_extra if split_extra is not None else args[i:]
            continue

        if prog == "nice":
            i = 1
            while i < len(args):
                tok = args[i]
                if tok == "--":
                    i += 1
                    break
                if tok in ("-n", "--adjustment") and i + 1 < len(args):
                    i += 2
                    continue
                if tok.startswith("--adjustment="):
                    i += 1
                    continue
                if tok.startswith("-"):
                    i += 1
                    continue
                break
            args = args[i:]
            continue

        if prog == "timeout":
            i = 1
            seen_end_opts = False
            while i < len(args):
                tok = args[i]
                if not seen_end_opts and tok == "--":
                    seen_end_opts = True
                    i += 1
                    continue
                if not seen_end_opts and tok in ("-k", "--kill-after", "-s", "--signal") and i + 1 < len(args):
                    i += 2
                    continue
                if not seen_end_opts and tok.startswith("-"):
                    i += 1
                    continue
                # First non-option token is the duration argument.
                i += 1
                break
            args = args[i:]
            continue

        if prog == "exec":
            i = 1
            while i < len(args):
                tok = args[i]
                if tok == "--":
                    i += 1
                    break
                if tok == "-a" and i + 1 < len(args):
                    i += 2
                    continue
                if tok.startswith("-"):
                    i += 1
                    continue
                break
            args = args[i:]
            continue

        if prog == "bwrap":
            if "--" in args[1:]:
                idx = args.index("--", 1)
                args = args[idx + 1:]
                continue
            break

        break
    return args


def _extract_shell_c_payload(cmd_args: List[str]) -> Optional[Tuple[List[str], str]]:
    """If cmd_args invokes a POSIX shell with -c (including combined flags), return (shell_flags, payload)."""
    args = _unwrap_command_prefixes(cmd_args)
    if not args:
        return None
    prog = os.path.basename(args[0])
    if prog not in _SHELL_NAMES:
        return None

    shell_flags: List[str] = []
    i = 1
    while i < len(args):
        tok = args[i]
        if tok == "--":
            return None
        if tok in ("-o", "+o") and i + 1 < len(args):
            shell_flags.append(f"{tok} {args[i + 1]}")
            i += 2
            continue
        if tok.startswith("-") and not tok.startswith("--") and len(tok) > 1:
            flags_body = tok[1:]
            if "c" in flags_body:
                if i + 1 < len(args):
                    return shell_flags, args[i + 1]
                return None
            if "o" in flags_body and i + 1 < len(args):
                shell_flags.append(f"-o {args[i + 1]}")
                i += 2
                continue
            shell_flags.append(tok)
            i += 1
            continue
        if tok.startswith("--"):
            shell_flags.append(tok)
            i += 1
            continue
        return None
    return None


def _tokenize_shell_payload(payload: str) -> List[Tuple[str, str]]:
    """Tokenize a shell -c payload into ('OP', op) and ('WORD', word) tokens, respecting quotes."""
    tokens: List[Tuple[str, str]] = []
    n = len(payload)
    i = 0
    while i < n:
        ch = payload[i]
        if ch in (" ", "\t", "\r"):
            i += 1
            continue
        if ch == "\n":
            tokens.append(("OP", "\n"))
            i += 1
            continue
        if ch == "#":
            # Comment until newline
            while i < n and payload[i] != "\n":
                i += 1
            continue
        if payload.startswith("||", i):
            tokens.append(("OP", "||"))
            i += 2
            continue
        if payload.startswith("&&", i):
            tokens.append(("OP", "&&"))
            i += 2
            continue
        if payload.startswith("|&", i):
            tokens.append(("OP", "|&"))
            i += 2
            continue
        if ch in ("|", ";", "&", "(", ")"):
            tokens.append(("OP", ch))
            i += 1
            continue

        # Read a shell word (handling single/double quotes, $(...) / $((...)), and backslash escapes)
        buf: List[str] = []
        while i < n:
            c = payload[i]
            if c in (" ", "\t", "\r", "\n", "|", ";", "&", "(", ")"):
                break
            if c == "$" and i + 1 < n and payload[i + 1] == "(":
                buf.append("$(")
                i += 2
                depth = 1
                while i < n and depth > 0:
                    sc = payload[i]
                    if sc == "\\":
                        if i + 1 < n:
                            buf.append(payload[i:i + 2])
                            i += 2
                        else:
                            buf.append(sc)
                            i += 1
                        continue
                    if sc == "'":
                        buf.append(sc)
                        i += 1
                        while i < n and payload[i] != "'":
                            buf.append(payload[i])
                            i += 1
                        if i < n:
                            buf.append(payload[i])
                            i += 1
                        continue
                    if sc == '"':
                        buf.append(sc)
                        i += 1
                        while i < n and payload[i] != '"':
                            if payload[i] == "\\" and i + 1 < n:
                                buf.append(payload[i:i + 2])
                                i += 2
                            else:
                                buf.append(payload[i])
                                i += 1
                        if i < n:
                            buf.append(payload[i])
                            i += 1
                        continue
                    if sc == "(":
                        depth += 1
                    elif sc == ")":
                        depth -= 1
                    buf.append(sc)
                    i += 1
                continue
            if c == "\\":
                if i + 1 < n:
                    buf.append(payload[i + 1])
                    i += 2
                else:
                    i += 1
                continue
            if c == "'":
                i += 1
                while i < n and payload[i] != "'":
                    buf.append(payload[i])
                    i += 1
                if i < n:
                    i += 1
                continue
            if c == '"':
                i += 1
                while i < n and payload[i] != '"':
                    if payload[i] == "\\" and i + 1 < n and payload[i + 1] in ('"', "\\", "$", "`", "\n"):
                        buf.append(payload[i + 1])
                        i += 2
                    else:
                        buf.append(payload[i])
                        i += 1
                if i < n:
                    i += 1
                continue
            buf.append(c)
            i += 1
        tokens.append(("WORD", "".join(buf)))
    return tokens


def _split_shell_statements(tokens: List[Tuple[str, str]]) -> List[Tuple[Optional[str], List[str], Optional[str]]]:
    """Split shell tokens into (preceding_op, words, trailing_op) statements."""
    statements: List[Tuple[Optional[str], List[str], Optional[str]]] = []
    cur_words: List[str] = []
    prev_op: Optional[str] = None
    for kind, val in tokens:
        if kind == "OP":
            if val == "(":
                if cur_words:
                    statements.append((prev_op, cur_words, None))
                    cur_words = []
                    prev_op = None
                continue
            if val == ")":
                if cur_words:
                    statements.append((prev_op, cur_words, None))
                    cur_words = []
                prev_op = None
                continue
            statements.append((prev_op, cur_words, val))
            cur_words = []
            prev_op = val
        else:
            cur_words.append(val)
    if cur_words or prev_op is not None:
        statements.append((prev_op, cur_words, None))
    return statements


def _update_pipefail_state(words: List[str], pipefail_active: bool, pipefail_disabled: bool) -> Tuple[bool, bool]:
    """Update pipefail state if statement invokes `set` with `-o pipefail` or `+o pipefail`."""
    if not words or words[0] != "set":
        return pipefail_active, pipefail_disabled
    for idx in range(1, len(words) - 1):
        flag = words[idx]
        opt = words[idx + 1]
        if opt != "pipefail":
            continue
        if flag.startswith("-") and not flag.startswith("--") and "o" in flag[1:]:
            pipefail_active = True
        elif flag.startswith("+") and "o" in flag[1:]:
            pipefail_active = False
            pipefail_disabled = True
    return pipefail_active, pipefail_disabled


def detect_command_forgery(cmd_args: List[str], _depth: int = 0) -> Optional[str]:
    """Detect shell exit-code masking, negation, background wait, or un-pipefailed pipes in shell -c commands."""
    if _depth > _MAX_SHELL_DEPTH:
        return "Nested shell -c depth exceeded maximum limit"
    extracted = _extract_shell_c_payload(cmd_args)
    if extracted is None:
        return None
    shell_flags, payload = extracted

    pipefail_active = False
    pipefail_disabled = False
    for sf in shell_flags:
        if sf == "-o pipefail":
            pipefail_active = True
        elif sf == "+o pipefail":
            pipefail_active = False
            pipefail_disabled = True

    tokens = _tokenize_shell_payload(payload)
    statements = _split_shell_statements(tokens)

    saw_background = False
    saw_pipe = False
    has_wait_after_bg = False

    for prev_op, words, trailing_op in statements:
        pipefail_active, pipefail_disabled = _update_pipefail_state(words, pipefail_active, pipefail_disabled)

        if words:
            head = words[0]
            # Negation `! <cmd>`
            if head == "!" and len(words) >= 2:
                return "Pipeline negation '! <cmd>' masks command exit status"

            # Zero-exit forms anywhere (e.g., `exit 00`, `exit $((0))`)
            if head == "exit" and len(words) >= 2:
                arg = words[1]
                if arg != "0" and _ZERO_EXIT_ARG_RE.match(arg):
                    return f"Obfuscated zero exit '{head} {arg}' masks command exit status"

            # Masking following `||`, `;`, or `\n`
            if prev_op == "||":
                if head in ("true", ":", "echo"):
                    return f"Exit-code masking with '|| {head}'"
                if head in ("exit", "return") and (len(words) == 1 or _ZERO_EXIT_ARG_RE.match(words[1])):
                    arg = words[1] if len(words) > 1 else ""
                    return f"Exit-code masking with '|| {head} {arg}'".strip()
            elif prev_op in (";", "\n"):
                if head in ("true", ":"):
                    return f"Exit-code masking with '{repr(prev_op)[1:-1]} {head}'"
                if prev_op == ";" and head == "echo":
                    return "Exit-code masking with '; echo'"
                if head == "exit" and len(words) >= 2 and _ZERO_EXIT_ARG_RE.match(words[1]):
                    return f"Exit-code masking with '{repr(prev_op)[1:-1]} exit {words[1]}'"

            if saw_background and head == "wait":
                has_wait_after_bg = True

            if _extract_shell_c_payload(words) is not None:
                nested_err = detect_command_forgery(words, _depth=_depth + 1)
                if nested_err is not None:
                    return nested_err

        if trailing_op == "&":
            saw_background = True

        if trailing_op in ("|", "|&"):
            saw_pipe = True
            if not pipefail_active:
                return "Shell pipe '|' without active pipefail before first pipe"

    if saw_background and has_wait_after_bg:
        return "Background execution '& wait' masks command exit status"
    if saw_pipe and pipefail_disabled:
        return "Shell pipe '|' used with pipefail disabled via 'set +o pipefail'"

    return None


def _is_single_trivial_command(args: List[str]) -> Tuple[bool, str]:
    """Check whether a single (non-shell-c) unwrapped command is read-only/trivial or inline interpreter."""
    if not args:
        return True, "Empty command cannot attest evidence"
    prog = os.path.basename(args[0])
    if prog in _TRIVIAL_COMMANDS:
        return True, f"Read-only/trivial command '{prog}' cannot attest evidence"

    is_py = _is_python_prog(prog)
    if is_py or prog in _INTERPRETERS:
        i = 1
        while i < len(args):
            tok = args[i]
            if tok == "--":
                break
            if is_py:
                if tok in _PYTHON_ARG_FLAGS and i + 1 < len(args):
                    i += 2
                    continue
                if tok.startswith(("-W", "-X", "-Q")) and len(tok) > 2:
                    i += 1
                    continue
                if tok.startswith("--check-hash-based-pycs="):
                    i += 1
                    continue
                if tok in ("--version", "-V"):
                    return True, f"Interpreter version flag '{prog} {tok}' cannot attest evidence"
                if tok == "-m" or tok.startswith("-m"):
                    break
                if tok == "-c" or (tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:]):
                    return True, f"Inline interpreter execution '{prog} -c' cannot attest evidence"
                if tok.startswith("-"):
                    i += 1
                    continue
                break
            else:
                if tok in ("--version", "-V"):
                    return True, f"Interpreter version flag '{prog} {tok}' cannot attest evidence"
                if prog in ("node", "nodejs", "bun"):
                    if (
                        tok in ("-e", "--eval", "-p", "--print")
                        or tok.startswith(("--eval=", "--print=", "-e", "-p"))
                    ):
                        return True, f"Inline interpreter execution '{prog} {tok}' cannot attest evidence"
                elif prog == "perl":
                    if tok.startswith(("-M", "-m", "-I", "-C", "-x", "-i", "-0", "-F")):
                        i += 1
                        continue
                    if (
                        tok in ("-e", "-E")
                        or (tok.startswith("-") and not tok.startswith("--") and ("e" in tok[1:] or "E" in tok[1:]))
                    ):
                        return True, f"Inline interpreter execution '{prog} {tok}' cannot attest evidence"
                elif prog == "ruby":
                    if tok.startswith(("-r", "-I", "-K", "-F", "-C", "-E")):
                        i += 1
                        continue
                    if (
                        tok == "-e"
                        or (tok.startswith("-") and not tok.startswith("--") and "e" in tok[1:])
                    ):
                        return True, f"Inline interpreter execution '{prog} {tok}' cannot attest evidence"
                elif prog == "php":
                    if tok == "-r" or tok.startswith("-r"):
                        return True, f"Inline interpreter execution '{prog} -r' cannot attest evidence"
                elif prog == "lua":
                    if tok == "-e" or tok.startswith("-e"):
                        return True, f"Inline interpreter execution '{prog} -e' cannot attest evidence"
                if tok.startswith("-"):
                    i += 1
                    continue
                if prog == "deno" and tok == "eval":
                    return True, "Inline interpreter execution 'deno eval' cannot attest evidence"
                break

    return False, ""


def is_trivial_command(cmd_args: List[str], _depth: int = 0) -> Tuple[bool, str]:
    """Reject read-only/trivial commands, interpreter --version/-V, and inline interpreter execution."""
    if _depth > _MAX_SHELL_DEPTH:
        return True, "Nested shell -c depth exceeded maximum limit"
    args = _unwrap_command_prefixes(cmd_args)
    if not args:
        return True, "Empty command cannot attest evidence"

    extracted = _extract_shell_c_payload(args)
    if extracted is not None:
        _, payload = extracted
        tokens = _tokenize_shell_payload(payload)
        statements = _split_shell_statements(tokens)
        last_reason = "Empty shell payload cannot attest evidence"
        has_substantive = False
        for _, words, _ in statements:
            if not words or words[0] == "set":
                continue
            has_substantive = True
            sub_args = _unwrap_command_prefixes(words)
            if _extract_shell_c_payload(sub_args) is not None:
                triv, msg = is_trivial_command(sub_args, _depth=_depth + 1)
            else:
                triv, msg = _is_single_trivial_command(sub_args)
            if not triv:
                return False, ""
            last_reason = msg
        return True, last_reason if has_substantive else "Shell command has no verifiable action"

    return _is_single_trivial_command(args)


def _classify_single_command(args: List[str]) -> str:
    """Classify a single unwrapped command into 'test' or 'other'."""
    if not args:
        return "other"
    prog = os.path.basename(args[0])

    if _is_python_prog(prog):
        i = 1
        while i < len(args):
            tok = args[i]
            if tok == "--" or tok == "-c":
                break
            if tok in _PYTHON_ARG_FLAGS and i + 1 < len(args):
                i += 2
                continue
            if tok.startswith(("-W", "-X", "-Q")) and len(tok) > 2:
                i += 1
                continue
            if tok == "-m" and i + 1 < len(args):
                mod = args[i + 1].split(".", 1)[0]
                return "test" if mod in _TEST_PYTHON_MODULES else "other"
            if tok.startswith("-m") and len(tok) > 2:
                mod = tok[2:].split(".", 1)[0]
                return "test" if mod in _TEST_PYTHON_MODULES else "other"
            if tok.startswith("-"):
                i += 1
                continue
            if os.path.basename(tok) in _TEST_RUNNERS:
                return "test"
            return "other"
        return "other"

    if prog in _TEST_RUNNERS:
        return "test"

    if prog in ("npm", "bun", "pnpm", "yarn"):
        if len(args) >= 2 and args[1] == "test":
            return "test"
        if len(args) >= 3 and args[1] == "run" and args[2] == "test":
            return "test"
        return "other"

    if prog in ("node", "nodejs"):
        for tok in args[1:]:
            if tok == "--":
                break
            if tok == "--test":
                return "test"
        return "other"

    if prog in ("cargo", "go") and len(args) >= 2 and args[1] == "test":
        return "test"

    return "other"


def classify_command(cmd_args: List[str], _depth: int = 0) -> str:
    """Classify command into 'test' or 'other', unwrapping prefixes, Python flags, and shell -c."""
    if _depth > _MAX_SHELL_DEPTH:
        return "other"
    args = _unwrap_command_prefixes(cmd_args)
    if not args:
        return "other"

    extracted = _extract_shell_c_payload(args)
    if extracted is not None:
        _, payload = extracted
        tokens = _tokenize_shell_payload(payload)
        statements = _split_shell_statements(tokens)
        for _, words, _ in statements:
            if not words or words[0] == "set":
                continue
            sub_args = _unwrap_command_prefixes(words)
            kind = (
                classify_command(sub_args, _depth=_depth + 1)
                if _extract_shell_c_payload(sub_args) is not None
                else _classify_single_command(sub_args)
            )
            if kind == "test":
                return "test"
        return "other"

    return _classify_single_command(args)


def _validate_command_kind(command_kind: str) -> str:
    if command_kind not in COMMAND_KIND_RANK:
        raise ValueError(f"Unknown command_kind: {command_kind}")
    return command_kind


class FactGate:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return connect_db(self.db_path)

    def _init_db(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS evidence_ledger (
                    evidence_id TEXT PRIMARY KEY,
                    task_name TEXT NOT NULL,
                    status TEXT NOT NULL, -- ATTESTED, STALE, FAILED, BLOCKED
                    stdout_sha256 TEXT NOT NULL,
                    watched_files_json TEXT NOT NULL,
                    command_kind TEXT NOT NULL DEFAULT 'other',
                    timestamp REAL NOT NULL
                );
            """)
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(evidence_ledger);").fetchall()
            }
            if "command_kind" not in cols:
                conn.execute(
                    "ALTER TABLE evidence_ledger ADD COLUMN command_kind TEXT NOT NULL DEFAULT 'other';"
                )
            conn.commit()

    def compute_sha256(self, content: str | bytes) -> str:
        sha = hashlib.sha256()
        if isinstance(content, str):
            content = content.encode("utf-8")
        sha.update(content)
        return sha.hexdigest()

    def compute_file_sha256(self, path: Path) -> str:
        sha = hashlib.sha256()
        try:
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    sha.update(chunk)
            return sha.hexdigest()
        except Exception:
            return "MISSING"

    def can_attest(self, evidence_id: str, command_kind: str) -> Tuple[bool, str]:
        """Check monotonic high-watermark before running a gated command for evidence_id."""
        _validate_command_kind(command_kind)
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT status, command_kind FROM evidence_ledger WHERE evidence_id = ?;",
                (evidence_id,),
            ).fetchone()
            if not row:
                return True, f"New evidence '{evidence_id}' allowed with command_kind='{command_kind}'"

            raw_kind = row["command_kind"]
            existing_kind = raw_kind if raw_kind in COMMAND_KIND_RANK else "other"
            if COMMAND_KIND_RANK[command_kind] < COMMAND_KIND_RANK[existing_kind]:
                return (
                    False,
                    f"Evidence '{evidence_id}' has high-watermark '{existing_kind}' "
                    f"(status={row['status']}); cannot attest with weaker '{command_kind}'",
                )
            return True, f"Evidence '{evidence_id}' allowed with command_kind='{command_kind}'"

    def record_evidence(
        self,
        evidence_id: str,
        task_name: str,
        status: str,
        stdout: str,
        watched_paths: List[Path],
        command_kind: str = "other",
    ) -> Dict[str, str]:
        _validate_command_kind(command_kind)
        stdout_hash = self.compute_sha256(stdout)
        file_hashes = {str(p): self.compute_file_sha256(p) for p in watched_paths}
        files_json = json.dumps(file_hashes)
        ts = time.time()

        with closing(self._connect()) as conn:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            try:
                row = conn.execute(
                    "SELECT command_kind FROM evidence_ledger WHERE evidence_id = ?;",
                    (evidence_id,),
                ).fetchone()
                existing_kind = "other"
                if row and row["command_kind"] in COMMAND_KIND_RANK:
                    existing_kind = row["command_kind"]

                if (
                    row is not None
                    and status == "ATTESTED"
                    and COMMAND_KIND_RANK[command_kind] < COMMAND_KIND_RANK[existing_kind]
                ):
                    conn.execute("ROLLBACK;")
                    raise ValueError(
                        f"Anti-laundering violation: cannot record ATTESTED with '{command_kind}' "
                        f"for '{evidence_id}' when watermark is '{existing_kind}'"
                    )

                stored_kind = (
                    existing_kind
                    if row is not None and COMMAND_KIND_RANK[existing_kind] > COMMAND_KIND_RANK[command_kind]
                    else command_kind
                )

                conn.execute(
                    """
                    INSERT INTO evidence_ledger
                        (evidence_id, task_name, status, stdout_sha256, watched_files_json, command_kind, timestamp)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(evidence_id) DO UPDATE SET
                        task_name = excluded.task_name,
                        status = excluded.status,
                        stdout_sha256 = excluded.stdout_sha256,
                        watched_files_json = excluded.watched_files_json,
                        command_kind = excluded.command_kind,
                        timestamp = excluded.timestamp;
                    """,
                    (evidence_id, task_name, status, stdout_hash, files_json, stored_kind, ts),
                )
                conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
                raise

        return {
            "evidence_id": evidence_id,
            "status": status,
            "stdout_sha256": stdout_hash,
            "files_checked": str(len(watched_paths)),
            "command_kind": stored_kind,
        }

    def _verify_row(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Tuple[str, str, bool]:
        """Verify watched files for one row on an already-open connection."""
        file_hashes: Dict[str, str] = json.loads(row["watched_files_json"])
        for p_str, expected_hash in file_hashes.items():
            current_hash = self.compute_file_sha256(Path(p_str))
            if current_hash != expected_hash:
                changed = row["status"] != "STALE"
                if changed:
                    conn.execute(
                        "UPDATE evidence_ledger SET status = 'STALE' WHERE evidence_id = ?;",
                        (row["evidence_id"],),
                    )
                return "STALE", f"File {p_str} modified (hash mismatch)", changed
        return row["status"], "Witness verified successfully", False

    def verify_witness(self, evidence_id: str) -> Tuple[str, str]:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT evidence_id, task_name, status, stdout_sha256, watched_files_json "
                "FROM evidence_ledger WHERE evidence_id = ?;",
                (evidence_id,),
            ).fetchone()
            if not row:
                return "NOT_FOUND", f"Evidence {evidence_id} not found in ledger"
            status, msg, changed = self._verify_row(conn, row)
            if changed:
                conn.commit()
            return status, msg

    def verify_all(self) -> List[Tuple[str, str]]:
        results: List[Tuple[str, str]] = []
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT evidence_id, task_name, status, stdout_sha256, watched_files_json "
                "FROM evidence_ledger;"
            ).fetchall()
            any_changed = False
            for row in rows:
                status, _, changed = self._verify_row(conn, row)
                if changed:
                    any_changed = True
                results.append((row["evidence_id"], status))
            if any_changed:
                conn.commit()
        return results
