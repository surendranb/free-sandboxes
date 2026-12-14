"""Frontier Scout: Evaluate queued candidate sandbox providers cleanly."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.intake import fetch_machine_docs, fetch_web_route_antigravity
from core.model import call_gemini_json, get_api_key

CANDIDATE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "is_valid_free_tier": {"type": "BOOLEAN"},
        "provider_name": {"type": "STRING"},
        "free_tier_type": {
            "type": "STRING",
            "enum": ["Monthly free", "Trial credits", "Time-limited trial", "Promo free (limited time)", "None"],
        },
        "summary": {"type": "STRING"},
    },
    "required": ["is_valid_free_tier", "provider_name", "free_tier_type", "summary"],
}


def scout_frontier(
    catalog_data: dict,
    apply_updates: bool = False,
    key: Optional[str] = None,
    candidates_path: Optional[Path] = None,
) -> List[dict]:
    """Audit queued sandbox candidate URLs in data/candidates.json via Route 2/3."""
    api_key = key or get_api_key()
    root = Path(__file__).resolve().parent.parent
    cpath = candidates_path or (root / "data" / "candidates.json")
    if not cpath.exists():
        return []

    try:
        queue = json.loads(cpath.read_text(encoding="utf-8"))
    except Exception:
        return []

    if not isinstance(queue, list):
        return []

    known_names = {p.get("name", "").lower() for p in catalog_data.get("providers", [])}
    evaluated: List[dict] = []
    today = date.today().isoformat()

    for item in queue:
        if not isinstance(item, dict) or item.get("status") not in (None, "pending"):
            continue
        pname = item.get("name", "").strip()
        url = item.get("url", "").strip()
        if not pname or not url or pname.lower() in known_names:
            continue

        stub = {"name": pname, "url": url, "docs_url": item.get("docs_url") or url}
        obs = fetch_machine_docs(stub, gemini_key=api_key)
        if not obs.get("ok") and api_key:
            obs = fetch_web_route_antigravity(stub, gemini_key=api_key)

        if obs.get("ok") and api_key:
            prompt = (
                f"Evaluate whether '{pname}' ({url}) offers a hosted cloud sandbox (compute/microVM/container/browser) "
                f"with a genuine $0 free tier or free trial credits (no paid base subscription required).\n\n"
                f"Evidence:\n{obs.get('docs_text', '')[:30000]}"
            )
            try:
                verdict = call_gemini_json(prompt, CANDIDATE_SCHEMA, key=api_key, timeout=45)
                item["status"] = "qualified" if verdict.get("is_valid_free_tier") else "rejected"
                item["evaluated_on"] = today
                item["free_type"] = verdict.get("free_tier_type")
                item["summary"] = verdict.get("summary")
                evaluated.append(item)
            except Exception as e:
                item["status"] = "pending"
                item["last_error"] = str(e)[:120]

    if apply_updates and evaluated:
        tmp = cpath.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(queue, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(cpath)

    return evaluated
