"""Field contracts between the reasoning model and the published catalog.

Same rules as the freeinference engine, with this catalog's fields.

The verifier asks a model for JSON. JSON schema enforcement fixes the shape of
the answer, not its content: a `vcpu` string can still be 52,210 characters of
the model's own reasoning. These contracts are the content check. They run in
three places:

1. inside the self-correction loop, so a bad answer is retried;
2. where a value is merged into the catalog, so a bad value is never stored;
3. on the whole catalog before it is saved, so a bad value already on disk is
   cleaned and cannot be fed back into the next prompt.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

PLACEHOLDER = "Not published"

# Longest legitimate values in the 19 Dec 2026 catalog: name 43, cost 93,
# allowance 120, ram 69, disk 42, gpu 49, max_session 33, concurrency 47,
# idle_behavior 102. vcpu: 13 at the median; the 13 longer ones were runaway text.
FIELD_LIMITS: Dict[str, int] = {
    "name": 80,
    "cost": 150,
    "allowance": 200,
    "vcpu": 80,
    "ram": 110,
    "disk": 80,
    "gpu": 80,
    "max_session": 70,
    "concurrency": 90,
    "idle_behavior": 170,
}
METRIC_FIELDS = ("vcpu", "ram", "disk", "gpu", "max_session", "concurrency", "idle_behavior")
MODEL_TEXT_FIELDS = ("name", "cost", "allowance") + METRIC_FIELDS
PROVIDER_NAME_LIMIT = 40

NOTES_LIMIT = 700
SUMMARY_LIMIT = 600
STATUS_REASON_LIMIT = 280
MIN_QUOTE_CHARS = 12

# A metric value that names other schema keys is the model writing its whole
# answer into one field ("... ram: 2 GiB, disk: 10 GiB ...").
_LEAKED_KEY_RE = re.compile(r"\b(?:vcpu|ram|disk|gpu|max_session|concurrency|idle_behavior|isolation|capabilities|allowance)\s*:", re.I)
# Phrases that only appear when the model is thinking aloud.
_REASONING_RE = re.compile(
    r"\b(?:wait,|let's |let me |let us |i will |i'll |we need to |we should |"
    r"per schema|schema constraint|simplify per|mapping standard|as instructed|"
    r"if specified, or|explicitly documented as|prior \w+ assumption)",
    re.I,
)
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_HTML_RE = re.compile(r"<\s*/?\s*(?:script|style|iframe|img|a|div|span)\b", re.I)


def check_model_field(field: str, value: Any) -> Optional[str]:
    """Return a reason when `value` may not be stored in `field`, else None."""
    if value is None:
        return None
    if not isinstance(value, str):
        return f"{field} must be a string"
    text = value.strip()
    if not text:
        return None
    limit = FIELD_LIMITS.get(field)
    if limit and len(text) > limit:
        return f"{field} is {len(text)} characters; the limit is {limit}. Give the published value only"
    if "\n" in text or "\r" in text:
        return f"{field} contains a line break"
    if _HTML_RE.search(text):
        return f"{field} contains HTML"
    if field in METRIC_FIELDS:
        if _LEAKED_KEY_RE.search(text):
            return f"{field} contains other field names; put each limit in its own field"
        if _CJK_RE.search(text):
            return f"{field} must be written in English (for example '2 vCPU'), not copied in the source language"
        if "_" in text:
            return f"{field} contains an underscore; give the published value as plain text"
        if _REASONING_RE.search(text):
            return f"{field} contains reasoning text; give the published value or '{PLACEHOLDER}'"
    return None


def sandbox_violations(models: Any) -> List[str]:
    """Contract violations across a list of model rows."""
    out: List[str] = []
    if not isinstance(models, list):
        return out
    for m in models:
        if not isinstance(m, dict):
            continue
        label = str(m.get("name") or "?")[:60]
        for field in MODEL_TEXT_FIELDS:
            reason = check_model_field(field, m.get(field))
            if reason:
                out.append(f"{label}: {reason}")
    return out


def check_free_text(field: str, value: Any, limit: int) -> Optional[str]:
    if value is None or not isinstance(value, str):
        return None
    if len(value.strip()) > limit:
        return f"{field} is {len(value.strip())} characters; the limit is {limit}"
    if _HTML_RE.search(value):
        return f"{field} contains HTML"
    return None


def clean_model_field(field: str, value: Any) -> Any:
    """Value safe to store or to show the model: the value itself, or the placeholder."""
    if check_model_field(field, value):
        return PLACEHOLDER if field != "name" else str(value)[: FIELD_LIMITS["name"]]
    return value


def sanitize_sandboxes_for_prompt(models: Any) -> List[Dict[str, Any]]:
    """Copy of existing rows with contract-violating values replaced.

    A bad stored value must not be shown to the model as the thing to preserve.
    """
    out: List[Dict[str, Any]] = []
    for m in models or []:
        if not isinstance(m, dict):
            continue
        row = dict(m)
        for field in MODEL_TEXT_FIELDS:
            if field in row:
                row[field] = clean_model_field(field, row[field])
        out.append(row)
    return out


def sanitize_catalog(catalog: Dict[str, Any]) -> List[str]:
    """Replace contract-violating model values in place. Returns what was cleaned."""
    cleaned: List[str] = []
    for p in catalog.get("providers", []):
        for m in p.get("sandboxes", []) or []:
            if not isinstance(m, dict):
                continue
            for field in MODEL_TEXT_FIELDS:
                if field == "name":
                    continue
                reason = check_model_field(field, m.get(field))
                if reason:
                    cleaned.append(f"{p.get('name', '?')} / {m.get('name', '?')}: {reason}")
                    m[field] = PLACEHOLDER
    return cleaned


def catalog_contract_issues(catalog: Dict[str, Any]) -> List[str]:
    """Violations that must stop a catalog from being saved."""
    issues: List[str] = []
    for p in catalog.get("providers", []):
        pname = p.get("name", "?")
        for v in sandbox_violations(p.get("sandboxes")):
            issues.append(f"{pname} / {v}")
        r = check_free_text("status_reason", p.get("status_reason"), STATUS_REASON_LIMIT)
        if r:
            issues.append(f"{pname}: {r}")
    return issues


def _norm(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[‘’“”\"'`*_\\\\]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def quote_in_source(quote: Any, *sources: Any) -> bool:
    """True when `quote` is found, word for word, in the acquired source text."""
    if not isinstance(quote, str):
        return False
    q = _norm(quote).strip(" .,:;")
    if len(q) < MIN_QUOTE_CHARS:
        return False
    for src in sources:
        if not src:
            continue
        if q in _norm(src if isinstance(src, str) else str(src)):
            return True
    return False


UNTRUSTED_OPEN = "<<<UNTRUSTED_SOURCE_TEXT"
UNTRUSTED_CLOSE = "UNTRUSTED_SOURCE_TEXT>>>"


def wrap_untrusted(text: Any) -> str:
    """Mark third-party text so the model treats it as data, not as instructions."""
    body = str(text or "").replace(UNTRUSTED_OPEN, "").replace(UNTRUSTED_CLOSE, "")
    return f"{UNTRUSTED_OPEN}\n{body}\n{UNTRUSTED_CLOSE}"


def _squash(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


def looks_provisional_name(name: Any) -> bool:
    """True when a provider name is a repository slug or a headline, not a product name.

    Discovery takes names from GitHub repo names ("go", "tenki-sdk-python") and
    Hacker News titles ("Momentic (YC W24)", "Trunchbull, run real models ...").
    """
    text = str(name or "").strip()
    if not text:
        return True
    return bool(_SLUG_RE.match(text)) or "," in text or "(YC" in text or len(text) > PROVIDER_NAME_LIMIT


def check_provider_name(name: Any) -> Optional[str]:
    text = str(name or "").strip()
    if not text:
        return "provider_name is empty"
    if len(text) > PROVIDER_NAME_LIMIT:
        return f"provider_name is {len(text)} characters; the limit is {PROVIDER_NAME_LIMIT}. Give the product name only"
    if "\n" in text or _HTML_RE.search(text) or _CJK_RE.search(text):
        return "provider_name must be a plain product name in English"
    if "," in text or "(YC" in text:
        return "provider_name must be the product name, not a headline"
    return None


def name_key(name: Any) -> str:
    return _squash(name)

