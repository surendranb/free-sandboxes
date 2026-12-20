"""Unified acquisition layer for the 3 routes: Open Feeds, APIs + Machine Docs (llms.txt/.md), and Antigravity Cloud Client."""

from __future__ import annotations

from core.limits import BudgetExhausted, get_budget

import hashlib
import html as _html
import json
import re
import threading
import time
from typing import Any, Dict, List, Optional
import urllib.error
import urllib.parse
import urllib.request

from core.decision import parse_noul_prob, query_decisions
from core.model import call_gemini_json

UA = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
    )
}
MD_HEADERS = {
    **UA,
    "Accept": "text/markdown, text/plain;q=0.9, application/json;q=0.8",
}

INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
ANTIGRAVITY_AGENT = "antigravity-preview-09-2026"
MAX_TOTAL_TOKENS = 80000
MAX_DOCS_CHARS = 120000
# One browser agent at a time: a single run uses 90K-230K tokens against a
# limit of 100K tokens per minute, so two at once throttle each other.
_CHROME_SEMAPHORE = threading.Semaphore(1)
# Tokens a run is expected to use in its first minute. The real total is
# charged to the budget when the run ends.
AGENT_TOKENS_PER_MINUTE = 75_000
CHROME_ATTEMPTS = 2
CHROME_RETRYABLE = {"AGENT_TIMEOUT", "AGENT_INCOMPLETE", "AGENT_FAILED", "TIMEOUT", "AGENT_INIT_ERROR"}

FEED_ENDPOINTS: Dict[str, str] = {}
API_ENDPOINTS: Dict[str, str] = {}

LLMS_INDEX_HINTS: Dict[str, List[str]] = {
    "Freestyle": ["https://docs.freestyle.sh/llms.txt", "https://www.freestyle.sh/llms.txt"],
    "Modal Sandboxes": ["https://modal.com/llms.txt", "https://modal.com/docs/llms.txt"],
    "Upstash Box": ["https://upstash.com/docs/llms.txt"],
    "Tensorlake": ["https://docs.tensorlake.ai/llms.txt"],
    "Vercel Sandbox": ["https://vercel.com/docs/llms.txt"],
    "Railway Sandboxes": ["https://docs.railway.com/llms.txt"],
    "Koyeb": ["https://www.koyeb.com/docs/llms.txt"],
    "Daytona": ["https://www.daytona.io/docs/llms.txt"],
    "Blaxel": ["https://docs.blaxel.ai/llms.txt"],
    "E2B": ["https://e2b.dev/docs/llms.txt"],
    "Namespace": ["https://namespace.so/docs/llms.txt", "https://namespace.so/llms.txt"],
    "Fly.io Sprites": ["https://fly.io/docs/llms.txt", "https://sprites.dev/llms.txt"],
    "Baseten Sandboxes": ["https://docs.baseten.co/llms.txt"],
    "Cloudflare Sandbox": ["https://developers.cloudflare.com/sandbox/llms.txt", "https://developers.cloudflare.com/llms.txt"],
    "Render Sandboxes": ["https://render.com/docs/llms.txt"],
    "Steel": ["https://docs.steel.dev/llms.txt"],
    "Browserbase": ["https://docs.browserbase.com/llms.txt"],
    "Anchor Browser": ["https://docs.anchorbrowser.io/llms.txt"],
    "Hyperbrowser": ["https://docs.hyperbrowser.ai/llms.txt"],
    "Browserless": ["https://docs.browserless.io/llms.txt"],
    "Kernel": ["https://www.onkernel.com/docs/llms.txt", "https://www.kernel.sh/docs/llms.txt"],
    "Cloudflare Workers": ["https://developers.cloudflare.com/workers/llms.txt", "https://developers.cloudflare.com/llms.txt"],
    "AWS": ["https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/llms.txt"],
    "DigitalOcean": ["https://docs.digitalocean.com/llms.txt"],
    "Linode (Akamai)": ["https://techdocs.akamai.com/cloud-computing/llms.txt"],
    "Vultr": ["https://docs.vultr.com/llms.txt"],
}

REQUIRED_MD_URLS: Dict[str, List[str]] = {
    "Vercel Sandbox": ["https://vercel.com/docs/vercel-sandbox.md", "https://vercel.com/docs/vercel-sandbox/pricing.md"],
    "Upstash Box": ["https://upstash.com/docs/box/overall/pricing.md"],
    "Modal Sandboxes": ["https://modal.com/llms.txt", "https://modal.com/docs/guide/billing.md", "https://modal.com/docs/guide/sandbox-resources.md"],
    "Anchor Browser": ["https://docs.anchorbrowser.io/pricing.md"],
    "Kernel": ["https://www.kernel.sh/docs/info/pricing.md", "https://www.kernel.sh/docs/browsers/concurrency-and-limits.md"],
    "Cloudflare Workers": [
        "https://developers.cloudflare.com/workers/platform/pricing/index.md",
        "https://developers.cloudflare.com/workers/platform/limits/index.md",
        "https://developers.cloudflare.com/containers/pricing/index.md",
    ],
}

LLMS_NAV_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "urls": {
            "type": "ARRAY",
            "items": {"type": "STRING"},
        }
    },
    "required": ["urls"],
}

MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
CHALLENGE_MARKERS = (
    "just a moment...",
    "checking your browser",
    "attention required! | cloudflare",
    "verify you are human",
    "enable javascript and cookies to continue",
    "access denied | cloudflare",
)


def normalize_sandbox_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")


def make_observation(
    route: str,
    provider: str,
    ok: bool,
    http_status: Optional[int] = None,
    error_code: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
    docs_text: str = "",
    agent_meta: Optional[Dict[str, Any]] = None,
    source_urls: Optional[List[str]] = None,
) -> Dict[str, Any]:
    docs_sha = hashlib.sha256(docs_text.encode("utf-8")).hexdigest()[:16] if docs_text else ""
    return {
        "route": route,
        "provider": provider,
        "ok": ok,
        "http_status": http_status,
        "error_code": error_code,
        "payload": payload or {},
        "docs_text": docs_text,
        "docs_sha256": docs_sha,
        "agent_meta": agent_meta or {},
        "source_urls": source_urls or [],
    }


def resolve_route(provider: Dict[str, Any]) -> str:
    channel = str(provider.get("channel") or "").lower().strip()
    pname = provider.get("name", "")
    if channel == "feed" or pname in FEED_ENDPOINTS or provider.get("feed_url"):
        return "feed"
    if channel == "api" or pname in API_ENDPOINTS:
        return "api"
    return "web"


def _http_get_text(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 20) -> tuple[int, str, str]:
    req = urllib.request.Request(url, headers=headers or UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        ct = r.headers.get("Content-Type", "")
        raw = r.read().decode("utf-8", errors="ignore")
        return r.status, ct, raw


def _is_challenge(text: str) -> bool:
    low = text.lower()
    return any(marker in low for marker in CHALLENGE_MARKERS)


def _looks_like_html(text: str) -> bool:
    head = text.lstrip()[:350].lower()
    return (
        head.startswith(("<!doctype", "<html", "<?xml"))
        or "<head>" in head
        or "<script" in head
        or _is_challenge(head)
    )


def fetch_markdown_only(url: str, timeout: int = 12) -> tuple[bool, int, str]:
    """Fetch machine-readable Markdown / plain text only; strictly reject HTML shells."""
    if not url:
        return False, 0, ""
    try:
        status, ct, raw = _http_get_text(url, headers=MD_HEADERS, timeout=timeout)
        if status >= 400 or not raw.strip():
            return False, status, ""
        if "text/html" in ct.lower() or _looks_like_html(raw):
            return False, status, ""
        return True, status, raw.strip()[:MAX_DOCS_CHARS]
    except Exception:
        return False, 0, ""


def _select_llms_links(
    provider_name: str,
    llms_text: str,
    base_origin: str,
    gemini_key: Optional[str] = None,
) -> List[str]:
    """Select top 1-3 pricing/sandbox/quota/limit links from an llms.txt index."""
    candidates: List[tuple[str, str]] = []
    seen = set()
    for label, href in MD_LINK_RE.findall(llms_text):
        full = urllib.parse.urljoin(base_origin + "/", href) if href.startswith("/") else href
        if full not in seen and full.startswith("http"):
            seen.add(full)
            candidates.append((label.strip(), full))

    if not candidates:
        return []

    hint_re = re.compile(
        r"(pric|free|sandbox|quota|limit|credit|plan|tier|billing|usage|box|microvm|browser|concurrency|session|gpu)",
        re.I,
    )
    shortlisted = [c for c in candidates if hint_re.search(c[0]) or hint_re.search(c[1])]
    pool = (shortlisted if shortlisted else candidates)[:60]

    if gemini_key and len(pool) > 3:
        # Try zero-output-token Gemini Decisions API first to rank candidate URLs without burning 15-RPM generative budget
        q_items = {
            f"u{idx}": {
                "type": "noul",
                "instructions": f"Is this documentation link for {provider_name} relevant to free tier pricing, credits, limits, quotas, or billing? [{lbl}] {u}",
            }
            for idx, (lbl, u) in enumerate(pool[:40])
        }
        dec_resp = query_decisions(
            f"Provider: {provider_name}\nCandidate documentation links:\n" + "\n".join(f"- [{l}] {u}" for l, u in pool[:40]),
            q_items,
            key=gemini_key,
        )
        if dec_resp:
            scored = []
            for idx, (_, u) in enumerate(pool[:40]):
                p = parse_noul_prob(dec_resp, f"u{idx}")
                if p is not None:
                    scored.append((p, u))
            if scored:
                scored.sort(key=lambda x: x[0], reverse=True)
                top = [u for p, u in scored[:3] if p >= 0.45]
                if top:
                    return top

        listing = "\n".join(f"- [{lbl}] {u}" for lbl, u in pool)
        prompt = (
            f"Provider: {provider_name}\n"
            "From these links in `llms.txt`, pick the top 1 to 3 URLs most likely to state "
            "free tier eligibility, pricing, credits, sandbox quotas, concurrency limits, session timeouts, or card requirements:\n"
            f"{listing}"
        )
        try:
            picked = call_gemini_json(prompt, LLMS_NAV_SCHEMA, key=gemini_key, timeout=20).get("urls", [])
            valid_set = {u for _, u in candidates}
            chosen = [u for u in picked if u in valid_set][:3]
            if chosen:
                return chosen
        except Exception:
            pass

    return [u for _, u in pool[:3]]


def fetch_machine_docs(provider: Dict[str, Any], gemini_key: Optional[str] = None) -> Dict[str, Any]:
    """Agent-native Markdown intake (url.md, Accept: text/markdown, llms.txt + linked .md docs)."""
    pname = provider.get("name", "Unknown")
    urls_to_check = [u for u in (provider.get("docs_url"), provider.get("url")) if u]
    primary_url = urls_to_check[0] if urls_to_check else ""

    chunks: List[str] = []
    fetched_urls: List[str] = []

    def _add_md(u: str, cap: int = 55000) -> bool:
        if not u or u in fetched_urls:
            return False
        ok, _, txt = fetch_markdown_only(u)
        if not ok or len(txt) < 60:
            return False
        fetched_urls.append(u)
        chunks.append(f"[SOURCE: {u}]\n{txt[:cap]}")
        return True

    for req_u in REQUIRED_MD_URLS.get(pname, []):
        _add_md(req_u, cap=40000)

    for u in urls_to_check:
        parsed = urllib.parse.urlparse(u)
        if parsed.path and parsed.path != "/" and not u.endswith((".md", ".html", ".txt")):
            _add_md(u.rstrip("/") + ".md")
        _add_md(u)

    index_candidates: List[str] = list(LLMS_INDEX_HINTS.get(pname, []))
    for u in urls_to_check:
        parsed = urllib.parse.urlparse(u)
        if not parsed.netloc:
            continue
        origin = f"{parsed.scheme}://{parsed.netloc}"
        parts = [seg for seg in parsed.path.split("/") if seg]
        if parts:
            index_candidates.append(f"{origin}/{parts[0]}/llms.txt")
        index_candidates.append(f"{origin}/docs/llms.txt")
        index_candidates.append(f"{origin}/llms.txt")
        index_candidates.append(f"{origin}/llms-full.txt")

    seen_idx = set()
    index_candidates = [u for u in index_candidates if not (u in seen_idx or seen_idx.add(u))]

    for idx_url in index_candidates:
        if idx_url in fetched_urls:
            continue
        ok, _, idx_txt = fetch_markdown_only(idx_url)
        if not ok or len(idx_txt) < 60:
            continue
        fetched_urls.append(idx_url)
        if idx_url.endswith("llms-full.txt"):
            chunks.append(f"[SOURCE: {idx_url}]\n{idx_txt[:55000]}")
            break

        idx_origin = f"{urllib.parse.urlparse(idx_url).scheme}://{urllib.parse.urlparse(idx_url).netloc}"
        chosen_links = _select_llms_links(pname, idx_txt, idx_origin, gemini_key=gemini_key)
        followed_any = False
        for link in chosen_links:
            if not link.endswith((".md", ".txt", ".json")):
                if _add_md(link.rstrip("/") + ".md", cap=35000):
                    followed_any = True
                    continue
            if _add_md(link, cap=35000):
                followed_any = True
        if not followed_any or not chunks:
            chunks.append(f"[SOURCE: {idx_url}]\n{idx_txt[:40000]}")
        break

    if not chunks:
        return make_observation(
            route="web",
            provider=pname,
            ok=False,
            error_code="NO_MACHINE_DOCS",
            agent_meta={"acquisition_mode": "none"},
            source_urls=[primary_url] if primary_url else [],
        )

    combined = "\n\n".join(chunks)[:MAX_DOCS_CHARS]
    return make_observation(
        route="web",
        provider=pname,
        ok=True,
        http_status=200,
        payload={"docs_kind": "machine_markdown", "urls_read": len(fetched_urls)},
        docs_text=combined,
        agent_meta={"acquisition_mode": "llms_md", "urls_read": len(fetched_urls)},
        source_urls=fetched_urls,
    )


def fetch_feed_route(provider: Dict[str, Any]) -> Dict[str, Any]:
    pname = provider.get("name", "Unknown")
    url = provider.get("feed_url") or FEED_ENDPOINTS.get(pname, "")
    if not url:
        return make_observation("feed", pname, False, error_code="MISSING_FEED_URL")
    try:
        status, _, raw = _http_get_text(url, headers=MD_HEADERS, timeout=20)
        if status >= 400:
            return make_observation("feed", pname, False, http_status=status, error_code=f"HTTP_{status}", source_urls=[url])
        data = json.loads(raw)
        return make_observation(
            route="feed",
            provider=pname,
            ok=True,
            http_status=status,
            payload={"raw": data} if isinstance(data, dict) else {"items": data[:50]},
            docs_text=raw[:40000],
            agent_meta={"acquisition_mode": "feed"},
            source_urls=[url],
        )
    except Exception as e:
        return make_observation("feed", pname, False, error_code="FEED_ERROR", docs_text=str(e), source_urls=[url])


def fetch_api_route(provider: Dict[str, Any], gemini_key: Optional[str] = None) -> Dict[str, Any]:
    return fetch_machine_docs(provider, gemini_key=gemini_key)


def fetch_web_route_antigravity(
    provider: Dict[str, Any],
    gemini_key: Optional[str],
    timeout: int = 360,
) -> Dict[str, Any]:
    """Route 3 (Website): Run Cloud Antigravity Client (real Chrome) with bounded concurrency.

    One retry is allowed after a timeout or a failed or incomplete run.
    """
    obs: Dict[str, Any] = {}
    for attempt in range(CHROME_ATTEMPTS):
        with _CHROME_SEMAPHORE:
            obs = _run_antigravity_chrome(provider, gemini_key=gemini_key, timeout=timeout)
        obs.setdefault("agent_meta", {})["attempts"] = attempt + 1
        if obs.get("ok") or obs.get("error_code") not in CHROME_RETRYABLE:
            break
    return obs


def _run_antigravity_chrome(
    provider: Dict[str, Any],
    gemini_key: Optional[str],
    timeout: int = 360,
) -> Dict[str, Any]:
    pname = provider.get("name", "Unknown")
    target_url = provider.get("docs_url") or provider.get("url", "")
    pricing_url = provider.get("url", "")
    if not gemini_key:
        return make_observation("web", pname, False, error_code="MISSING_API_KEY", docs_text="Missing GEMINI_API_KEY", agent_meta={"acquisition_mode": "antigravity_chrome"}, source_urls=[target_url])
    if not target_url:
        return make_observation("web", pname, False, error_code="MISSING_URL", docs_text="Provider has no url/docs_url", agent_meta={"acquisition_mode": "antigravity_chrome"})

    existing_sboxes = [s.get("name") for s in provider.get("sandboxes", []) if s.get("name")]
    urls_hint = pricing_url if (not target_url or target_url == pricing_url) else f"{pricing_url} and {target_url}"
    prompt = (
        f"Verify the free cloud sandbox tier for '{pname}' by opening {urls_hint} in Google Chrome.\n"
        f"Cataloged baseline ({len(existing_sboxes)} sandboxes): {', '.join(existing_sboxes[:12])}\n"
        f"Recorded Free Type: {provider.get('free_type', 'Unknown')}\n\n"
        "Inspect Pricing, Hobby/Free Tier, Sandboxes, Quotas/Limits, and Docs tabs if present (visit at most 2-3 key pages so you finish concisely). Be factual:\n"
        "1. Is a $0 hosted sandbox tier (recurring monthly free, one-time trial credits, time-limited trial, or promo) currently active WITHOUT requiring a paid monthly base subscription?\n"
        "2. Is a credit card or payment method / pre-auth hold required to use the free tier?\n"
        "3. Exact free allowance (e.g. $30/mo credit, 200 vCPU-hrs/mo, $200 one-time credit, 30-day trial, 5 active CPU-hrs/mo).\n"
        "4. Concurrency caps, vCPU/RAM/disk specs, GPU availability, max session timeout, and idle pause/destroy behavior.\n"
        "5. Capabilities supported (compute/code execution, hosted browser/computer-use, GPU, macOS, persistent filesystem/snapshots) and isolation runtime (Firecracker, KVM, gVisor, Container, Managed Browser).\n"
        "6. Any explicit paywalling (e.g. requires paid plan or bills from minute 1) or deprecation."
    )

    api_url = f"{INTERACTIONS_URL}?key={gemini_key}"
    body = {
        "agent": ANTIGRAVITY_AGENT,
        "input": prompt,
        "environment": "remote",
        "background": True,
        "store": True,
        "agent_config": {"type": "antigravity", "max_total_tokens": MAX_TOTAL_TOKENS},
    }
    encoded = json.dumps(body).encode("utf-8")
    agent_budget = get_budget("agent")
    try:
        agent_budget.acquire(AGENT_TOKENS_PER_MINUTE)
    except BudgetExhausted as e:
        return make_observation("web", pname, False, error_code="DAILY_BUDGET_USED", docs_text=str(e), agent_meta={"acquisition_mode": "antigravity_chrome"}, source_urls=[target_url])
    t0 = time.time()
    init_res = None
    last_http_err: Optional[urllib.error.HTTPError] = None
    for attempt in range(4):
        req = urllib.request.Request(api_url, data=encoded, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                init_res = json.load(r)
            break
        except urllib.error.HTTPError as e:
            last_http_err = e
            if e.code in (429, 500, 502, 503) and attempt < 3:
                delay = 15 * (2 ** attempt)
                try:
                    delay = max(delay, int(float(e.headers.get("Retry-After") or 0)))
                except (TypeError, ValueError):
                    pass
                agent_budget.cooldown(delay)
                agent_budget.acquire(0)
                continue
            return make_observation("web", pname, False, http_status=e.code, error_code=f"HTTP_{e.code}", docs_text=str(e), agent_meta={"acquisition_mode": "antigravity_chrome"}, source_urls=[target_url])
        except Exception as e:
            code = "TIMEOUT" if "timed out" in str(e).lower() else "AGENT_INIT_ERROR"
            return make_observation("web", pname, False, error_code=code, docs_text=str(e), agent_meta={"acquisition_mode": "antigravity_chrome"}, source_urls=[target_url])

    if init_res is None:
        code = f"HTTP_{last_http_err.code}" if last_http_err else "AGENT_INIT_ERROR"
        return make_observation("web", pname, False, http_status=getattr(last_http_err, "code", None), error_code=code, docs_text=str(last_http_err), agent_meta={"acquisition_mode": "antigravity_chrome"}, source_urls=[target_url])

    iid = init_res.get("id")
    if not iid:
        return make_observation("web", pname, False, error_code="MISSING_INTERACTION_ID", docs_text="No interaction id returned", agent_meta={"acquisition_mode": "antigravity_chrome"}, source_urls=[target_url])

    poll_req = urllib.request.Request(
        f"{INTERACTIONS_URL}/{iid}?key={gemini_key}",
        headers={"Content-Type": "application/json"},
    )
    while time.time() - t0 < timeout:
        time.sleep(5)
        try:
            with urllib.request.urlopen(poll_req, timeout=30) as r:
                poll_res = json.load(r)
        except Exception:
            continue

        status = poll_res.get("status")
        if status not in ("completed", "failed", "incomplete", "cancelled"):
            continue

        steps = poll_res.get("steps", [])
        total_tokens = (poll_res.get("usage") or {}).get("total_tokens", 0)
        elapsed = round(time.time() - t0, 2)
        # Charge what the run used in its last minute beyond the first estimate,
        # so the next run waits until the minute has room.
        last_minute = int(total_tokens * min(1.0, 60.0 / max(elapsed, 1.0)))
        agent_budget.add_tokens(last_minute - AGENT_TOKENS_PER_MINUTE if elapsed <= 60 else last_minute)
        agent_meta = {
            "acquisition_mode": "antigravity_chrome",
            "interaction_id": iid,
            "status": status,
            "steps": len(steps),
            "total_tokens": total_tokens,
            "duration_s": elapsed,
        }
        texts = [
            c["text"].strip()
            for s in reversed(steps)
            for c in s.get("content", [])
            if isinstance(c, dict) and c.get("text", "").strip()
        ]
        summary_text = texts[0] if texts else ""

        if status == "completed" and summary_text:
            return make_observation(
                route="web",
                provider=pname,
                ok=True,
                http_status=200,
                docs_text=summary_text[:MAX_DOCS_CHARS],
                agent_meta=agent_meta,
                source_urls=[u for u in (pricing_url, target_url) if u],
            )

        err_code = "AGENT_INCOMPLETE" if status == "incomplete" else "AGENT_FAILED"
        return make_observation(
            route="web",
            provider=pname,
            ok=False,
            http_status=200,
            error_code=err_code,
            docs_text=summary_text[:MAX_DOCS_CHARS],
            agent_meta=agent_meta,
            source_urls=[u for u in (pricing_url, target_url) if u],
        )

    return make_observation(
        route="web",
        provider=pname,
        ok=False,
        error_code="AGENT_TIMEOUT",
        agent_meta={"acquisition_mode": "antigravity_chrome", "interaction_id": iid, "status": "timeout", "duration_s": round(time.time() - t0, 2)},
        source_urls=[u for u in (pricing_url, target_url) if u],
    )


def acquire_observation(provider: Dict[str, Any], gemini_key: Optional[str] = None) -> Dict[str, Any]:
    """Dispatch provider cleanly: Feed -> API -> Machine Markdown (llms.txt/.md) -> Antigravity Cloud Chrome."""
    route = resolve_route(provider)
    if route == "feed":
        return fetch_feed_route(provider)
    if route == "api":
        return fetch_api_route(provider, gemini_key=gemini_key)
    md_obs = fetch_machine_docs(provider, gemini_key=gemini_key)
    if md_obs.get("ok"):
        return md_obs
    return fetch_web_route_antigravity(provider, gemini_key=gemini_key)
