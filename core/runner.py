"""FreeSandboxes CLI Runner: Unified 3-route entry point for verification, discovery, and rebuild."""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from core.catalog_schema import enrich_catalog_types
from core.model import MODEL_CASCADE, get_api_key
from core.scout import scout_frontier
from core.slack import notify_job_completed, notify_job_failed, notify_job_started
from core.telemetry import tracer
from core.verifier import audit_catalog_quality, verify_catalog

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


def build_and_verify_site() -> None:
    """Rebuild static site outputs and verify all programmatic /free-*/ routes."""
    print("\n--- Phase 3: Rebuilding Website & Verifying Programmatic Matrix ---")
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


def main():
    parser = argparse.ArgumentParser(description="FreeSandboxes 3-Route Autonomous Engine")
    parser.add_argument("--verify", action="store_true", help="Run catalog verification across Route 1/2/3")
    parser.add_argument("--scout", action="store_true", help="Run candidate queue audit")
    parser.add_argument("--all", action="store_true", help="Run both scout and catalog verification")
    parser.add_argument("--route", choices=["feed", "api", "web"], default=None, help="Restrict verification to one route")
    parser.add_argument("--provider", type=str, default=None, help="Verify only providers matching substring")
    parser.add_argument("--apply", action="store_true", help="Persist catalog updates, run_summary.json, and rebuild site")
    parser.add_argument("--skip-rebuild", action="store_true", help="Skip running build.py + verify_matrix.py after --apply")
    parser.add_argument("--no-slack", action="store_true", help="Suppress Slack alerts (dry runs already skip Slack)")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of catalog providers to verify")
    parser.add_argument("--force-all", action="store_true", help="Force verification even if already verified today")
    parser.add_argument("--workers", type=int, default=6, help="Worker pool size (machine docs parallel; Chrome bounded)")
    args = parser.parse_args()

    if not (args.verify or args.scout or args.all or args.route or args.provider):
        parser.print_help()
        sys.exit(1)

    run_verify = bool(args.verify or args.all or args.route or args.provider)
    run_scout = bool(args.scout or args.all)

    key = get_api_key()
    if not key:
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
    initial_prov_count = len(catalog.get("providers", []))
    flags = " ".join(sys.argv[1:])
    print(f"=== FreeSandboxes 3-Route Engine (run_id={run_id}, entry={entry_point}, catalog={initial_prov_count} providers) ===")

    send_slack = bool(args.apply and not args.no_slack and not args.provider and not args.route)
    if send_slack:
        notify_job_started(initial_prov_count, flags, MODEL_CASCADE)

    results = []
    discovered = []
    contradictions = []

    try:
        if run_scout:
            print("\n--- Phase 1: Candidate Frontier Scout ---")
            t_s0 = time.time()
            discovered = scout_frontier(catalog, apply_updates=args.apply, key=key)
            tracer.log_span(
                trace_id,
                "scout.frontier",
                t_s0,
                time.time(),
                attributes={"discovered_count": len(discovered)},
            )
            print(f"Candidate Scout: {len(discovered)} candidates evaluated.")

        if run_verify:
            print("\n--- Phase 2: 3-Route Catalog Verification ---")
            results = verify_catalog(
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

        if args.apply:
            active_dates = [
                p.get("verified", "")
                for p in catalog.get("providers", [])
                if p.get("verified") and not p.get("dead") and p.get("status") != "deprecated"
            ]
            catalog["verified"] = max(active_dates) if active_dates else date.today().isoformat()
            save_json_atomic(PROVIDERS_PATH, catalog)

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
                "routes": _summarize_routes(results),
                "contradictions": contradictions,
                "results": results,
            }
            save_json_atomic(SUMMARY_PATH, summary)

            if not args.skip_rebuild and (ROOT / "build.py").exists():
                build_and_verify_site()

        duration = round(time.time() - t0, 2)
        tracer.log_span(
            trace_id,
            "engine.summary",
            t0,
            time.time(),
            attributes={
                "audited": len(results),
                "active": active_c,
                "changed": changed_c,
                "deprecated": dep_c,
                "inconclusive": inc_c,
                "duration_s": duration,
            },
        )
        tracer.flush()

        print(f"\n=== Completed in {duration}s (active={active_c}, changed={changed_c}, deprecated={dep_c}, inconclusive={inc_c}) ===")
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
