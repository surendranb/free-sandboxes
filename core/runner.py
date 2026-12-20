"""FreeSandboxes 3-Stage CLI Runner: Discover -> Evaluate -> Publish."""

from __future__ import annotations

import argparse
import copy
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from core.catalog_schema import enrich_catalog_types
from core.contracts import sanitize_catalog
from core.discover import discover_candidates
from core.evaluate import audit_catalog_quality, evaluate_all
from core.judge import judge_night, update_verification_streaks
from core.limits import usage_snapshot
from core.model import MODEL_CASCADE, get_api_key
from core.slack import notify_job_completed, notify_job_failed, notify_job_started
from core.telemetry import tracer

ROOT = Path(__file__).resolve().parent.parent
PROVIDERS_PATH = ROOT / "data" / "providers.json"
SUMMARY_PATH = ROOT / "data" / "run_summary.json"


def load_catalog() -> dict:
    if not PROVIDERS_PATH.exists():
        raise FileNotFoundError(f"{PROVIDERS_PATH} not found")
    with open(PROVIDERS_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json_atomic(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def publish_and_verify_site() -> None:
    """Stage 3: Deterministic build + matrix/schema contract gates."""
    print("\n--- Stage 3: Publish (build.py + verify_matrix.py) ---")
    subprocess.run([sys.executable, str(ROOT / "build.py")], cwd=ROOT, check=True)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "verify_matrix.py")], cwd=ROOT, check=True)


def _summarize_routes(results: list[dict]) -> dict:
    routes: dict[str, dict[str, int]] = {}
    for r in results:
        rt = r.get("route") or "web"
        bucket = routes.setdefault(rt, {"audited": 0, "active": 0, "changed": 0, "deprecated": 0, "inconclusive": 0})
        bucket["audited"] += 1
        st = r.get("status", "inconclusive")
        bucket[st] = bucket.get(st, 0) + 1
    return routes


def main() -> None:
    parser = argparse.ArgumentParser(description="FreeSandboxes 3-Stage Engine (Discover -> Evaluate -> Publish)")
    parser.add_argument("--discover", action="store_true", help="Stage 1: Discover new sandbox companies into candidates.json")
    parser.add_argument("--evaluate", action="store_true", help="Stage 2: Evaluate pending candidates + existing providers")
    parser.add_argument("--publish", action="store_true", help="Stage 3: Rebuild static/agent site and run matrix verification")
    parser.add_argument("--all", action="store_true", help="Run all 3 stages: Discover -> Evaluate -> Publish")
    parser.add_argument("--route", choices=["feed", "api", "web"], default=None)
    parser.add_argument("--provider", type=str, default=None, help="Evaluate only providers matching substring")
    parser.add_argument("--apply", action="store_true", help="Persist updates to candidates.json / providers.json / run_summary.json")
    parser.add_argument("--skip-rebuild", action="store_true", help="Skip Stage 3 rebuild inside --all")
    parser.add_argument("--no-slack", action="store_true", help="Suppress Slack alerts")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--force-all", action="store_true", help="Force re-evaluation even if verified today")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()

    if not (args.discover or args.evaluate or args.publish or args.all or args.route or args.provider):
        parser.print_help()
        sys.exit(1)

    run_discover = bool(args.discover or args.all)
    run_evaluate = bool(args.evaluate or args.all or args.route or args.provider)
    run_publish = bool(args.publish or (args.all and args.apply and not args.skip_rebuild))

    key = get_api_key()
    if (run_discover or run_evaluate) and not key:
        print("Error: Missing GEMINI_API_KEY or GOOGLE_API_KEY", file=sys.stderr)
        if args.apply and not args.no_slack:
            notify_job_failed("Missing GEMINI_API_KEY or GOOGLE_API_KEY", stage="Initialization")
        sys.exit(1)

    t0 = time.time()
    run_id = uuid.uuid4().hex[:12]
    entry_point = "nightly_ci" if os.getenv("GITHUB_ACTIONS") == "true" else (
        "manual_route" if (args.route or args.provider) else "cli"
    )
    trace_id = tracer.start_trace("freesandboxes.run", run_id=run_id, entry_point=entry_point)

    catalog = load_catalog()
    # Last night's catalog, kept untouched: the judge compares tonight's result with it.
    previous_catalog = copy.deepcopy(catalog)
    initial_prov_count = len(catalog.get("providers", []))
    flags = " ".join(sys.argv[1:])
    print(f"=== FreeSandboxes 3-Stage Engine (run_id={run_id}, entry={entry_point}, catalog={initial_prov_count} providers) ===")

    send_slack = bool(args.apply and not args.no_slack and not args.provider and not args.route)
    if send_slack:
        notify_job_started(initial_prov_count, flags, MODEL_CASCADE)

    results = []
    discovered = []
    promoted = []
    contradictions = []

    try:
        if run_discover:
            print("\n--- Stage 1: Discover (HN / GitHub / llms.txt Cross-Links + Decision Triage) ---")
            t_d0 = time.time()
            discovered = discover_candidates(catalog, apply_updates=args.apply, key=key)
            tracer.log_span(trace_id, "stage1.discover", t_d0, time.time(), attributes={"discovered_count": len(discovered)})
            print(f"Discovered {len(discovered)} unseen candidate(s).")

        if run_evaluate:
            print("\n--- Stage 2: Evaluate (Unified New + Existing Pipeline) ---")
            results, promoted = evaluate_all(
                catalog,
                route_filter=args.route,
                provider_filter=args.provider,
                limit=args.limit,
                apply_updates=args.apply,
                force_all=args.force_all,
                workers=args.workers,
                trace_id=trace_id,
            )

        active_c = sum(1 for r in results if r["status"] == "active")
        changed_c = sum(1 for r in results if r["status"] == "changed")
        dep_c = sum(1 for r in results if r["status"] == "deprecated")
        inc_c = sum(1 for r in results if r["status"] == "inconclusive")

        for r in results:
            if r["status"] in ("changed", "deprecated") or r["review_required"]:
                reason = r["review_reason"] if r["review_required"] else r["summary"]
                contradictions.append(f"{r['provider']} [{r['status'].upper()}]: {reason}")

        enrich_catalog_types(catalog)
        quality_issues = audit_catalog_quality(catalog)
        if quality_issues:
            print(f"\n[Quality Audit] {len(quality_issues)} issue(s):")
            for q in quality_issues[:15]:
                print(f"  - {q}")

        night = None
        if args.apply and run_evaluate:
            today = date.today().isoformat()
            # A stored value that still breaks the contract after tonight's read
            # is replaced by the placeholder: it is not published again.
            cleaned = sanitize_catalog(catalog)
            for line in cleaned[:20]:
                print(f"  [contract] cleaned {line[:140]}")
            newly_stale = update_verification_streaks(catalog, results)
            for name in newly_stale:
                print(f"  [stale] {name}: not verified for several nights in a row")
            night = judge_night(previous_catalog, catalog, results, today=today)
            night["cleaned_fields"] = len(cleaned)
            night["api_budgets"] = usage_snapshot()
            for bname, b in night["api_budgets"].items():
                print(
                    f"  [budget] {bname}: {b['requests']} requests, {b['tokens']:,} tokens, "
                    f"peak {b['peak_tokens_per_minute']:,}/min of {b['limits']['tpm']:,}, "
                    f"waited {b['waited_s']}s, throttled by API {b['throttled_by_api']}x"
                )
            night["newly_stale"] = newly_stale
            m = night["metrics"]
            print(
                f"\nNight verdict: {night['verdict'].upper()} · coverage {m['coverage_48h']:.0%} "
                f"({m['providers_verified_48h']}/{m['providers_active']} active providers verified in 48h) · "
                f"inconclusive {m['inconclusive']} · browser {m['browser_ok']}/{m['browser_attempts']} · "
                f"oldest active row {m['oldest_active_verified']}"
            )
            for w in night["warnings"]:
                print(f"::warning::{w}")
            if night["verdict"] == "failed":
                for b in night["blocking"]:
                    print(f"::error::{b}")
                # Keep last night's catalog: nothing is written.
                raise RuntimeError(
                    "Night failed the data checks; last night's catalog is kept. "
                    + " | ".join(night["blocking"][:4])
                )

        if args.apply and (run_evaluate or run_discover):
            active_dates = [
                p.get("verified", "")
                for p in catalog.get("providers", [])
                if p.get("verified") and not p.get("dead") and p.get("status") != "deprecated"
            ]
            catalog["verified"] = max(active_dates) if active_dates else date.today().isoformat()
            save_json_atomic(PROVIDERS_PATH, catalog)

            if run_evaluate:
                summary = {
                    "run_id": run_id,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "entry_point": entry_point,
                    "model_cascade": MODEL_CASCADE,
                    "audited": len(results),
                    "active": active_c,
                    "changed": changed_c,
                    "deprecated": dep_c,
                    "inconclusive": inc_c,
                    "discovered": len(discovered),
                    "promoted": len(promoted),
                    "routes": _summarize_routes(results),
                    "contradictions": contradictions,
                    "night": night,
                    "results": results,
                }
                save_json_atomic(SUMMARY_PATH, summary)

        if run_publish:
            publish_and_verify_site()

        duration = round(time.time() - t0, 2)
        tracer.log_span(
            trace_id,
            "engine.summary",
            t0,
            time.time(),
            attributes={
                "audited": len(results),
                "discovered": len(discovered),
                "promoted": len(promoted),
                "active": active_c,
                "changed": changed_c,
                "deprecated": dep_c,
                "inconclusive": inc_c,
                "duration_s": duration,
            },
        )
        tracer.flush()

        print(f"\n=== Completed in {duration}s (discovered={len(discovered)}, promoted={len(promoted)}, active={active_c}, changed={changed_c}, deprecated={dep_c}, inconclusive={inc_c}) ===")
        if send_slack:
            notify_job_completed(
                duration_s=duration,
                verified_count=len(results),
                active_count=active_c,
                changed_count=changed_c,
                deprecated_count=dep_c,
                inconclusive_count=inc_c,
                discovered_count=len(discovered),
                contradictions=contradictions,
            )

    except Exception as e:
        tracer.log_span(trace_id, "engine.error", t0, time.time(), status_code=2, status_message=str(e))
        tracer.flush()
        if send_slack:
            notify_job_failed(str(e), stage="Execution")
        raise


if __name__ == "__main__":
    main()
