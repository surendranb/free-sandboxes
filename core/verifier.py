"""Catalog Verifier: Reason over 3-route observations using gemini-3.5-flash-lite with strict Write Gate."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
import json
import threading
import time
from typing import Any, Dict, List, Optional

from core.catalog_schema import (
    CANONICAL_FREE_TYPES,
    ISOLATION_TYPES,
    PROVIDER_STATUSES,
    SANDBOX_CAPABILITIES,
    infer_card_required,
    infer_sandbox_capabilities,
    normalize_free_type,
    normalize_isolation,
    parse_concurrency_cap,
    parse_duration_minutes,
)
from core.intake import (
    acquire_observation,
    fetch_web_route_antigravity,
    normalize_sandbox_key,
    resolve_route,
)
from core.model import call_with_self_correction, get_api_key
from core.telemetry import classify_http_status, tracer

ALLOWED_FREE_TYPES = set(CANONICAL_FREE_TYPES)

VERIFIER_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "status": {
            "type": "STRING",
            "enum": ["active", "changed", "deprecated", "inconclusive"],
        },
        "is_free_active": {"type": "BOOLEAN"},
        "payment_method_required": {"type": "BOOLEAN"},
        "free_type": {"type": "STRING", "enum": list(CANONICAL_FREE_TYPES)},
        "sandboxes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "name": {"type": "STRING"},
                    "cost": {"type": "STRING"},
                    "allowance": {"type": "STRING"},
                    "capabilities": {
                        "type": "ARRAY",
                        "items": {"type": "STRING", "enum": list(SANDBOX_CAPABILITIES)},
                    },
                    "isolation": {"type": "STRING", "enum": list(ISOLATION_TYPES)},
                    "vcpu": {"type": "STRING"},
                    "ram": {"type": "STRING"},
                    "disk": {"type": "STRING"},
                    "gpu": {"type": "STRING"},
                    "max_session": {"type": "STRING"},
                    "concurrency": {"type": "STRING"},
                    "idle_behavior": {"type": "STRING"},
                },
                "required": ["name", "cost", "allowance", "capabilities", "isolation"],
            },
        },
        "notes": {"type": "STRING"},
        "summary": {"type": "STRING"},
    },
    "required": ["status", "is_free_active", "sandboxes", "summary"],
}


def validate_verification_output(data: dict) -> Optional[str]:
    """Semantic validator for self-correction loop."""
    if not isinstance(data, dict):
        return "Output must be a JSON object"
    status = data.get("status")
    if status not in ("active", "changed", "deprecated", "inconclusive"):
        return f"Invalid status: {status}"
    if not isinstance(data.get("is_free_active"), bool):
        return "is_free_active must be a boolean"
    if not isinstance(data.get("summary"), str) or not data["summary"].strip():
        return "summary must be a non-empty string"
    if not isinstance(data.get("sandboxes"), list):
        return "sandboxes must be a list"
    ft = data.get("free_type")
    if ft:
        norm_ft = normalize_free_type(ft)
        if norm_ft not in ALLOWED_FREE_TYPES:
            return f"free_type '{ft}' must be one of {sorted(ALLOWED_FREE_TYPES)}"
        data["free_type"] = norm_ft
    if status in ("active", "changed") and data.get("is_free_active") and not data["sandboxes"]:
        return "Active/changed free sandbox provider must include at least 1 sandbox runtime in `sandboxes`"
    return None


def _build_reason_prompt(provider: Dict[str, Any], obs: Dict[str, Any]) -> str:
    route = obs["route"]
    pname = provider.get("name", "Unknown")
    existing = provider.get("sandboxes", [])
    acq_mode = (obs.get("agent_meta") or {}).get("acquisition_mode", route)

    return (
        f"You are the catalog verification reasoning engine for FreeSandboxes.dev.\n"
        f"ACQUISITION ROUTE: {route.upper()} ({acq_mode})\n\n"
        f"PROVIDER: {pname}\n"
        f"Current Catalog Entry:\n"
        f"- free_type: {provider.get('free_type')}\n"
        f"- url: {provider.get('url')} | docs_url: {provider.get('docs_url')}\n"
        f"- notes: {provider.get('notes', '')}\n"
        f"- existing_sandboxes ({len(existing)}): {json.dumps(existing, ensure_ascii=False)}\n\n"
        f"LATEST ACQUIRED TRUTH:\n"
        f"source_urls: {obs.get('source_urls', [])}\n"
        f"payload:\n{json.dumps(obs.get('payload', {}), ensure_ascii=False)}\n\n"
        f"docs_text:\n{obs.get('docs_text', '')}\n\n"
        "Instructions:\n"
        "1. Set `status`:\n"
        "   - 'active': confirmed $0 free cloud sandbox tier active, matching current entry.\n"
        "   - 'changed': confirmed $0 free tier active, with updated quotas/credits/card policy/specs (or populating an empty stub).\n"
        "   - 'deprecated': explicitly requires a paid subscription to unlock sandboxes (e.g. $5/mo Workers Paid), bills compute from minute one with zero free allowance/credit, or discontinued.\n"
        "   - 'inconclusive': machine docs lacked pricing/free-tier/quota confirmation (e.g. SDK docs only without pricing terms) so Route 3 Antigravity Chrome should verify the pricing page live.\n"
        "2. Set `is_free_active` (true ONLY if a developer/agent can run hosted cloud sandboxes for $0 without paying first).\n"
        "3. Set `payment_method_required` accurately (true if credit card, billing verification, or pre-auth hold is required even for free tier/credits; false if card-free).\n"
        "4. Pick canonical `free_type`:\n"
        "   - 'Monthly free' ($0/mo recurring allowance or forever free tier resetting monthly)\n"
        "   - 'Trial credits' (one-time upfront $ or compute credit with no monthly renewal)\n"
        "   - 'Time-limited trial' (fixed-day window like 14-day or 30-day trial)\n"
        "   - 'Promo free (limited time)' (temporary launch promo)\n"
        "5. Populate `sandboxes` with each distinct free sandbox runtime/tier offered (1-4 entries max per provider, e.g. 'Cloud Sandbox', 'GPU Sandbox', 'macOS Devbox', 'Browser Session').\n"
        "   - `capabilities`: subset of ['compute', 'browser', 'gpu', 'macos', 'persistent_fs', 'checkpoints'] — compute and browser are non-exclusive feature tags.\n"
        "   - `isolation`: one of ['Firecracker', 'KVM', 'gVisor', 'Container', 'Managed Browser', 'VM', 'Unknown'].\n"
        "   - Keep metrics exact and concise (e.g. `allowance`: '200 vCPU-hrs/mo', `max_session`: '45m' or '24h', `concurrency`: '10 concurrent'). Use 'Not published' when omitted upstream; NEVER invent numbers.\n"
        "6. Write a concise 1-2 sentence `summary` explaining what was verified and citing exact quotas/terms observed."
    )


def _pick_metric(new_val: Any, old_val: Any, fallback: str) -> str:
    s_new = str(new_val or "").strip()
    s_old = str(old_val or "").strip()
    placeholder = {"", "not published", "unknown", "none", "n/a"}
    if s_new and s_new.lower() not in placeholder:
        return s_new
    if s_old and s_old.lower() not in placeholder:
        return s_old
    return s_new or s_old or fallback


def _dedup_and_merge_sandboxes(
    proposed_sandboxes: List[Dict[str, Any]],
    existing_sandboxes: List[Dict[str, Any]],
    today: str,
    provider: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    old_by_exact = {str(s.get("name", "")).lower().strip(): s for s in existing_sandboxes}
    old_by_norm = {normalize_sandbox_key(s.get("name", "")): s for s in existing_sandboxes if s.get("name")}
    prov_ctx = provider or {}

    seen_norm: Dict[str, Dict[str, Any]] = {}
    ordered_keys: List[str] = []

    for s in proposed_sandboxes:
        if not isinstance(s, dict):
            continue
        raw_name = str(s.get("name") or "").strip()
        if not raw_name:
            continue
        norm = normalize_sandbox_key(raw_name)
        if not norm or norm in seen_norm:
            continue

        old = old_by_exact.get(raw_name.lower()) or old_by_norm.get(norm) or {}
        cost = _pick_metric(s.get("cost"), old.get("cost"), "$0")
        allowance = _pick_metric(s.get("allowance"), old.get("allowance"), "See pricing")
        isolation = normalize_isolation(s.get("isolation") or old.get("isolation"))
        max_session = _pick_metric(s.get("max_session"), old.get("max_session"), "Not published")
        concurrency = _pick_metric(s.get("concurrency"), old.get("concurrency"), "Not published")
        vcpu = _pick_metric(s.get("vcpu"), old.get("vcpu"), "Not published")
        ram = _pick_metric(s.get("ram"), old.get("ram"), "Not published")
        disk = _pick_metric(s.get("disk"), old.get("disk"), "Not published")
        gpu = _pick_metric(s.get("gpu"), old.get("gpu"), "None")
        idle_behavior = _pick_metric(s.get("idle_behavior"), old.get("idle_behavior"), "Not published")

        caps = infer_sandbox_capabilities(
            prov_ctx,
            {
                "name": raw_name,
                "capabilities": s.get("capabilities") or old.get("capabilities"),
                "isolation": isolation,
                "gpu": gpu,
                "idle_behavior": idle_behavior,
                "allowance": allowance,
            },
        )

        merged = {
            "name": raw_name,
            "cost": cost,
            "allowance": allowance,
            "capabilities": caps,
            "isolation": isolation,
            "vcpu": vcpu,
            "ram": ram,
            "disk": disk,
            "gpu": gpu,
            "max_session": max_session,
            "max_session_minutes": parse_duration_minutes(max_session),
            "concurrency": concurrency,
            "concurrency_cap": parse_concurrency_cap(concurrency),
            "idle_behavior": idle_behavior,
            "verified": today,
        }
        seen_norm[norm] = merged
        ordered_keys.append(norm)

    return [seen_norm[k] for k in ordered_keys]


def apply_write_gate(
    provider: Dict[str, Any],
    obs: Dict[str, Any],
    verdict: Dict[str, Any],
    today: str,
    apply_updates: bool,
) -> Dict[str, Any]:
    """Enforce strict integrity gates before mutating a provider in data/providers.json."""
    route = obs["route"]
    status = verdict.get("status", "inconclusive")
    is_free = bool(verdict.get("is_free_active"))
    old_sandboxes = list(provider.get("sandboxes", []))
    proposed = verdict.get("sandboxes") or []

    outcome = {
        "write_applied": False,
        "review_required": False,
        "review_reason": "",
        "sandboxes_before": len(old_sandboxes),
        "sandboxes_after": len(old_sandboxes),
    }

    if not obs.get("ok") or status == "inconclusive":
        if apply_updates and obs.get("ok") and verdict.get("is_free_active") is False:
            streak = int(provider.get("failure_streak") or 0) + 1
            provider["failure_streak"] = streak
            provider["status"] = "deprecated" if streak >= 2 else "deprecated_pending"
            provider["dead"] = streak >= 2
            provider["status_reason"] = str(verdict.get("summary") or "Free tier verification failed.")[:280]
            if isinstance(verdict.get("payment_method_required"), bool) and verdict["payment_method_required"]:
                provider["card_required"] = True
        return outcome

    if status == "deprecated" or not is_free:
        outcome["review_required"] = True
        if apply_updates:
            streak = int(provider.get("failure_streak") or 0) + 1
            provider["failure_streak"] = streak
            provider["status"] = "deprecated" if streak >= 2 else "deprecated_pending"
            provider["dead"] = streak >= 2
            provider["status_reason"] = str(verdict.get("summary") or "Deprecation or paywall flagged.")[:280]
            if isinstance(verdict.get("payment_method_required"), bool) and verdict["payment_method_required"]:
                provider["card_required"] = True
            outcome["review_reason"] = (
                f"Corroborated deprecation/paywall (streak={streak}); quarantined."
                if streak >= 2
                else "Deprecation or paywall flagged; preserved catalog pending corroboration."
            )
        else:
            outcome["review_reason"] = "Deprecation or paywall flagged; preserved catalog pending corroboration."
        return outcome

    merged_sandboxes = _dedup_and_merge_sandboxes(proposed, old_sandboxes, today, provider=provider)

    if route == "web" and len(old_sandboxes) >= 2 and merged_sandboxes and len(merged_sandboxes) < len(old_sandboxes) * 0.5:
        outcome["review_required"] = True
        outcome["review_reason"] = (
            f"Web verdict proposed shrinking sandboxes from {len(old_sandboxes)} to {len(merged_sandboxes)}; blocked by Write Gate."
        )
        return outcome

    final_sandboxes = merged_sandboxes if merged_sandboxes else [
        {**s, "verified": today} for s in old_sandboxes
    ]
    if not final_sandboxes:
        outcome["review_required"] = True
        outcome["review_reason"] = "Verdict yielded 0 sandboxes while claiming free tier active; blocked."
        return outcome

    outcome["sandboxes_after"] = len(final_sandboxes)
    if not apply_updates:
        return outcome

    provider["sandboxes"] = final_sandboxes
    provider["verified"] = today
    acq_mode = (obs.get("agent_meta") or {}).get("acquisition_mode") or route
    provider["verified_method"] = "live-probe" if acq_mode in ("feed", "api") else "docs"
    provider["failure_streak"] = 0
    provider["status"] = "active"
    provider.pop("dead", None)
    provider.pop("status_reason", None)

    prov_caps: set[str] = set()
    for s in final_sandboxes:
        prov_caps.update(s.get("capabilities") or [])
    order = {c: idx for idx, c in enumerate(SANDBOX_CAPABILITIES)}
    provider["capabilities"] = sorted(prov_caps or {"compute"}, key=lambda c: order.get(c, 999))

    if verdict.get("free_type"):
        provider["free_type"] = normalize_free_type(
            verdict["free_type"],
            allowance=" ".join(str(s.get("allowance", "")) for s in final_sandboxes[:2]),
            notes=str(verdict.get("notes") or provider.get("notes") or ""),
        )
    if verdict.get("notes") and str(verdict["notes"]).strip():
        provider["notes"] = str(verdict["notes"]).strip()
    if isinstance(verdict.get("payment_method_required"), bool):
        provider["card_required"] = verdict["payment_method_required"]
    else:
        provider["card_required"] = infer_card_required(provider, prefer_existing=False)

    outcome["write_applied"] = True
    return outcome


def verify_provider(
    provider: Dict[str, Any],
    key: Optional[str] = None,
    apply_updates: bool = False,
    today: Optional[str] = None,
    trace_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Acquire observation, reason with gemini-3.5-flash-lite, escalate inconclusive docs to Antigravity Chrome, apply Write Gate."""
    today = today or date.today().isoformat()
    pname = provider.get("name", "Unknown")
    route = resolve_route(provider)
    t0 = time.time()

    obs = acquire_observation(provider, gemini_key=key)
    acq_mode = (obs.get("agent_meta") or {}).get("acquisition_mode") or obs.get("route", route)

    def _reason(cur_obs: Dict[str, Any]) -> Dict[str, Any]:
        prompt = _build_reason_prompt(provider, cur_obs)
        return call_with_self_correction(
            prompt,
            VERIFIER_SCHEMA,
            validate_verification_output,
            key=key,
        )

    if not obs.get("ok"):
        verdict = {
            "status": "inconclusive",
            "is_free_active": None,
            "sandboxes": [],
            "summary": f"{route} acquisition failed ({obs.get('error_code')}): {obs.get('docs_text', '')[:160]}",
        }
    else:
        verdict = _reason(obs)
        # Escalate llms.txt/.md -> Antigravity Chrome ONLY when docs were genuinely inconclusive, NEVER on Gemini API outages
        if (
            acq_mode == "llms_md"
            and verdict.get("status") == "inconclusive"
            and not verdict.get("_model_failed")
            and key
        ):
            chrome_obs = fetch_web_route_antigravity(provider, gemini_key=key)
            acq_mode = "llms_then_chrome"
            obs = chrome_obs
            if chrome_obs.get("ok"):
                verdict = _reason(chrome_obs)
            else:
                verdict = {
                    "status": "inconclusive",
                    "is_free_active": None,
                    "sandboxes": [],
                    "summary": f"llms.txt inconclusive & Chrome fallback failed ({chrome_obs.get('error_code')})",
                }

    gate = apply_write_gate(provider, obs, verdict, today=today, apply_updates=apply_updates)
    duration_s = round(time.time() - t0, 2)

    if trace_id:
        meta = obs.get("agent_meta") or {}
        tracer.log_span(
            trace_id,
            f"verify.{route}",
            t0,
            time.time(),
            attributes={
                "provider.name": pname,
                "route": route,
                "acquisition_mode": acq_mode,
                "http.status_class": classify_http_status(obs.get("http_status"), obs.get("error_code")),
                "verdict.status": verdict.get("status", "inconclusive"),
                "write_applied": gate["write_applied"],
                "review_required": gate["review_required"],
                "antigravity.steps": meta.get("steps"),
                "antigravity.tokens": meta.get("total_tokens"),
            },
            status_code=1 if obs.get("ok") else 2,
            status_message=verdict.get("summary", "")[:200],
        )

    return {
        "provider": pname,
        "route": route,
        "acquisition_mode": acq_mode,
        "ok": obs.get("ok", False),
        "status": verdict.get("status", "inconclusive"),
        "is_free_active": verdict.get("is_free_active"),
        "summary": verdict.get("summary", ""),
        "duration_s": duration_s,
        **gate,
    }


def audit_catalog_quality(catalog_data: dict) -> List[str]:
    """Validate structural invariants on data/providers.json."""
    issues: List[str] = []
    seen_names: set[str] = set()
    for p in catalog_data.get("providers", []):
        pname = p.get("name", "")
        if pname in seen_names:
            issues.append(f"Duplicate provider: {pname}")
        seen_names.add(pname)
        if p.get("free_type") not in CANONICAL_FREE_TYPES:
            issues.append(f"{pname}: non-canonical free_type '{p.get('free_type')}'")
        if not isinstance(p.get("card_required"), bool):
            issues.append(f"{pname}: missing boolean card_required")
        if p.get("status") not in PROVIDER_STATUSES:
            issues.append(f"{pname}: invalid status '{p.get('status')}'")
        if not isinstance(p.get("failure_streak"), int) or p["failure_streak"] < 0:
            issues.append(f"{pname}: invalid failure_streak '{p.get('failure_streak')}'")
        sboxes = p.get("sandboxes", [])
        if not sboxes and not p.get("dead") and p.get("status") != "deprecated":
            issues.append(f"{pname}: 0 sandboxes listed")
        for s in sboxes:
            if not set(s.get("capabilities") or []).issubset(SANDBOX_CAPABILITIES):
                issues.append(f"{pname}/{s.get('name')}: invalid capabilities {s.get('capabilities')}")
            if s.get("isolation") not in ISOLATION_TYPES:
                issues.append(f"{pname}/{s.get('name')}: invalid isolation {s.get('isolation')!r}")
    return issues


def verify_catalog(
    catalog_data: dict,
    route_filter: Optional[str] = None,
    provider_filter: Optional[str] = None,
    limit: Optional[int] = None,
    apply_updates: bool = False,
    force_all: bool = False,
    workers: int = 6,
    trace_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Run parallel 3-route verification across eligible providers."""
    today = date.today().isoformat()
    key = get_api_key()
    candidates = []
    for p in catalog_data.get("providers", []):
        if p.get("dead") or p.get("status") == "deprecated":
            continue
        if provider_filter and provider_filter.lower() not in p.get("name", "").lower():
            continue
        if route_filter and resolve_route(p) != route_filter:
            continue
        if not force_all and not provider_filter and p.get("verified") == today and p.get("sandboxes"):
            continue
        candidates.append(p)

    if limit:
        candidates = candidates[:limit]

    results: List[Dict[str, Any]] = []
    lock = threading.Lock()

    def _run_one(prov: Dict[str, Any]) -> Dict[str, Any]:
        res = verify_provider(prov, key=key, apply_updates=apply_updates, today=today, trace_id=trace_id)
        with lock:
            print(
                f"  [{res['route'].upper()}:{res['acquisition_mode']}] {res['provider']} -> "
                f"{res['status'].upper()} ({res['sandboxes_before']}->{res['sandboxes_after']} sandboxes, {res['duration_s']}s)"
            )
            if res["review_required"]:
                print(f"    [WRITE GATE] {res['review_reason']}")
        return res

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(candidates) or 1))) as pool:
        futs = [pool.submit(_run_one, p) for p in candidates]
        for f in as_completed(futs):
            results.append(f.result())

    return results
