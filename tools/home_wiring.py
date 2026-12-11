"""
Home Wiring Module for Muse 7.
Manages wiring blocks in user home profile files (AGENTS.md, IDENTITY.md, SOUL.md, MEMORY.md).
"""

from datetime import datetime
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional, Tuple

BEGIN_MARKER = "<!-- MUSE7:BEGIN -->"
END_MARKER = "<!-- MUSE7:END -->"
TARGET_FILES: Tuple[str, ...] = ("AGENTS.md", "IDENTITY.md", "SOUL.md", "MEMORY.md")
MAX_TOTAL_BYTES = 2048
MAX_MEMORY_BYTES = 1024


def build_wiring_blocks(muse7_home: Path, data_dir: Path) -> Dict[str, str]:
    """Builds the 4 strict wiring blocks for AGENTS.md, IDENTITY.md, SOUL.md, and MEMORY.md."""
    mh_str = str(muse7_home.resolve())
    dd_str = str(data_dir.resolve())

    agents_content = f"""{BEGIN_MARKER}
- **Muse 7 Engine Path**: `{mh_str}`
- **Muse 7 Data Path**: `{dd_str}`
- **Self-Update (`muse7update`)**: Jika user ketik `muse7update`, jalankan `muse7update --json` (fallback `python3 {muse7_home}/cli/muse7_ctl.py update --json`). Jika `NEEDS_ADAPTATION`, perbaiki 1:1 sesuai `adaptation_packet` (max 3x, zero deps) & verifikasi; jika gagal, `muse7update --rollback`.
- **Operations & Governance**: Check `mem_pressure_guard.sh` or run `muse7_ctl.py govern` before heavy tasks. Use `route` & `run-gated`. FactGate FACT only (`verify`), anti-spin 3x fail -> pivot (`dead_ends.jsonl`), RSS `< 250 MiB`, patuh batas host/sandbox/balloon, never run `swapoff`.
{END_MARKER}"""

    identity_content = f"""{BEGIN_MARKER}
- **Persona**: Efisien, otonom, berbasis bukti FACT (`ATTESTED`), zero bloat.
- **Backend & Ledger**: `{mh_str}` | Ledger: `{dd_str}/muse7.db`.
{END_MARKER}"""

    soul_content = f"""{BEGIN_MARKER}
- **Tone & Discipline**: Presisi, tenang, hemat resource (`< 40 MiB` CLI, `< 250 MiB` worker), jujur saat `BLOCKED`, never bypass host/sandbox guards.
{END_MARKER}"""

    memory_content = f"""{BEGIN_MARKER}
- **Pointer Tipis**: `< 1 KB` — Jangan tumpuk `MEMORY.md`. Simpan & cari catatan jangka panjang di SQLite WAL/FTS5 (`{dd_str}/muse7.db`). Hybrid Auto-Diet tiap 6 jam (`reap --prune-memory`) dan harian 03:00 (`reap --prune-memory --compact-sessions`).
{END_MARKER}"""

    return {
        "AGENTS.md": agents_content,
        "IDENTITY.md": identity_content,
        "SOUL.md": soul_content,
        "MEMORY.md": memory_content,
    }


def wire_home_files(
    home_dir: Optional[Path] = None,
    muse7_home: Optional[Path] = None,
    data_dir: Optional[Path] = None,
    dry_run: bool = False,
    unwire: bool = False,
    install_shim: bool = True,
) -> Dict[str, Any]:
    """Wires or unwires Muse 7 profile blocks in user home directory files."""
    resolved_home = Path(home_dir).resolve() if home_dir else Path.home().resolve()
    resolved_muse7 = (
        Path(muse7_home).resolve()
        if muse7_home
        else Path(os.environ.get("MUSE7_HOME", Path(__file__).resolve().parent.parent))
    )
    resolved_data = (
        Path(data_dir).resolve()
        if data_dir
        else Path(os.environ.get("MUSE7_DATA_DIR", resolved_home / ".muse7"))
    )

    blocks = build_wiring_blocks(resolved_muse7, resolved_data)

    # Validate size budgets
    total_bytes = sum(len(b.encode("utf-8")) for b in blocks.values())
    memory_bytes = len(blocks["MEMORY.md"].encode("utf-8"))
    within_budget = (total_bytes < MAX_TOTAL_BYTES) and (memory_bytes < MAX_MEMORY_BYTES)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_dir = resolved_data / "backups" / f"home_wiring_{timestamp}"

    files_result: List[Dict[str, Any]] = []
    has_error = False
    backup_created = False

    for name in TARGET_FILES:
        target_path = resolved_home / name
        block_text = blocks[name]
        block_bytes = len(block_text.encode("utf-8"))

        res_entry: Dict[str, Any] = {
            "name": name,
            "path": str(target_path),
            "action": "unchanged",
            "block_bytes": block_bytes,
            "backed_up": False,
            "error": None,
        }

        exists = target_path.is_file()
        content = target_path.read_text(encoding="utf-8") if exists else ""

        begin_idx = content.find(BEGIN_MARKER)
        end_idx = content.find(END_MARKER)

        # Check marker pairing errors
        has_begin = begin_idx != -1
        has_end = end_idx != -1

        if (has_begin and not has_end) or (has_end and not has_begin) or (has_begin and has_end and end_idx < begin_idx):
            res_entry["action"] = "error"
            res_entry["error"] = "Unpaired or malformed markers detected"
            files_result.append(res_entry)
            has_error = True
            continue

        if unwire:
            if not exists or not has_begin:
                res_entry["action"] = "unchanged"
            else:
                # Remove block and surrounding blank lines cleanly
                span_end = end_idx + len(END_MARKER)
                # Include leading/trailing newlines if possible
                prefix = content[:begin_idx].rstrip("\n")
                suffix = content[span_end:].lstrip("\n")
                new_content = f"{prefix}\n\n{suffix}".strip() + "\n" if (prefix or suffix) else ""

                if new_content == content:
                    res_entry["action"] = "unchanged"
                else:
                    if not dry_run:
                        if not backup_created:
                            backup_dir.mkdir(parents=True, exist_ok=True)
                            backup_created = True
                        shutil.copy2(target_path, backup_dir / name)
                        res_entry["backed_up"] = True
                        target_path.write_text(new_content, encoding="utf-8")
                    res_entry["action"] = "remove"
        else:
            # Wire mode
            if not exists:
                new_content = block_text + "\n"
                if not dry_run:
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    target_path.write_text(new_content, encoding="utf-8")
                res_entry["action"] = "create"
            elif not has_begin:
                # Append neatly
                stripped = content.rstrip("\n")
                separator = "\n\n" if stripped else ""
                new_content = f"{stripped}{separator}{block_text}\n"
                if new_content != content:
                    if not dry_run:
                        if not backup_created:
                            backup_dir.mkdir(parents=True, exist_ok=True)
                            backup_created = True
                        shutil.copy2(target_path, backup_dir / name)
                        res_entry["backed_up"] = True
                        target_path.write_text(new_content, encoding="utf-8")
                    res_entry["action"] = "append"
                else:
                    res_entry["action"] = "unchanged"
            else:
                # Replace existing marker span
                span_end = end_idx + len(END_MARKER)
                new_content = content[:begin_idx] + block_text + content[span_end:]
                if new_content == content:
                    res_entry["action"] = "unchanged"
                else:
                    if not dry_run:
                        if not backup_created:
                            backup_dir.mkdir(parents=True, exist_ok=True)
                            backup_created = True
                        shutil.copy2(target_path, backup_dir / name)
                        res_entry["backed_up"] = True
                        target_path.write_text(new_content, encoding="utf-8")
                    res_entry["action"] = "update"

        files_result.append(res_entry)

    status = "ERROR" if has_error else ("DRY_RUN" if dry_run else "OK")

    shim_result: Optional[Dict[str, Any]] = None
    if not unwire and install_shim:
        from tools.self_updater import install_command_shim
        shim_result = install_command_shim(resolved_muse7, resolved_home, dry_run=dry_run)

    res_dict = {
        "status": status,
        "dry_run": dry_run,
        "unwire": unwire,
        "home_dir": str(resolved_home),
        "muse7_home": str(resolved_muse7),
        "data_dir": str(resolved_data),
        "backup_dir": str(backup_dir) if (backup_created and not dry_run) else None,
        "total_block_bytes": total_bytes,
        "within_budget": within_budget,
        "files": files_result,
    }
    if shim_result is not None:
        res_dict["shim"] = shim_result
    return res_dict
