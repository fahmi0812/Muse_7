#!/usr/bin/env python3
"""Muse 7 Control Engine (`muse7_ctl.py`)."""
import argparse
import json
import os
import sys
from pathlib import Path

script_dir = Path(__file__).resolve().parent
muse7_root = script_dir.parent
if str(muse7_root) not in sys.path:
    sys.path.insert(0, str(muse7_root))

def cmd_mem_add(args):
    from core.config import load_config
    from memory.ledger_fts5 import MemoryStore
    cfg = load_config()
    store = MemoryStore(cfg.db_path)
    eid = store.add_entry(category=args.category, content=args.content, ttl_hours=args.ttl_hours)
    if args.json:
        print(json.dumps({"status": "ADDED", "entry_id": eid}, indent=2))
    else:
        print(f"Memory entry added successfully: {eid}")
    sys.exit(0)

def cmd_mem_search(args):
    from core.config import load_config
    from memory.ledger_fts5 import MemoryStore
    cfg = load_config()
    store = MemoryStore(cfg.db_path)
    results = store.search(args.query, limit=args.limit)
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print(f"=== Memory Search: '{args.query}' ===")
        for r in results:
            print(f"- [{r.get('category', 'unknown')}] {r.get('entry_id')}: {r.get('content')[:100]}")
    sys.exit(0)

def cmd_mem_forget(args):
    from core.config import load_config
    from memory.ledger_fts5 import MemoryStore
    cfg = load_config()
    store = MemoryStore(cfg.db_path)
    count = store.prune_expired(hard_delete_older_than_hours=args.hard_delete_hours)
    if args.json:
        print(json.dumps({"status": "PRUNED", "pruned_count": count}, indent=2))
    else:
        print(f"Pruned / expired entries processed: {count}")
    sys.exit(0)

def cmd_dead_end_reset(args):
    from core.config import load_config
    from core.dead_ends import DeadEndTracker
    cfg = load_config()
    tracker = DeadEndTracker(cfg.data_dir)
    removed = tracker.reset_task(args.task_key)
    if args.json:
        print(json.dumps({"status": "RESET", "removed_entries": removed, "task_key": args.task_key}, indent=2))
    else:
        print(f"Dead ends reset. Removed entries: {removed} (task_key={args.task_key})")
    sys.exit(0)

def cmd_wire_home(args):
    from tools.home_wiring import wire_home_files
    res = wire_home_files(
        home_dir=Path(args.home_dir) if args.home_dir else None,
        muse7_home=Path(args.muse7_home) if args.muse7_home else None,
        data_dir=Path(args.data_dir) if args.data_dir else None,
        dry_run=args.dry_run,
        unwire=args.unwire,
        install_shim=not getattr(args, "no_shim", False)
    )
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"=== Muse 7 Home Wiring ({res['status']}) ===")
        print(f"Home Dir: {res['home_dir']}")
        print(f"Muse7 Home: {res['muse7_home']}")
        print(f"Data Dir: {res['data_dir']}")
        print(f"Total Block Bytes: {res['total_block_bytes']} (Within Budget: {res['within_budget']})")
        if res.get('backup_dir'):
            print(f"Backup Dir: {res['backup_dir']}")
        for f in res['files']:
            err_msg = f" (Error: {f['error']})" if f['error'] else ""
            backed = " [Backed Up]" if f['backed_up'] else ""
            print(f" - {f['name']}: action={f['action']}, bytes={f['block_bytes']}{backed}{err_msg}")
        if 'shim' in res:
            print(f"Shim Status: {res['shim']['status']} | Local: {res['shim']['local_shim']}")
    sys.exit(0 if res["status"] != "ERROR" else 1)

def cmd_update(args):
    from tools.self_updater import run_self_update, rollback_update
    if args.rollback:
        res = rollback_update(
            muse7_home=Path(args.muse7_home) if args.muse7_home else None,
            data_dir=Path(args.data_dir) if args.data_dir else None,
            home_dir=Path(args.home_dir) if args.home_dir else None,
            no_wire=args.no_wire,
            install_shim=not args.no_shim
        )
    else:
        res = run_self_update(
            muse7_home=Path(args.muse7_home) if args.muse7_home else None,
            data_dir=Path(args.data_dir) if args.data_dir else None,
            home_dir=Path(args.home_dir) if args.home_dir else None,
            remote=args.remote,
            branch=args.branch,
            check_only=args.check,
            dry_run=args.dry_run,
            no_wire=args.no_wire,
            no_tests=args.no_tests,
            install_shim=not args.no_shim
        )

    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"=== Muse 7 Self-Update ({res['status']}) ===")
        print(json.dumps(res, indent=2))
    sys.exit(res.get("exit_code", 0))

def cmd_init(args):
    from core.config import load_config
    from memory.ledger_fts5 import MemoryStore
    from registry.skill_router import SkillRouter
    from registry.capability_registry import CapabilityRegistry

    cfg = load_config()
    store = MemoryStore(cfg.db_path)
    store.init_schema()

    router = SkillRouter(cfg.db_path, cfg.synonyms_path)
    router.build_index(cfg.skills_dir, cfg.user_skills_dir, cfg.catalog_path)

    blocked = cfg.autonomy.get("blocked_capabilities", ["media.generate_video"])
    cap_reg = CapabilityRegistry(cfg.db_path)
    cap_reg.probe_all(cfg.skills_dir, cfg.connectors_dir, blocked_names=blocked, user_skills_dir=cfg.user_skills_dir)

    if getattr(args, "json", False):
        print(json.dumps({
            "status": "OK",
            "home": str(cfg.home),
            "data_dir": str(cfg.data_dir),
            "skills_dir": str(cfg.skills_dir),
            "user_skills_dir": str(cfg.user_skills_dir)
        }, indent=2))
    else:
        print(f"[Muse 7] Initialized successfully. Home: {cfg.home}, DataDir: {cfg.data_dir}")
    sys.exit(0)

def cmd_status(args):
    from core.config import load_config
    from core.resource_governor import ResourceGovernor
    from registry.capability_registry import CapabilityRegistry
    from memory.ledger_fts5 import MemoryStore
    from core.dead_ends import DeadEndTracker

    cfg = load_config()
    limits = cfg.get_resource_limits()
    gov = ResourceGovernor(limits)
    decision = gov.evaluate()
    
    cap_reg = CapabilityRegistry(cfg.db_path)
    caps = cap_reg.get_summary()

    store = MemoryStore(cfg.db_path)
    mem_stats = store.get_stats()

    dead_tracker = DeadEndTracker(cfg.data_dir)
    dead_count = 0
    if cfg.dead_ends_path.exists() and cfg.dead_ends_path.is_file():
        try:
            with open(cfg.dead_ends_path, "r", encoding="utf-8") as f:
                dead_count = sum(1 for line in f if line.strip())
        except Exception:
            pass

    status_data = {
        "self_rss_mib": decision.self_rss_mib,
        "mem_available_mib": decision.mem_available_mib,
        "psi_some_avg10": decision.psi_some_avg10,
        "swap_usage_pct": decision.swap_usage_pct,
        "action": decision.action,
        "concurrency": decision.concurrency,
        "reason": decision.reason,
        "data_dir": str(cfg.data_dir),
        "capabilities": caps,
        "memory_stats": mem_stats,
        "dead_ends_count": dead_count
    }

    if args.json:
        print(json.dumps(status_data, indent=2))
    else:
        print(f"=== Muse 7 Status ===")
        print(f"Self RSS: {decision.self_rss_mib:.1f} MiB (Target < 40.0)")
        print(f"Mem Available: {decision.mem_available_mib:.1f} MiB")
        print(f"PSI Memory avg10: {decision.psi_some_avg10:.2f}%")
        print(f"Swap Usage: {decision.swap_usage_pct:.1f}%")
        print(f"Governor Decision: {decision.action} (Concurrency: {decision.concurrency})")
        print(f"Capabilities: {len(caps)} probed")
        print(f"Memory Stats: {mem_stats}")
        print(f"Dead Ends Count: {dead_count}")

    if decision.action == "ABORT_PRESSURE":
        sys.exit(3)
    elif decision.action == "THROTTLE_WAIT":
        sys.exit(2)
    elif decision.action == "SERIAL_ONLY":
        sys.exit(0)
    sys.exit(0)

def cmd_govern(args):
    from core.config import load_config
    from core.resource_governor import ResourceGovernor

    cfg = load_config()
    gov = ResourceGovernor(cfg.get_resource_limits())
    decision = gov.evaluate()
    print(json.dumps({
        "action": decision.action,
        "concurrency": decision.concurrency,
        "reason": decision.reason
    }, indent=2))
    if decision.action == "ABORT_PRESSURE":
        sys.exit(3)
    elif decision.action == "THROTTLE_WAIT":
        sys.exit(2)
    elif decision.action == "SERIAL_ONLY":
        sys.exit(0)
    sys.exit(0)

def cmd_route(args):
    from core.config import load_config
    from registry.skill_router import SkillRouter

    cfg = load_config()
    router = SkillRouter(cfg.db_path, cfg.synonyms_path)
    results = router.route(
        args.query,
        top_k=args.top,
        include_catalog=not getattr(args, "installed_only", False),
        catalog_only=getattr(args, "catalog_only", False)
    )

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print(f"=== Routing Results for: '{args.query}' ===")
        for r in results:
            print(f"- [{r['domain']}] {r['name']} ({r['path']}) [Affinity: {r['affinity_score']:.2f}]")
    sys.exit(0)

def cmd_run_gated(args):
    from core.config import load_config
    from core.taint_guard import TaintGuard
    from core.dead_ends import DeadEndTracker
    from core.resource_governor import ResourceGovernor
    from core.resource_reaper import ResourceReaper
    from core.wave_coordinator import WaveCoordinator, WaveTask
    from core.factgate import (
        FactGate,
        classify_command,
        detect_command_forgery,
        is_trivial_command,
    )

    cfg = load_config()
    autonomy = cfg.autonomy
    res_limits = cfg.get_resource_limits()

    denied = autonomy.get("denied_commands", ["swapoff", "rm -rf /", "dd if=/dev/zero", "chmod 777 /"])
    protected = autonomy.get("protected_paths", [".env", ".env.*", ".git/hooks", ".ssh/id_"])
    tg = TaintGuard(denied_commands=denied, protected_paths=protected)

    pivot_threshold = autonomy.get("autonomy", {}).get("auto_pivot_after_failures", 3)
    dead_tracker = DeadEndTracker(cfg.data_dir, threshold=pivot_threshold)
    
    should_piv, piv_msg = dead_tracker.should_pivot(args.task_key)
    if should_piv:
        print(f"[BLOCKED] Dead-end pivot triggered: {piv_msg}", file=sys.stderr)
        sys.exit(4)

    # Strip leading "--" if present in cmd_args
    cmd_args = args.cmd_args
    if cmd_args and cmd_args[0] == "--":
        cmd_args = cmd_args[1:]

    if not cmd_args:
        print("[ERROR] No command specified for run-gated", file=sys.stderr)
        sys.exit(1)

    cmd_str = " ".join(cmd_args)
    ok, msg = tg.evaluate_command(cmd_str)
    if not ok:
        print(f"[DENIED] Policy violation: {msg}", file=sys.stderr)
        sys.exit(5)

    cmd_kind = "other"
    fg = None
    if args.evidence_id:
        forgery_msg = detect_command_forgery(cmd_args)
        if forgery_msg:
            print(f"[DENIED] Forged/masked command rejected: {forgery_msg}", file=sys.stderr)
            sys.exit(5)

        trivial, triv_msg = is_trivial_command(cmd_args)
        if trivial:
            print(f"[DENIED] Trivial command rejected for evidence: {triv_msg}", file=sys.stderr)
            sys.exit(5)

        cmd_kind = classify_command(cmd_args)
        fg = FactGate(cfg.db_path)
        ok_att, att_msg = fg.can_attest(args.evidence_id, cmd_kind)
        if not ok_att:
            print(f"[DENIED] Anti-laundering violation: {att_msg}", file=sys.stderr)
            sys.exit(5)

    gov = ResourceGovernor(res_limits)
    reaper = ResourceReaper(cfg.data_dir)
    coord = WaveCoordinator(cfg.data_dir, gov, reaper, tg, workspace_dir=Path.cwd())

    task = WaveTask(command=cmd_args, timeout_sec=args.timeout)
    results = coord.run_wave([task], use_bwrap=args.bwrap)
    res = results[0]

    scrubbed_out = tg.scrub_secrets(res.stdout)
    scrubbed_err = tg.scrub_secrets(res.stderr)

    if res.exit_code != 0:
        dead_tracker.record_failure(args.task_key, scrubbed_err or f"Exit code {res.exit_code}")

    if scrubbed_out:
        print(scrubbed_out, end="")
    if scrubbed_err:
        print(scrubbed_err, file=sys.stderr, end="")

    if args.evidence_id:
        if fg is None:
            fg = FactGate(cfg.db_path)
        status = "ATTESTED" if res.exit_code == 0 else "FAILED"
        watched = [Path(p) for p in args.watch] if args.watch else []
        fg.record_evidence(args.evidence_id, args.task_key, status, scrubbed_out, watched, command_kind=cmd_kind)

    sys.exit(res.exit_code)

def cmd_reap(args):
    from core.config import load_config
    from core.resource_reaper import ResourceReaper
    from memory.ledger_fts5 import MemoryStore

    cfg = load_config()
    reaper = ResourceReaper(cfg.data_dir)
    memory_cfg = cfg.autonomy.get("memory", {})
    tmp_ttl = memory_cfg.get("tmp_ttl_seconds", 3600)
    orphans, tmp_cleaned, swap_delta, cumulative_swap = reaper.reap(max_age_seconds=tmp_ttl)

    store = MemoryStore(cfg.db_path)
    pruned_count = 0
    compact_res = {"compacted_count": 0}

    compact_after = memory_cfg.get("compact_after_hours", 24.0)
    compact_threshold = memory_cfg.get("compact_active_threshold", 100)

    if args.prune_memory:
        pruned_count = store.prune_expired()
    if args.compact_sessions:
        compact_res = store.maybe_auto_compact(active_threshold=compact_threshold, older_than_hours=compact_after)

    print(json.dumps({
        "orphans_reaped": orphans,
        "tmp_files_cleaned": tmp_cleaned,
        "swap_delta_mib": swap_delta,
        "cumulative_swap_delta_mib": cumulative_swap,
        "pruned_memory_entries": pruned_count,
        "compacted_memory_entries": compact_res.get("compacted_count", 0),
        "compact_trigger_reason": compact_res.get("trigger_reason")
    }, indent=2))
    sys.exit(0)

def cmd_verify(args):
    if args.diff and args.evidence_id:
        print("[ERROR] --diff and --evidence-id are mutually exclusive", file=sys.stderr)
        sys.exit(2)
    if (args.staged or args.base is not None or args.strict) and not args.diff:
        print("[ERROR] --staged, --base, and --strict require --diff", file=sys.stderr)
        sys.exit(2)
    if args.base is not None and not args.base.strip():
        print("[ERROR] --base must be a non-empty git ref", file=sys.stderr)
        sys.exit(2)
    if args.staged and args.base is not None:
        print("[ERROR] --staged and --base are mutually exclusive", file=sys.stderr)
        sys.exit(2)

    if args.diff:
        from tools.security_scanner import scan_git_diff
        res = scan_git_diff(Path.cwd(), staged=args.staged, base_ref=args.base)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(
                f"=== Diff Hygiene ({res['status']}, mode={res['mode']}) ===\n"
                f"Files: {res['files_changed']} | +{res['lines_added']} / -{res['lines_deleted']} "
                f"(net {res['net_delta']:+d}) | Untracked scanned: {res['untracked_scanned']} | "
                f"Findings: {len(res['findings'])}"
            )
            if res.get("error"):
                print(f"Error: {res['error']}", file=sys.stderr)
            for f in res["findings"]:
                print(f"- [{f['severity']}] {f['category']} ({f['file']}:{f['line']}): {f['description']}")
        if res["status"] == "ERROR" or (args.strict and len(res["findings"]) > 0):
            sys.exit(1)
        sys.exit(0)

    from core.config import load_config
    from core.factgate import FactGate

    cfg = load_config()
    fg = FactGate(cfg.db_path)
    if args.evidence_id:
        status, msg = fg.verify_witness(args.evidence_id)
        print(json.dumps({"evidence_id": args.evidence_id, "status": status, "message": msg}, indent=2))
        sys.exit(0 if status == "ATTESTED" else 1)
    else:
        results = fg.verify_all()
        print(json.dumps(results, indent=2))
        has_bad = any(s in ("STALE", "FAILED", "BLOCKED") for _, s in results)
        sys.exit(1 if has_bad else 0)


def cmd_inspect(args):
    from tools.artifact_inspector import inspect_artifact
    target = Path(args.target)
    res = inspect_artifact(target, max_files=args.max_files)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"=== Artifact Inspector: {res['target']} ===")
        print(res["summary"])
        print(json.dumps(res["details"], indent=2))
    sys.exit(0)

def cmd_scan_sec(args):
    from tools.security_scanner import scan_path
    target = Path(args.target)
    res = scan_path(target, max_files=args.max_files)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"=== Security Scan: {res['target']} (Risk Score: {res['risk_score']}) ===")
        print(f"Files scanned: {res['files_scanned']}, Summary: {res['summary']}")
        for f in res["findings"]:
            print(f"- [{f['severity']}] {f.get('category')}: {f.get('description')} ({f.get('file')})")
    sys.exit(0)

def cmd_media_qa(args):
    from tools.media_qa import inspect_media
    target = Path(args.target)
    cs = Path(args.contact_sheet) if args.contact_sheet else None
    res = inspect_media(target, check_black=args.check_black, contact_sheet=cs, cols=args.cols, rows=args.rows)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"=== Media QA: {target.name} (Status: {res['status']}) ===")
        print(json.dumps(res, indent=2))
    sys.exit(0)

def cmd_humanize(args):
    from tools.office_humanizer import humanize_file
    target = Path(args.target)
    res = humanize_file(target)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"=== Office Humanizer Analysis: {target.name} ===")
        print(json.dumps(res, indent=2))
    sys.exit(0)

def cmd_acquire_skill(args):
    from tools.skill_forge import acquire_skill, remove_skill
    if getattr(args, "remove", False):
        res = remove_skill(slug=args.slug, dry_run=getattr(args, "dry_run", False))
    else:
        res = acquire_skill(slug=args.slug, dry_run=getattr(args, "dry_run", False))
    if getattr(args, "json", False):
        print(json.dumps(res, indent=2))
    else:
        print(f"[{res.get('status')}] {args.slug}: {res.get('skill_path') or res.get('errors') or ''}")
    sys.exit(0 if res.get("status") in ("INSTALLED", "REMOVED", "DRY_RUN", "NOT_FOUND") else 1)

def cmd_offload_plan(args):
    from tools.cloud_offload import plan_offload
    res = plan_offload(
        task_type=args.task_type,
        estimated_ram_mib=args.ram_mib,
        needs_gpu=args.needs_gpu,
        needs_browser=args.needs_browser,
        gpu_endpoint=args.endpoint
    )
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"=== Cloud Offload Plan: {args.task_type} ===")
        print(json.dumps(res, indent=2))
    sys.exit(0)

def main():
    parser = argparse.ArgumentParser(description="Muse 7 Control CLI")
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    subparsers.add_parser("init", help="Initialize Muse 7 data directories and schemas").add_argument("--json", action="store_true", help="Output in JSON")
    
    st_parser = subparsers.add_parser("status", help="Check system resources, capabilities, and memory stats")
    st_parser.add_argument("--json", action="store_true", help="Output in JSON")

    subparsers.add_parser("govern", help="Evaluate governor policy decision")

    rt_parser = subparsers.add_parser("route", help="Route query to relevant skill using BM25 and synonyms")
    rt_parser.add_argument("query", type=str, help="Routing query")
    rt_parser.add_argument("--top", type=int, default=5, help="Top K results")
    rt_parser.add_argument("--installed-only", action="store_true", help="Search only installed skills")
    rt_parser.add_argument("--catalog-only", action="store_true", help="Search only catalog skills")
    rt_parser.add_argument("--json", action="store_true", help="Output in JSON")

    rg_parser = subparsers.add_parser("run-gated", help="Run command under taint guard, resource governor, and factgate")
    rg_parser.add_argument("--task-key", type=str, required=True, help="Task key for dead-end tracking")
    rg_parser.add_argument("--evidence-id", type=str, help="Evidence ledger ID")
    rg_parser.add_argument("--timeout", type=float, default=60.0, help="Timeout in seconds")
    rg_parser.add_argument("--bwrap", action="store_true", help="Run inside bwrap sandbox wrapper")
    rg_parser.add_argument("--watch", nargs="*", help="Watched files for FactGate SHA-256 witness")
    rg_parser.add_argument("cmd_args", nargs=argparse.REMAINDER, help="Command to execute")

    rp_parser = subparsers.add_parser("reap", help="Run resource reaper (orphans, tmp, gc, swap delta)")
    rp_parser.add_argument("--prune-memory", action="store_true", help="Prune expired memory entries")
    rp_parser.add_argument("--compact-sessions", action="store_true", help="Compact older session entries")

    vf_parser = subparsers.add_parser("verify", help="Verify FactGate witness ledger or git diff hygiene")
    vf_parser.add_argument("--evidence-id", type=str, help="Specific evidence ID to verify")
    vf_parser.add_argument("--diff", action="store_true", help="Scan git diff for hygiene issues")
    vf_parser.add_argument("--staged", action="store_true", help="Scan staged git diff (requires --diff)")
    vf_parser.add_argument("--base", type=str, help="Scan git diff against base ref (requires --diff)")
    vf_parser.add_argument("--strict", action="store_true", help="Fail if diff hygiene findings exist (requires --diff)")
    vf_parser.add_argument("--json", action="store_true", help="Output in JSON")

    mem_add_parser = subparsers.add_parser("mem-add", help="Add a memory entry")
    mem_add_parser.add_argument("--content", type=str, required=True, help="Memory content")
    mem_add_parser.add_argument("--category", type=str, default="general", help="Memory category")
    mem_add_parser.add_argument("--ttl-hours", type=float, default=24.0, help="TTL hours")
    mem_add_parser.add_argument("--json", action="store_true", help="Output JSON")

    mem_search_parser = subparsers.add_parser("mem-search", help="Search memory entries using FTS5")
    mem_search_parser.add_argument("query", type=str, help="Search query")
    mem_search_parser.add_argument("--limit", type=int, default=10, help="Max results")
    mem_search_parser.add_argument("--json", action="store_true", help="Output JSON")

    mem_forget_parser = subparsers.add_parser("mem-forget", help="Prune or forget expired memory entries")
    mem_forget_parser.add_argument("--hard-delete-hours", type=float, default=168.0, help="Hard delete hours older than")
    mem_forget_parser.add_argument("--json", action="store_true", help="Output JSON")

    der_parser = subparsers.add_parser("dead-end-reset", help="Reset dead-end tracker entry for task key")
    der_parser.add_argument("--task-key", type=str, required=True, help="Task key to reset")
    der_parser.add_argument("--json", action="store_true", help="Output JSON")


    ins_parser = subparsers.add_parser("inspect", help="Inspect artifact blueprint")
    ins_parser.add_argument("target", type=str, help="Target file or directory")
    ins_parser.add_argument("--max-files", type=int, default=500, help="Max files to scan")
    ins_parser.add_argument("--json", action="store_true", help="Output JSON")

    scan_parser = subparsers.add_parser("scan-sec", help="Scan path for secrets and unsafe sinks")
    scan_parser.add_argument("target", type=str, help="Target file or directory")
    scan_parser.add_argument("--max-files", type=int, default=500, help="Max files to scan")
    scan_parser.add_argument("--json", action="store_true", help="Output JSON")

    mq_parser = subparsers.add_parser("media-qa", help="Inspect media properties and render contact sheet")
    mq_parser.add_argument("target", type=str, help="Target media file")
    mq_parser.add_argument("--check-black", action="store_true", help="Check black frames")
    mq_parser.add_argument("--contact-sheet", type=str, help="Contact sheet output image path")
    mq_parser.add_argument("--cols", type=int, default=4, help="Contact sheet columns")
    mq_parser.add_argument("--rows", type=int, default=3, help="Contact sheet rows")
    mq_parser.add_argument("--json", action="store_true", help="Output JSON")

    hum_parser = subparsers.add_parser("humanize", help="Extract text and analyze office/academic humanizer metrics")
    hum_parser.add_argument("target", type=str, help="Target document file")
    hum_parser.add_argument("--json", action="store_true", help="Output JSON")

    off_parser = subparsers.add_parser("offload-plan", help="Plan cloud offload pathway")
    off_parser.add_argument("--task-type", type=str, required=True, help="Task type")
    off_parser.add_argument("--ram-mib", type=float, default=100.0, help="Estimated RAM MiB")
    off_parser.add_argument("--needs-gpu", action="store_true", help="Requires GPU")
    off_parser.add_argument("--needs-browser", action="store_true", help="Requires browser")
    off_parser.add_argument("--endpoint", type=str, help="GPU endpoint")
    off_parser.add_argument("--json", action="store_true", help="Output JSON")

    wh_parser = subparsers.add_parser("wire-home", help="Wire Muse 7 profile blocks in home directory")
    wh_parser.add_argument("--home-dir", type=str, help="Target home directory")
    wh_parser.add_argument("--muse7-home", type=str, help="Muse 7 home/root directory")
    wh_parser.add_argument("--data-dir", type=str, help="Muse 7 data directory")
    wh_parser.add_argument("--dry-run", action="store_true", help="Dry run without writing files")
    wh_parser.add_argument("--unwire", action="store_true", help="Remove wiring blocks")
    wh_parser.add_argument("--no-shim", action="store_true", help="Do not install command shim")
    wh_parser.add_argument("--json", action="store_true", help="Output in JSON")

    update_parser = subparsers.add_parser("update", help="Run Muse 7 self-update or check for updates")
    update_parser.add_argument("--check", action="store_true", help="Check only without updating")
    update_parser.add_argument("--dry-run", action="store_true", help="Dry run update")
    update_parser.add_argument("--no-wire", action="store_true", help="Skip home wiring during update")
    update_parser.add_argument("--no-tests", action="store_true", help="Skip post-update test suite")
    update_parser.add_argument("--no-shim", action="store_true", help="Skip command shim installation")
    update_parser.add_argument("--rollback", action="store_true", help="Rollback to previous commit")
    update_parser.add_argument("--remote", type=str, default="origin", help="Git remote")
    update_parser.add_argument("--branch", type=str, default="main", help="Git branch")
    update_parser.add_argument("--home-dir", type=str, help="User home directory")
    update_parser.add_argument("--muse7-home", type=str, help="Muse 7 home directory")
    update_parser.add_argument("--data-dir", type=str, help="Muse 7 data directory")
    update_parser.add_argument("--json", action="store_true", help="Output JSON")

    doc_parser = subparsers.add_parser("doctor", help="Run self-healing checks and maintenance")
    doc_parser.add_argument("--fix", action="store_true", help="Apply auto-fixes")
    doc_parser.add_argument("--json", action="store_true", help="Output JSON")

    forge_parser = subparsers.add_parser("forge-skill", help="Forge and validate custom skill")
    forge_parser.add_argument("--slug", type=str, required=True, help="Skill slug")
    forge_parser.add_argument("--name", type=str, required=True, help="Skill name")
    forge_parser.add_argument("--domain", type=str, default="software_engineering", help="Skill domain")
    forge_parser.add_argument("--description", type=str, required=True, help="Skill description")
    forge_parser.add_argument("--instructions", type=str, help="Skill instructions")
    forge_parser.add_argument("--instructions-file", type=str, help="Instructions markdown file path")
    forge_parser.add_argument("--test-query", type=str, help="Query to test routing")
    forge_parser.add_argument("--json", action="store_true", help="Output JSON")

    acq_parser = subparsers.add_parser("acquire-skill", help="Acquire or remove skill from catalog")
    acq_parser.add_argument("slug", type=str, help="Catalog skill slug")
    acq_parser.add_argument("--remove", action="store_true", help="Remove acquired skill")
    acq_parser.add_argument("--dry-run", action="store_true", help="Dry run action")
    acq_parser.add_argument("--json", action="store_true", help="Output JSON")

    ui_parser = subparsers.add_parser("ui-audit", help="Audit static HTML/CSS/DESIGN.md against anti-slop guidelines")
    ui_parser.add_argument("target", type=str, nargs="?", default=".", help="Target file or directory")
    ui_parser.add_argument("--json", action="store_true", help="Output JSON")

    mp_parser = subparsers.add_parser("motion-plan", help="Generate motion graphics plan and scene script")
    mp_parser.add_argument("--title", type=str, default="Cinematic Promo", help="Motion title")
    mp_parser.add_argument("--duration", type=float, default=10.0, help="Duration in seconds")
    mp_parser.add_argument("--fps", type=int, default=30, help="Frames per second")
    mp_parser.add_argument("--resolution", type=str, default="1080x1920", help="Resolution WxH")
    mp_parser.add_argument("--output-dir", type=str, help="Output directory for scene files")
    mp_parser.add_argument("--write", action="store_true", help="Write scene files to output directory")
    mp_parser.add_argument("--json", action="store_true", help="Output JSON")

    ri_parser = subparsers.add_parser("research-ingest", help="Ingest cloud web research with CAPTCHA check and taint guard")
    ri_parser.add_argument("--url", type=str, required=True, help="Source URL")
    ri_parser.add_argument("--text", type=str, help="Raw research text")
    ri_parser.add_argument("--input", type=str, help="Input file path containing raw research")
    ri_parser.add_argument("--topic", type=str, default="general", help="Research topic")
    ri_parser.add_argument("--ttl-hours", type=float, default=24.0, help="TTL hours")
    ri_parser.add_argument("--json", action="store_true", help="Output JSON")

    wf_parser = subparsers.add_parser("offload-workflow", help="Generate GitHub Actions CI workflow YAML")
    wf_parser.add_argument("--kind", type=str, default="heavy-test", help="Job kind (rust, go, docker, blender, heavy-test)")
    wf_parser.add_argument("--repo", type=str, default="muse-brain-otonom", help="Repository name")
    wf_parser.add_argument("--cmd", action="append", help="Commands to execute")
    wf_parser.add_argument("--output", type=str, help="Output YAML file path")
    wf_parser.add_argument("--timeout-min", type=int, default=30, help="Timeout in minutes")
    wf_parser.add_argument("--json", action="store_true", help="Output JSON")

    args = parser.parse_args()

    if args.subcommand == "wire-home":
        cmd_wire_home(args)
    elif args.subcommand == "mem-add":
        cmd_mem_add(args)
    elif args.subcommand == "mem-search":
        cmd_mem_search(args)
    elif args.subcommand == "mem-forget":
        cmd_mem_forget(args)
    elif args.subcommand == "dead-end-reset":
        cmd_dead_end_reset(args)
    elif args.subcommand == "update":
        cmd_update(args)
    elif args.subcommand == "init":
        cmd_init(args)
    elif args.subcommand == "status":
        cmd_status(args)
    elif args.subcommand == "govern":
        cmd_govern(args)
    elif args.subcommand == "route":
        cmd_route(args)
    elif args.subcommand == "run-gated":
        cmd_run_gated(args)
    elif args.subcommand == "reap":
        cmd_reap(args)
    elif args.subcommand == "verify":
        cmd_verify(args)
    elif args.subcommand == "inspect":
        cmd_inspect(args)
    elif args.subcommand == "scan-sec":
        cmd_scan_sec(args)
    elif args.subcommand == "media-qa":
        cmd_media_qa(args)
    elif args.subcommand == "humanize":
        cmd_humanize(args)
    elif args.subcommand == "offload-plan":
        cmd_offload_plan(args)
    elif args.subcommand == "doctor":
        from tools.doctor import run_doctor
        res = run_doctor(fix=getattr(args, "fix", False))
        if getattr(args, "json", False):
            print(json.dumps(res, indent=2))
        else:
            print(f"Overall Status: {res['overall_status']}")
            for k, v in res["checks"].items():
                print(f" - {k}: {v['status']}")
        sys.exit(0 if res["overall_status"] != "UNHEALTHY" else 1)
    elif args.subcommand == "forge-skill":
        from tools.skill_forge import forge_skill
        if getattr(args, "instructions", None):
            instructions_text = args.instructions
        elif getattr(args, "instructions_file", None):
            instructions_text = Path(args.instructions_file).read_text(encoding="utf-8")
        else:
            instructions_text = f"Execute steps for {args.name}."

        res = forge_skill(
            slug=args.slug,
            name=args.name,
            domain=args.domain,
            description=args.description,
            instructions=instructions_text,
            test_query=args.test_query
        )
        if getattr(args, "json", False):
            print(json.dumps(res, indent=2))
        else:
            print(f"Status: {res['status']} | Slug: {res['slug']} | Verified: {res['routed_verified']}")
        sys.exit(0 if res["status"] == "CREATED" else 1)
    elif args.subcommand == "acquire-skill":
        cmd_acquire_skill(args)
    elif args.subcommand == "ui-audit":
        from tools.ui_audit import audit_ui
        res = audit_ui(Path(args.target))
        if getattr(args, "json", False):
            print(json.dumps(res, indent=2))
        else:
            print(f"Status: {res['status']} | Score: {res['score']}/100 | Files: {res['files_audited']}")
        sys.exit(0 if res['score'] >= 70 else 1)
    elif args.subcommand == "motion-plan":
        from tools.motion_pipeline import generate_motion_plan
        res = generate_motion_plan(
            title=args.title,
            duration_sec=args.duration,
            fps=args.fps,
            resolution=args.resolution,
            output_dir=Path(args.output_dir) if args.output_dir else None,
            write_files=args.write
        )
        if getattr(args, "json", False):
            print(json.dumps(res, indent=2))
        else:
            print(f"Motion Plan: {res['title']} ({res['resolution']} @ {res['fps']}fps)")
        sys.exit(0)
    elif args.subcommand == "research-ingest":
        from tools.research_synthesizer import ingest_research
        raw_txt = args.text or (Path(args.input).read_text(encoding="utf-8") if args.input else "")
        res = ingest_research(
            source_url=args.url,
            raw_content=raw_txt,
            topic=args.topic,
            ttl_hours=args.ttl_hours
        )
        if getattr(args, "json", False):
            print(json.dumps(res, indent=2))
        else:
            print(f"Status: {res['status']}")
        if res['status'] == "BLOCKED_CAPTCHA":
            sys.exit(4)
        sys.exit(0 if res['status'] == "INGESTED" else 1)
    elif args.subcommand == "offload-workflow":
        from tools.cloud_offload import generate_github_workflow
        try:
            res = generate_github_workflow(
                job_kind=args.kind,
                repo_name=args.repo,
                commands=args.cmd,
                output_path=Path(args.output) if args.output else None,
                timeout_minutes=args.timeout_min
            )
            if getattr(args, "json", False):
                print(json.dumps({"status": "SUCCESS", **res}, indent=2))
            else:
                print(f"Workflow Generated for {res['job_kind']} (Output: {res['output_path']})")
            sys.exit(0)
        except Exception as e:
            err_data = {"status": "ERROR", "error": str(e)}
            if getattr(args, "json", False):
                print(json.dumps(err_data, indent=2))
            else:
                print(f"Error: {e}", file=sys.stderr)
            sys.exit(5)

if __name__ == "__main__":
    main()
