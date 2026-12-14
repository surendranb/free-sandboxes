"""Stage 1 — DISCOVER: Find net-new hosted cloud sandbox companies & tiers every day.

Strictly read-only toward data/providers.json; only appends unseen candidate stubs
into data/candidates.json (status="pending") after Gemini Decisions API triage.
"""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional
import urllib.parse
import urllib.request

from core.decision import parse_noul_prob, query_decisions
from core.intake import UA, fetch_markdown_only
from core.model import get_api_key

HN_SEARCH_URLS = (
    "https://hn.algolia.com/api/v1/search_by_date?query=cloud+sandbox+agent&tags=story&hitsPerPage=15",
    "https://hn.algolia.com/api/v1/search_by_date?query=browser+sandbox+ai&tags=story&hitsPerPage=15",
)
GH_SEARCH_URL = "https://api.github.com/search/repositories?q=cloud+sandbox+agent+in:name,description&sort=updated&per_page=15"
INTEGRATION_LLMS_SOURCES = (
    "https://docs.anchorbrowser.io/llms.txt",
)

_PARTNER_SANDBOX_RE = re.compile(
    r"\[([^\]]{2,40})\]\((https://[^)\s]+/integrations/sandboxes/([^)\s/.]+)\.md)\)",
    re.I,
)


def _norm_host(url: str) -> str:
    host = urllib.parse.urlparse(url).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _http_get_json(url: str, timeout: int = 12) -> Optional[dict]:
    try:
        req = urllib.request.Request(url, headers={**UA, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except Exception:
        return None


def _collect_raw_hits() -> List[Dict[str, str]]:
    hits: List[Dict[str, str]] = []

    # 1. Hacker News Algolia recent stories
    for hn_url in HN_SEARCH_URLS:
        data = _http_get_json(hn_url)
        for h in (data or {}).get("hits", []):
            url = (h.get("url") or "").strip()
            title = (h.get("title") or "").strip()
            if url.startswith("http") and title:
                clean_t = re.sub(r"^(?:Show|Launch|Ask)\s+HN:\s*", "", title, flags=re.I).strip()
                hits.append({
                    "name": clean_t.split(":")[0].split("–")[0].split("-")[0].strip()[:60],
                    "url": url,
                    "title": title,
                    "source": "hn_algolia",
                })

    # 2. GitHub Search repositories
    gh = _http_get_json(GH_SEARCH_URL)
    for repo in (gh or {}).get("items", []):
        hp = (repo.get("homepage") or "").strip()
        if not hp.startswith("http"):
            continue
        name = (repo.get("name") or "").strip()
        desc = (repo.get("description") or "").strip()
        if name:
            hits.append({
                "name": name,
                "url": hp,
                "title": f"{name}: {desc}",
                "source": "github_search",
            })

    # 3. Cross-referenced sandbox integrations in existing llms.txt directories
    for idx_url in INTEGRATION_LLMS_SOURCES:
        ok, _, txt = fetch_markdown_only(idx_url, timeout=10)
        if not ok:
            continue
        for label, doc_url, slug_id in _PARTNER_SANDBOX_RE.findall(txt):
            if slug_id.lower() in ("docker", "e2b", "modal", "daytona", "railway", "fly-sprites"):
                continue
            hits.append({
                "name": label.strip(),
                "url": f"https://{slug_id}.dev",
                "docs_url": f"https://{slug_id}.dev",
                "title": f"{label.strip()} cloud sandbox (listed in {idx_url})",
                "source": "llms_cross_link",
            })

    return hits


def _triage_hits(hits: List[Dict[str, str]], key: Optional[str]) -> List[Dict[str, str]]:
    if not hits:
        return []
    if not key:
        return [h for h in hits if h.get("source") == "llms_cross_link"]

    listing = "\n".join(
        f"[{i}] name={h['name']} | url={h['url']} | info={h['title']} | src={h['source']}"
        for i, h in enumerate(hits[:40])
    )
    questions = {
        f"h{i}": {
            "type": "noul",
            "instructions": f"Is item [{i}] ({h['name']} — {h['title']}) a hosted cloud sandbox/compute/browser product URL (not a blog post, news article, or self-hosted-only library)?",
        }
        for i, h in enumerate(hits[:40])
    }
    resp = query_decisions(listing, questions, key=key)
    kept: List[Dict[str, str]] = []
    for i, h in enumerate(hits[:40]):
        if h.get("source") == "llms_cross_link":
            kept.append(h)
            continue
        p = parse_noul_prob(resp, f"h{i}")
        if p is not None and p >= 0.72:
            kept.append(h)
    return kept


def discover_candidates(
    catalog_data: dict,
    apply_updates: bool = False,
    key: Optional[str] = None,
    candidates_path: Optional[Path] = None,
) -> List[dict]:
    """Stage 1: Poll structured discovery feeds and queue unseen candidates into data/candidates.json."""
    api_key = key or get_api_key()
    root = Path(__file__).resolve().parent.parent
    cpath = candidates_path or (root / "data" / "candidates.json")

    queue: List[dict] = []
    if cpath.exists():
        try:
            loaded = json.loads(cpath.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                queue = loaded
        except Exception:
            queue = []

    known_names = {str(p.get("name", "")).lower().strip() for p in catalog_data.get("providers", [])}
    known_hosts = {_norm_host(p.get("url", "")) for p in catalog_data.get("providers", []) if p.get("url")}
    for c in queue:
        if isinstance(c, dict):
            if c.get("name"):
                known_names.add(str(c["name"]).lower().strip())
            if c.get("url"):
                known_hosts.add(_norm_host(c["url"]))

    raw_hits = _collect_raw_hits()
    unseen = [
        h for h in raw_hits
        if h["name"].lower().strip() not in known_names and _norm_host(h["url"]) not in known_hosts
    ]
    qualified_hits = _triage_hits(unseen, key=api_key)

    today = date.today().isoformat()
    added: List[dict] = []
    for h in qualified_hits:
        nm = h["name"].lower().strip()
        host = _norm_host(h["url"])
        if nm in known_names or host in known_hosts:
            continue
        known_names.add(nm)
        known_hosts.add(host)
        entry = {
            "name": h["name"],
            "url": h["url"],
            "docs_url": h.get("docs_url") or h["url"],
            "source": h["source"],
            "discovered_on": today,
            "status": "pending",
        }
        queue.append(entry)
        added.append(entry)

    if apply_updates and added:
        tmp = cpath.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(queue, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(cpath)

    return added
