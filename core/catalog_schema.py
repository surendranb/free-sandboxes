"""Canonical typed schema & normalization rules shared across core/ and build.py."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

CANONICAL_FREE_TYPES = (
    "Monthly free",
    "Trial credits",
    "Time-limited trial",
    "Promo free (limited time)",
)

PROVIDER_KINDS = (
    "turnkey_sandbox",
    "hyperscaler",
    "cloud_vps",
)

SANDBOX_CAPABILITIES = (
    "compute",
    "browser",
    "gpu",
    "macos",
    "persistent_fs",
    "checkpoints",
)

AGENT_PRIMITIVES = (
    "code_exec",
    "shell",
    "filesystem",
    "browser_cdp",
    "computer_use",
    "mcp_server",
)

ISOLATION_TYPES = (
    "Firecracker",
    "KVM",
    "gVisor",
    "V8 Isolate",
    "Container",
    "Managed Browser",
    "VM",
    "Unknown",
)

PROVIDER_STATUSES = ("active", "stale", "deprecated_pending", "deprecated")

_FREE_TYPE_ALIASES = {
    "monthly free": "Monthly free",
    "monthly": "Monthly free",
    "recurring monthly free": "Monthly free",
    "$0/mo forever": "Monthly free",
    "free forever": "Monthly free",
    "always free": "Monthly free",
    "trial credits": "Trial credits",
    "one-time trial credits": "Trial credits",
    "trial credit": "Trial credits",
    "time-limited trial": "Time-limited trial",
    "time limited trial": "Time-limited trial",
    "window-capped trial": "Time-limited trial",
    "promo free": "Promo free (limited time)",
    "promo free (limited time)": "Promo free (limited time)",
}

_NO_CARD_RE = re.compile(
    r"\b(?:no credit card|no-card|no card|card[- ]free|0 credit card|"
    r"without(?: requiring)? (?:a )?(?:credit card|payment method|card)|"
    r"without upfront payment)\b",
    re.I,
)
_CARD_REQ_RE = re.compile(
    r"(?<!no )(?<!no-)(?<!without )(?<!without a )\b(?:credit card required|card required|payment method required|verified payment method|pre-auth hold|billing account)\b",
    re.I,
)


def normalize_free_type(raw: Any, allowance: str = "", notes: str = "") -> str:
    """Normalize any free_type label into CANONICAL_FREE_TYPES."""
    text = str(raw or "").strip()
    lower = text.lower()
    if lower in _FREE_TYPE_ALIASES:
        return _FREE_TYPE_ALIASES[lower]
    combined = f"{lower} {allowance} {notes}".lower()
    if "promo" in lower:
        return "Promo free (limited time)"
    if "day" in lower and "trial" in lower:
        return "Time-limited trial"
    if "time-limit" in lower or "window" in lower:
        return "Time-limited trial"
    if "credit" in lower or "one-time" in lower:
        return "Trial credits"
    if "month" in lower or "/mo" in combined or "forever" in combined or "always free" in combined or "recurring" in combined:
        return "Monthly free"
    if "trial" in lower:
        return "Time-limited trial" if re.search(r"\b\d+[- ]?day\b", combined) else "Trial credits"
    return "Monthly free"


def normalize_provider_kind(raw: Any, provider_name: str = "") -> str:
    s = str(raw or "").strip().lower()
    if s in PROVIDER_KINDS:
        return s
    pname = provider_name.lower()
    if any(k in pname for k in ("google cloud", "aws", "amazon", "azure", "microsoft", "oracle", "cloudflare")):
        return "hyperscaler"
    if any(k in pname for k in ("digitalocean", "linode", "akamai", "vultr", "koyeb", "hetzner")):
        return "cloud_vps"
    return "turnkey_sandbox"


def normalize_isolation(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    if not s:
        return "Unknown"
    if "v8" in s or "isolate" in s:
        return "V8 Isolate"
    if "firecracker" in s:
        return "Firecracker"
    if "gvisor" in s:
        return "gVisor"
    if "kvm" in s or "qemu" in s:
        return "KVM"
    if "browser" in s or "chromium" in s or "chrome" in s or "playwright" in s:
        return "Managed Browser"
    if "container" in s or "docker" in s or "kata" in s or "oci" in s:
        return "Container"
    if "microvm" in s or "vm" in s:
        return "VM"
    return "Unknown"


def parse_duration_minutes(val: Any) -> Optional[int]:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return int(val) if int(val) > 0 else None
    raw = str(val or "").strip()
    if not raw or raw in ("—", "-"):
        return None
    lower = raw.lower()
    if any(p in lower for p in ("not published", "not specified", "unknown", "unlimited", "no limit", "n/a")):
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(days?|d|hours?|hrs?|h|minutes?|mins?|m)\b", lower)
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2)
    if unit.startswith("d"):
        return int(round(num * 1440))
    if unit.startswith("h"):
        return int(round(num * 60))
    return int(round(num))


def parse_concurrency_cap(val: Any) -> Optional[int]:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return int(val) if int(val) > 0 else None
    raw = str(val or "").strip()
    if not raw or raw in ("—", "-"):
        return None
    lower = raw.lower()
    if any(p in lower for p in ("not published", "not specified", "unknown", "unlimited", "n/a")):
        return None
    m = re.search(r"\b(\d+)\b", raw)
    if not m:
        return None
    n = int(m.group(1))
    return n if n > 0 else None


def infer_card_required(provider: Dict[str, Any], prefer_existing: bool = True) -> bool:
    if prefer_existing and isinstance(provider.get("card_required"), bool):
        return provider["card_required"]
    cost_blob = " ".join(
        f"{s.get('cost', '')} {s.get('allowance', '')}"
        for s in provider.get("sandboxes", [])
        if isinstance(s, dict)
    )
    text = f"{provider.get('notes', '')} {cost_blob}"
    if _CARD_REQ_RE.search(text) and not _NO_CARD_RE.search(text):
        return True
    if "card required" in cost_blob.lower() and "no credit card" not in cost_blob.lower():
        return True
    if _NO_CARD_RE.search(text):
        return False
    return False


def infer_sandbox_capabilities(provider: Dict[str, Any], sandbox: Dict[str, Any]) -> List[str]:
    raw_caps = sandbox.get("capabilities") or provider.get("capabilities") or []
    caps = {str(c).strip().lower() for c in raw_caps if str(c).strip().lower() in SANDBOX_CAPABILITIES}

    blob = " ".join(
        str(x or "")
        for x in (
            provider.get("name"),
            provider.get("notes"),
            sandbox.get("name"),
            sandbox.get("isolation"),
            sandbox.get("gpu"),
            sandbox.get("idle_behavior"),
            sandbox.get("allowance"),
        )
    ).lower()

    if any(k in blob for k in ("browser", "chromium", "playwright", "puppeteer", "computer-use", "stealth", "webdriver")):
        caps.add("browser")
    if any(k in blob for k in ("gpu", "a100", "h100", "t4", "l4", "cuda")):
        if "no gpu" not in blob and "cpu only" not in blob:
            caps.add("gpu")
    if "macos" in blob or "darwin" in blob or "apple silicon" in blob:
        caps.add("macos")
    if any(k in blob for k in ("persistent", "volume", "standby", "snapshot", "checkpoint", "ampere", "droplet", "linode")):
        caps.add("persistent_fs")
    if any(k in blob for k in ("checkpoint", "snapshot", "standby", "memory freeze", "hibernate")):
        caps.add("checkpoints")
    if any(k in blob for k in ("microvm", "firecracker", "kvm", "gvisor", "v8 isolate", "container", "vcpu", "ocpu", "vm", "droplet", "lambda", "cloud run", "worker")):
        caps.add("compute")
    if not caps:
        caps.add("compute")

    order = {c: idx for idx, c in enumerate(SANDBOX_CAPABILITIES)}
    return sorted(caps, key=lambda c: order.get(c, 999))


def infer_agent_primitives(provider: Dict[str, Any]) -> List[str]:
    explicit = {
        str(x).strip().lower()
        for x in (provider.get("agent_primitives") or [])
        if str(x).strip().lower() in AGENT_PRIMITIVES
    }
    caps = set(provider.get("capabilities") or [])
    blob = f"{provider.get('name', '')} {provider.get('notes', '')} {provider.get('mcp_url', '')}".lower()
    if "compute" in caps:
        explicit.add("code_exec")
        if provider.get("provider_kind") in ("turnkey_sandbox", "cloud_vps") or "vm" in blob or "container" in blob:
            explicit.add("shell")
    if "persistent_fs" in caps:
        explicit.add("filesystem")
    if "browser" in caps:
        explicit.add("browser_cdp")
    if any(k in blob for k in ("computer use", "computer-use", "headful", "desktop", "computer controls")):
        explicit.add("computer_use")
    if provider.get("mcp_url") or "mcp" in blob:
        explicit.add("mcp_server")
    order = {c: idx for idx, c in enumerate(AGENT_PRIMITIVES)}
    return sorted(explicit or {"code_exec"}, key=lambda c: order.get(c, 999))


def enrich_catalog_types(catalog_data: Dict[str, Any]) -> Dict[str, Any]:
    """Backfill canonical typed fields across every provider and sandbox runtime in-place."""
    for p in catalog_data.get("providers", []):
        p["provider_kind"] = normalize_provider_kind(p.get("provider_kind"), p.get("name", ""))
        sboxes = p.get("sandboxes", [])
        sample_cost = " ".join(
            f"{s.get('cost', '')} {s.get('allowance', '')}" for s in sboxes[:2] if isinstance(s, dict)
        )
        p["free_type"] = normalize_free_type(
            p.get("free_type"),
            allowance=sample_cost,
            notes=p.get("notes", ""),
        )
        p["card_required"] = infer_card_required(p, prefer_existing=isinstance(p.get("card_required"), bool))
        if p.get("status") not in PROVIDER_STATUSES:
            p["status"] = "deprecated" if p.get("dead") else "active"
        if not isinstance(p.get("failure_streak"), int) or p["failure_streak"] < 0:
            p["failure_streak"] = 2 if p["status"] == "deprecated" else 0

        prov_caps: set[str] = set()
        for s in sboxes:
            if not isinstance(s, dict):
                continue
            s["isolation"] = normalize_isolation(s.get("isolation"))
            s["capabilities"] = infer_sandbox_capabilities(p, s)
            prov_caps.update(s["capabilities"])
            s["max_session_minutes"] = parse_duration_minutes(s.get("max_session_minutes") or s.get("max_session"))
            s["concurrency_cap"] = parse_concurrency_cap(s.get("concurrency_cap") or s.get("concurrency"))
        order = {c: idx for idx, c in enumerate(SANDBOX_CAPABILITIES)}
        p["capabilities"] = sorted(prov_caps or {"compute"}, key=lambda c: order.get(c, 999))
        p["agent_primitives"] = infer_agent_primitives(p)
    return catalog_data
