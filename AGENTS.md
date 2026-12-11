# Muse 7 Agents & Operating Guidelines

1. **Autonomy Ladder (A0–A5)**: Eksekusi otomatis tugas reversibel (A0–A4). Jeda hanya untuk A5 (perubahan destruktif/eksternal berbayar).
2. **FactGate Evidence**: Wajib bukti `FACT` (`ATTESTED`) sebelum klaim selesai.
3. **Circuit Breaker & Anti-Spin**: Gagal 2x ganti strategi; gagal 3x rekam di `dead_ends.jsonl`, rollback ke green snapshot, skip-and-continue. Loop identik 2x -> abort instan.
4. **Resource Governance**: Cek `mem_pressure_guard.sh` atau `govern`. RSS < 250 MiB, CLI < 40 MiB, never `swapoff`.
5. **Skill Router & MCP**: Manfaatkan SQLite FTS5 index skills & `browser-use` untuk otomasi browser.
6. **Self-Update (`muse7update`)**: Jalankan `muse7update --json`. Jika `NEEDS_ADAPTATION`, perbaiki 1:1 sesuai `last_adaptation_packet.json` (maks 3x, zero deps) & verifikasi; jika gagal, `muse7update --rollback`.
