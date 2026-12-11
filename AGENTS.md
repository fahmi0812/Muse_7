# AGENTS.md — Muse 7 Operational Protocol

## Core Principles
1. **Verify-Before-Claim (FactGate)**: Every claim, test result, or file state must be backed by an immutable ledger entry (`ATTESTED`) verified via SHA-256 and SQLite evidence tracking.
2. **Balloon-Aware Resource Execution**: Respect memory pressure constraints. Short-lived worker subprocesses run with `nice -n 10` and single-thread threadpool overrides (`OMP_NUM_THREADS=1`).
3. **Anti-Spin & Dead-End Pivot**: Track failures in append-only `dead_ends.jsonl`. If failures reach threshold (3) or `permanent=true`, immediately pivot strategy.
4. **Output Hygiene (TaintGuard)**: Automatically scrub secrets (`sk-*`, `ghp_*`, private keys, Bearer tokens) and block prohibited command patterns or protected paths (`.env`, `.ssh/id_`, `.git/hooks`).
5. **Clean Naming & Boundaries**: Strictly enforce system analysis nomenclature (`artifact_diagnostics`, `blueprint_analysis`). Never bypass host access controls or region gating (`BLOCKED_REGION`).
