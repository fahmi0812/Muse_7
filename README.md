<div align="center">
  <img src="Logo/Muse7logo.png" alt="Muse 7 Logo" width="220" />
  <h1>Muse 7</h1>
  <p><b>Zero External Dependencies · Python 3.12+ Stdlib · SQLite WAL/FTS5 · POSIX Bash & awk</b></p>
</div>

---

## Ringkasan Arsitektur

- **Konfigurasi Tipis (< 4 KB)**: `AGENTS.md`, `IDENTITY.md`, `autonomy.yaml` (`2,106` bytes).
- **`core/`**: 8 modul penting:
  - `config.py`
  - `db.py`
  - `resource_governor.py`
  - `resource_reaper.py`
  - `wave_coordinator.py`
  - `factgate.py`
  - `taint_guard.py`
  - `dead_ends.py`
- **`memory/`**: SQLite WAL + FTS5 (`ledger_fts5.py`) di `$HOME/.muse7` dengan Hybrid Auto-Diet (`prune_ttl_hours: 6`, `compact_after_hours: 24`, `compact_schedule_hour: 3`, `compact_active_threshold: 100`, `tmp_ttl_seconds: 3600`).
- **`registry/`**: BM25 offline router (`skill_router.py`), sinonim ID/EN (`synonyms_id_en.json`), katalog L2 (`skill_catalog.json`), dan `capability_registry.py`.
- **Lainnya**: `tools/` (12 modul), `custom-skills/` (21 L1 skill permanen) + `registry/skill_catalog.json` (13 katalog L2 = 34 skills), `hooks/mem_pressure_guard.sh`, `scripts/deploy_to_muse.sh`, `scripts/muse7update`, `cli/muse7_ctl.py` (25 subcommand), dan `tests/` (106+ unit test; 106/106 PASS).

---

## Quick Update (`muse7update`)

Gunakan skrip update cepat `muse7update` (atau `muse7_ctl.py update`) untuk memperbarui engine Muse 7, menyinkronkan profil home (`AGENTS.md`, `IDENTITY.md`, `SOUL.md`, `MEMORY.md`), menginstal command shim lokal, dan memvalidasi tes post-update secara otonom dengan auto-adaptation 1:1:

```text
# Update otonom (tarik origin main, wiring, shim, tes, dan doctor)
muse7update

# Cek pembaruan saja (tanpa mutasi)
muse7update --check

# Dry-run preview perubahan
muse7update --dry-run

# Rollback instan ke commit sebelumnya bila terjadi ketidakcocokan lingkungan
muse7update --rollback
```

---

## Prompt Install (Copy-Paste ke Muse)

```text
# Cek prasyarat (python3 >= 3.12 + sqlite3 FTS5, bash, awk, git, rsync)
python3 --version && sqlite3 -version

# Clone repository
git clone https://github.com/fahmi0812/Muse_7.git "$HOME/Muse_7" && cd "$HOME/Muse_7"

# Deploy idempoten
bash scripts/deploy_to_muse.sh --dry-run
bash scripts/deploy_to_muse.sh --local-check

# Pastikan MUSE7_DATA_DIR diatur ke direktori persistent
export MUSE7_DATA_DIR="$HOME/.muse7"

# Inisialisasi & cek kesehatan
python3 cli/muse7_ctl.py init
python3 cli/muse7_ctl.py doctor --fix --json

# Hubungkan profil home secara aman & idempoten
python3 cli/muse7_ctl.py wire-home --dry-run
python3 cli/muse7_ctl.py wire-home

# Jalankan pengujian
python3 -W error::ResourceWarning -m unittest discover -s tests -v
bash hooks/mem_pressure_guard.sh

# Pasang cron Hybrid Auto-Diet
# Tiap 6 jam:
0 */6 * * * MUSE7_DATA_DIR="$HOME/.muse7" python3 "$HOME/Muse_7/cli/muse7_ctl.py" reap --prune-memory >/dev/null 2>&1
# Harian jam 03:00:
0 3 * * * MUSE7_DATA_DIR="$HOME/.muse7" python3 "$HOME/Muse_7/cli/muse7_ctl.py" reap --prune-memory --compact-sessions >/dev/null 2>&1
```

Buat pointer tipis `< 1 KB` pada `MEMORY.md` agar tidak membengkak dan arahkan semua memori jangka panjang ke SQLite FTS5 (`$HOME/.muse7`).

---

## Prompt Penyesuaian Lingkungan Muse (Auto-Adaptation 1:1)

Tempat menempelkan log error atau lingkungan: `<TEMPELKAN_ERROR_ATAU_LOG_DI_SINI>`.

Instruksi agar Muse mendiagnosis error secara empiris (`FACT`) dan menerapkan patch minimal untuk kompatibilitas lingkungan dengan **tujuan & perilaku tetap sama 1:1**:
1. Semua 25 subcommand `cli/muse7_ctl.py`, `scripts/muse7update`, `tools/self_updater.py`, `hooks/mem_pressure_guard.sh`, `memory/ledger_fts5.py`, `registry/skill_router.py`, dan `core/` tetap berfungsi utuh (dilarang mematikan guard atau menghapus test).
2. Tetap Zero External Dependencies (hanya Python 3.12+ stdlib, SQLite WAL/FTS5, POSIX Bash/`awk`; tanpa `pip install`).
3. Patuh batas host, sandbox, CAPTCHA, region block, dan VM balloon (`rss_budget_mib: 250`, `self_rss_target_mib: 40`, `nice -n 10`, `worker_threads: 1`, tanpa `swapoff`). Jika `/proc/pressure/memory` atau `bwrap`/`rsync` berbeda/tidak ada, gunakan fallback aman yang tetap menegakkan batas.
4. Data persisten tetap di `$HOME/.muse7` (`MUSE7_DATA_DIR`, bukan `/tmp`).
5. Wajib verifikasi ulang: `python3 -W error::ResourceWarning -m unittest discover -s tests -v` (106+ tests PASS), `python3 cli/muse7_ctl.py doctor --fix --json` (`HEALTHY`), dan `bash hooks/mem_pressure_guard.sh`.

---

## Quick CLI Reference

1. `python3 cli/muse7_ctl.py init` — Inisialisasi lingkungan & database SQLite WAL/FTS5.
2. `python3 cli/muse7_ctl.py doctor --fix --json` — Diagnosis kesehatan sistem & perbaikan otomatis.
3. `python3 cli/muse7_ctl.py wire-home [--dry-run] [--unwire]` — Hubungkan atau lepaskan blok profil home (`AGENTS.md`, `IDENTITY.md`, `SOUL.md`, `MEMORY.md`) secara idempoten dengan backup.
4. `python3 cli/muse7_ctl.py route "<query>"` — Routing skill offline menggunakan BM25.
5. `python3 cli/muse7_ctl.py reap --prune-memory` — Membersihkan memori sesuai Hybrid Auto-Diet TTL.
6. `python3 cli/muse7_ctl.py scan-sec . --json` — Pemindaian keamanan kode dan rahasia.
7. `python3 cli/muse7_ctl.py status` — Menampilkan status operasional runtime.
8. `python3 cli/muse7_ctl.py update [--check] [--dry-run] [--rollback] [--no-wire] [--no-tests]` — Memperbarui engine Muse 7 secara otonom atau melakukan rollback.
9. `python3 cli/muse7_ctl.py mem-add "<text>"` — Menambahkan memori ke ledger FTS5.
10. `python3 cli/muse7_ctl.py mem-search "<query>"` — Mencari memori di ledger FTS5.
11. `python3 cli/muse7_ctl.py mem-forget [--hard-delete-hours <jam>]` — Memangkas memori kedaluwarsa dan menghapus permanen entri yang lebih tua dari batas jam.
12. `python3 cli/muse7_ctl.py dead-end-reset` — Mengatur ulang dead ends tracker.

---

## Lisensi

Copyright (c) 2026 fahmi0812. Lisensi MIT.
