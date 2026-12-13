# Muse 7 Agents & Operating Guidelines

- **Paths & VM Guard**: Engine `.` | Data `~/.muse7` | Ledger `~/.muse7/muse7.db` | Guard `hooks/mem_pressure_guard.sh` (`RSS < 250 MiB`, `CLI < 40 MiB`, zero `swapoff`).
- **Execution & Proof**: `cli/muse7_ctl.py` (`route`, `run-gated`, `verify [--diff --strict]` `FactGate` `ATTESTED` FACT). Parallel max 3 worker (adaptif ke `SERIAL_ONLY` jika RAM ketat).
- **Memory & Resilience**: `cli/muse7_ctl.py` (`mem-add`, `mem-search`, `mem-forget`, `dead-end-reset`) & `DeadEndTracker` (`dead_ends.jsonl`: fail 2x ganti strategi, fail 3x revert & skip-and-continue, error identik 2x abort).
- **Ops & Security**: `cli/muse7_ctl.py` (`doctor --fix --json`, `reap --prune-memory --compact-sessions`, `scan-sec . --json`, `forge-skill`, `acquire-skill`).
- **Self-Update (`muse7update`)**: Ketik `muse7update` -> jalankan `muse7update --json`. Jika `NEEDS_ADAPTATION`, perbaiki 1:1 sesuai `last_adaptation_packet.json` (maks 3x, zero deps) & verifikasi; jika gagal, `muse7update --rollback`.
