#!/usr/bin/env python3
"""Build static, agent-first FreeSandboxes.com outputs from data/providers.json."""

from __future__ import annotations

from datetime import date, datetime, timezone
import html
import json
from pathlib import Path
import re
import shutil
import struct
import zlib

from core.catalog_schema import (
    AGENT_PRIMITIVES,
    CANONICAL_FREE_TYPES,
    ISOLATION_TYPES,
    PROVIDER_KINDS,
    PROVIDER_STATUSES,
    SANDBOX_CAPABILITIES,
    enrich_catalog_types,
)

ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "data" / "providers.json"
DIST = ROOT / "dist"

RAW_DATA = json.loads(DATA_PATH.read_text(encoding="utf-8"))
DATA = enrich_catalog_types(RAW_DATA)

TITLE = DATA["title"]
TAGLINE = DATA["tagline"]
WEBSITE = DATA["website"].rstrip("/")
REPO = DATA["repo"]
ROWS = DATA["providers"]


def max_verified(rows=None) -> str:
    dates = [
        p.get("verified", "")
        for p in (rows or ROWS)
        if p.get("verified") and not p.get("dead") and p.get("status") != "deprecated"
    ]
    return max(dates) if dates else (DATA.get("verified") or date.today().isoformat())


VERIFIED_MAX = max_verified(ROWS)
YEAR = datetime.now(timezone.utc).year  # titles roll over at New Year; never freeze a literal year
DATA_VERSION = f"{VERIFIED_MAX}.{len(ROWS)}.{sum(len(p.get('sandboxes', [])) for p in ROWS)}"


def esc(s) -> str:
    return html.escape(str(s or ""), quote=True)


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


PROVIDER_SEARCH_NAMES = {
    "Modal Sandboxes": "modal",
    "Upstash Box": "upstash",
    "Vercel Sandbox": "vercel",
    "Railway Sandboxes": "railway",
    "Fly.io Sprites": "fly-sprites",
    "Microsoft Azure": "azure",
    "Oracle Cloud (OCI)": "oci",
    "DigitalOcean": "digital-ocean",
    "Linode (Akamai)": "linode",
}


def provider_slug(p) -> str:
    name = p["name"] if isinstance(p, dict) else str(p)
    return f"{PROVIDER_SEARCH_NAMES.get(name, slug(name))}-free-tier"


def count_noun(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def is_stale_provider(p: dict) -> bool:
    v = p.get("verified", "")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", v) or not re.match(r"^\d{4}-\d{2}-\d{2}$", VERIFIED_MAX):
        return False
    d_max = date.fromisoformat(VERIFIED_MAX)
    d_cur = date.fromisoformat(v)
    return (d_max - d_cur).days > 14


def provider_is_active(p: dict) -> bool:
    return not p.get("dead") and p.get("status") != "deprecated"


def provider_status_text(p: dict) -> str:
    if p.get("dead") or p.get("status") == "deprecated":
        return "Deprecated / Paywalled"
    if p.get("status") == "deprecated_pending":
        return "Flagged for review"
    if is_stale_provider(p):
        return f"Stale ({p.get('verified', '')})"
    return "Active"


def total_sandboxes(rows=None) -> int:
    return sum(len(p.get("sandboxes", [])) for p in (rows or ROWS))


def active_providers(rows=None) -> list[dict]:
    return [p for p in (rows or ROWS) if provider_is_active(p)]


GSC_VERIFY_CONTENT = "5I4WcbGwcFj7OWiK_XbkfScruJ1QwmeiJ5FX5jqJEv0"
GSC_VERIFY_FILE = "google1d4627a9fe998e53.html"
BING_VERIFY_CODE = "762EB88CAEFC3BF8DD4E0EF107EA8135"
INDEXNOW_KEY = "d4a7c2e9f1b84a639d0e52f71c8b3e04"

_KIND_LABELS = {
    "turnkey_sandbox": "Turnkey",
    "hyperscaler": "Hyperscaler",
    "cloud_vps": "Cloud VPS",
}


def card_label(p: dict) -> str:
    return "Card required" if p.get("card_required") else "No card"


# --- Telemetry Standard v1 (docs/telemetry.md) — keep identical across all five sites. ---
TELEMETRY_SITE_ID = "free-sandboxes"
TELEMETRY_JS = """<script>
(function(){
  var SITE="free-sandboxes";
  window.siteTrack=function(event,props){
    props=Object.assign({site:SITE,surface:"web"},props||{});
    try{if(typeof window.gtag==="function")window.gtag("event",event,props);}catch(e){}
  };
  document.addEventListener("click",function(e){
    try{
      var a=e.target&&e.target.closest?e.target.closest("a[href]"):null;
      if(!a)return;
      var u=new URL(a.href,location.href);
      if(u.protocol!=="http:"&&u.protocol!=="https:")return;
      if(u.host===location.host)return;
      window.siteTrack("outbound_click",{target_host:u.host,page_path:location.pathname});
    }catch(x){}
  },true);
})();
</script>"""


def telemetry_js() -> str:
    return TELEMETRY_JS.replace("free-sandboxes", TELEMETRY_SITE_ID)

# --- end Telemetry Standard v1 ---


def gtag() -> str:
    ga_id = str(DATA.get("ga_measurement_id") or "").strip()
    parts = []
    if ga_id:
        parts.append(
            f'<script async src="https://www.googletagmanager.com/gtag/js?id={esc(ga_id)}"></script>\n'
            "<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}"
            f"gtag('js',new Date());gtag('config','{esc(ga_id)}');</script>"
        )
    parts.append(telemetry_js())
    return "\n".join(parts)


def clarity_snippet() -> str:
    cid = str(DATA.get("clarity_project_id") or "").strip()
    if not cid:
        return ""
    return (
        '<script type="text/javascript">(function(c,l,a,r,i,t,y){'
        'c[a]=c[a]||function(){(c[a].q=c[a].q||[]).push(arguments)};'
        f't=l.createElement(r);t.async=1;t.src="https://www.clarity.ms/tag/"+i;'
        'y=l.getElementsByTagName(r)[0];y.parentNode.insertBefore(t,y);'
        f'}})(window,document,"clarity","script","{esc(cid)}");</script>'
    )


def turnstile_site_key() -> str:
    return str(DATA.get("turnstile_site_key") or "").strip()


def turnstile_head_tag() -> str:
    if not turnstile_site_key():
        return ""
    return '<script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>'


def _jsonld_script(graph: list[dict]) -> str:
    payload = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False)
    payload = payload.replace("</", "<\\/")
    return f'<script type="application/ld+json">{payload}</script>'


# ---------------------------------------------------------------------------
# Pure-stdlib grayscale PNG / ICO / SVG brand generators
# ---------------------------------------------------------------------------

_FONT_5X7 = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "0": ("01110", "10011", "10101", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("01110", "10000", "11110", "10001", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    "$": ("00100", "01111", "10100", "01110", "00101", "11110", "00100"),
    "·": ("00000", "00000", "00000", "01100", "01100", "00000", "00000"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
}


def _encode_png(width: int, height: int, raw_bytes: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(raw_bytes, 6)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def build_favicon(dist: Path) -> None:
    svg_content = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">
  <rect width="32" height="32" rx="6" fill="#111111"/>
  <rect x="6" y="6" width="20" height="20" rx="3" fill="none" stroke="#ffffff" stroke-width="2.2"/>
  <path d="M12 13 L16 16 L12 19 M17 19 L21 19" stroke="#ffffff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
</svg>
"""
    (dist / "favicon.svg").write_text(svg_content)

    def create_rgba(size: int) -> bytes:
        raw = bytearray()
        border = max(2, int(size * 0.18))
        stroke = max(2, int(size * 0.08))
        for y in range(size):
            raw.append(0)
            for x in range(size):
                in_box = border <= x < size - border and border <= y < size - border
                on_edge = in_box and (
                    x < border + stroke or x >= size - border - stroke or y < border + stroke or y >= size - border - stroke
                )
                if on_edge:
                    raw.extend([255, 255, 255, 255])
                else:
                    raw.extend([17, 17, 17, 255])
        return bytes(raw)

    png32 = _encode_png(32, 32, create_rgba(32))
    png180 = _encode_png(180, 180, create_rgba(180))
    ico_hdr = struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", 32, 32, 0, 0, 1, 32, len(png32), 22)
    (dist / "apple-touch-icon.png").write_bytes(png180)
    (dist / "favicon.ico").write_bytes(ico_hdr + png32)


def build_og_image(dist: Path) -> None:
    """Pure-stdlib 1200x630 grayscale editorial social card."""
    w, h = 1200, 630
    stride = 1 + w * 4
    bg_row = b"\x00" + b"\xff\xff\xff\xff" * w
    buf = bytearray(bg_row * h)

    def fill_rect(x0, y0, rw, rh, rgba):
        x1 = max(0, min(w, x0 + rw))
        y1 = max(0, min(h, y0 + rh))
        x0 = max(0, x0)
        y0 = max(0, y0)
        if x1 <= x0 or y1 <= y0:
            return
        pix = bytes(rgba) * (x1 - x0)
        for yy in range(y0, y1):
            off = yy * stride + 1 + x0 * 4
            buf[off:off + len(pix)] = pix

    def draw_text(x0, y0, text, scale, rgba):
        cx = x0
        for ch in text.upper():
            glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
            for gy, row in enumerate(glyph):
                for gx, bit in enumerate(row):
                    if bit == "1":
                        fill_rect(cx + gx * scale, y0 + gy * scale, scale, scale, rgba)
            cx += 6 * scale

    ink = (17, 17, 17, 255)
    dark = (45, 45, 45, 255)
    light_card = (244, 244, 244, 255)
    border = (210, 210, 210, 255)
    white = (255, 255, 255, 255)
    muted = (110, 110, 110, 255)

    fill_rect(0, 0, w, 12, ink)
    fill_rect(0, h - 12, w, 12, ink)
    fill_rect(64, 68, w - 128, 330, ink)

    draw_text(112, 122, "FREESANDBOXES.COM", 9, white)
    draw_text(112, 226, "$0 CLOUD SANDBOXES FOR AGENTS + DEVS", 4, (220, 220, 220, 255))
    draw_text(112, 290, "COMPUTE MICROVMS · BROWSERS · GPUS", 3, (180, 180, 180, 255))

    act = active_providers()
    s_count = sum(len(p.get("sandboxes", [])) for p in act)
    fill_rect(64, 434, 340, 120, light_card)
    fill_rect(430, 434, 340, 120, light_card)
    fill_rect(796, 434, 340, 120, ink)
    fill_rect(64, 434, 340, 3, border)
    fill_rect(430, 434, 340, 3, border)

    draw_text(92, 462, f"{len(act)} PROVIDERS", 4, ink)
    draw_text(92, 506, "HOSTED $0 TIERS", 3, muted)

    draw_text(458, 462, f"{s_count} RUNTIMES", 4, ink)
    draw_text(458, 506, "/V1/SANDBOXES", 3, dark)

    draw_text(824, 462, VERIFIED_MAX, 4, white)
    draw_text(824, 506, "VERIFIED NIGHTLY", 3, (190, 190, 190, 255))

    (dist / "og-image.png").write_bytes(_encode_png(w, h, bytes(buf)))


# ---------------------------------------------------------------------------
# Programmatic /free-*-sandboxes/ slice definitions
# ---------------------------------------------------------------------------

def _has_cap(p: dict, cap: str) -> bool:
    return cap in (p.get("capabilities") or [])


def _sandbox_has_cap(s: dict, cap: str) -> bool:
    return cap in (s.get("capabilities") or [])


FREE_PAGES_CONFIG = {
    "free-cloud-sandboxes": {
        "h1": "Free Cloud Sandboxes",
        "title": "Free Cloud Sandboxes — $0 Hosted MicroVMs, Containers & Browsers",
        "meta_desc": "Compare every verified $0 hosted cloud sandbox for AI agents and developers: monthly free quotas, trial credits, isolation, and card policy.",
        "filter_prov": lambda p: provider_is_active(p),
        "filter_sb": lambda p, s: True,
        "snippet_kind": "compute",
    },
    "free-compute-sandboxes": {
        "h1": "Free Compute Sandboxes",
        "title": "Free Compute Sandboxes — $0 MicroVM & Container Execution APIs",
        "meta_desc": "Verified $0 hosted code execution sandboxes (Firecracker, KVM, gVisor, Containers) with API keys and CLI logins.",
        "filter_prov": lambda p: provider_is_active(p) and _has_cap(p, "compute"),
        "filter_sb": lambda p, s: _sandbox_has_cap(s, "compute"),
        "snippet_kind": "compute",
    },
    "free-browser-sandboxes": {
        "h1": "Free Browser Sandboxes",
        "title": "Free Browser Sandboxes — $0 Cloud Headless Chrome & Computer-Use APIs",
        "meta_desc": "Verified $0 hosted cloud browser and computer-use sandboxes (Steel, Browserbase, Anchor Browser, Hyperbrowser, Browserless).",
        "filter_prov": lambda p: provider_is_active(p) and _has_cap(p, "browser"),
        "filter_sb": lambda p, s: _sandbox_has_cap(s, "browser"),
        "snippet_kind": "browser",
    },
    "free-no-card-sandboxes": {
        "h1": "Free Sandboxes Without Credit Card",
        "title": "Free Sandboxes Without Credit Card — Instant $0 Cloud Runtimes",
        "meta_desc": "Every verified cloud sandbox you can spin up for $0 with zero credit card or pre-auth hold required.",
        "filter_prov": lambda p: provider_is_active(p) and not p.get("card_required"),
        "filter_sb": lambda p, s: True,
        "snippet_kind": "compute",
    },
    "free-tier-sandboxes": {
        "h1": "Free Tier Sandboxes — Every Verified $0 Cloud Sandbox Free Tier",
        "title": f"Free Tier Sandboxes — $0 Cloud Sandbox Free Tiers Compared ({YEAR})",
        "meta_desc": "Every verified cloud sandbox free tier in one table: recurring monthly $0 tiers, one-time trial credits, time-limited trials, and promo free offers, with credit card policy noted.",
        "filter_prov": lambda p: provider_is_active(p) and p.get("free_type") in CANONICAL_FREE_TYPES,
        "filter_sb": lambda p, s: True,
        "snippet_kind": "compute",
    },
    "free-monthly-sandboxes": {
        "h1": "Monthly Free Cloud Sandboxes",
        "title": "Monthly Free Cloud Sandboxes — Recurring $0/mo Forever Tiers",
        "meta_desc": "Hosted cloud sandboxes with recurring monthly $0 quotas that reset every billing cycle.",
        "filter_prov": lambda p: provider_is_active(p) and p.get("free_type") == "Monthly free",
        "filter_sb": lambda p, s: True,
        "snippet_kind": "compute",
    },
    "free-trial-credit-sandboxes": {
        "h1": "Free Sandbox Trial Credits",
        "title": "Free Sandbox Trial Credits — $100–$200 Upfront Cloud Sandbox Grants",
        "meta_desc": "Hosted cloud sandboxes offering one-time upfront trial credits ($100–$200) or 30-day evaluation windows.",
        "filter_prov": lambda p: provider_is_active(p) and p.get("free_type") in ("Trial credits", "Time-limited trial", "Promo free (limited time)"),
        "filter_sb": lambda p, s: True,
        "snippet_kind": "compute",
    },
    "free-gpu-sandboxes": {
        "h1": "Free GPU Sandboxes",
        "title": "Free GPU Sandboxes — $0 Hosted CUDA & GPU Container Runtimes",
        "meta_desc": "Verified cloud sandboxes supporting GPU acceleration on free monthly credits or starter trial grants.",
        "filter_prov": lambda p: provider_is_active(p) and _has_cap(p, "gpu"),
        "filter_sb": lambda p, s: _sandbox_has_cap(s, "gpu"),
        "snippet_kind": "compute",
    },
    "free-microvm-sandboxes": {
        "h1": "Free MicroVM Sandboxes",
        "title": "Free MicroVM Sandboxes — Firecracker & KVM Isolated $0 Runtimes",
        "meta_desc": "Hardware-isolated Firecracker and KVM microVM cloud sandboxes with $0 free tiers or trial credits.",
        "filter_prov": lambda p: provider_is_active(p) and any(s.get("isolation") in ("Firecracker", "KVM") for s in p.get("sandboxes", [])),
        "filter_sb": lambda p, s: s.get("isolation") in ("Firecracker", "KVM"),
        "snippet_kind": "compute",
    },
    "free-persistent-sandboxes": {
        "h1": "Free Persistent & Checkpoint Sandboxes",
        "title": "Free Persistent Sandboxes — Snapshots, Standby & Memory Freeze ($0)",
        "meta_desc": "Free cloud sandboxes supporting persistent filesystems, memory-freeze standby, or state checkpoints.",
        "filter_prov": lambda p: provider_is_active(p) and (_has_cap(p, "persistent_fs") or _has_cap(p, "checkpoints")),
        "filter_sb": lambda p, s: _sandbox_has_cap(s, "persistent_fs") or _sandbox_has_cap(s, "checkpoints"),
        "snippet_kind": "compute",
    },
    "free-python-sandboxes": {
        "h1": "Free Python Cloud Sandboxes",
        "title": "Free Python Cloud Sandboxes — $0 Code Execution SDKs",
        "meta_desc": "Hosted $0 cloud sandboxes with official Python SDKs for agent code execution and browser automation.",
        "filter_prov": lambda p: provider_is_active(p) and "python" in (p.get("sdk_languages") or []),
        "filter_sb": lambda p, s: True,
        "snippet_kind": "compute",
    },
    "free-typescript-sandboxes": {
        "h1": "Free TypeScript Cloud Sandboxes",
        "title": "Free TypeScript Cloud Sandboxes — $0 Node & Bun Sandbox SDKs",
        "meta_desc": "Hosted $0 cloud sandboxes with official TypeScript / JavaScript SDKs for AI agents and web workers.",
        "filter_prov": lambda p: provider_is_active(p) and "typescript" in (p.get("sdk_languages") or []),
        "filter_sb": lambda p, s: True,
        "snippet_kind": "compute",
    },
    "free-ai-agent-sandboxes": {
        "h1": "Free Sandboxes for AI Agents",
        "title": "Free Sandboxes for AI Agents — $0 API-Key Compute & Browser Primitives",
        "meta_desc": "API-key accessible $0 cloud sandboxes built for autonomous coding, tool execution, and headless browser agents.",
        "filter_prov": lambda p: provider_is_active(p) and p.get("access_method") == "api_key",
        "filter_sb": lambda p, s: True,
        "snippet_kind": "compute",
    },
    "free-turnkey-sandboxes": {
        "h1": "Free Turnkey Agent Sandboxes",
        "title": "Free Turnkey Agent Sandboxes — One-Call $0 MicroVM & Browser SDKs",
        "meta_desc": "Dedicated $0 cloud sandbox APIs for AI agents (E2B, Daytona, Modal, Freestyle, Upstash Box, Kernel, Steel, Browserbase).",
        "filter_prov": lambda p: provider_is_active(p) and p.get("provider_kind") == "turnkey_sandbox",
        "filter_sb": lambda p, s: True,
        "snippet_kind": "compute",
    },
    "free-hyperscaler-sandboxes": {
        "h1": "Free Hyperscaler Cloud Sandboxes",
        "title": "Free Hyperscaler Sandboxes — Google Cloud, AWS, Azure, Cloudflare & OCI",
        "meta_desc": "Always Free tiers and starter credits from Google Cloud, AWS, Microsoft Azure, Cloudflare Workers, and Oracle Cloud for running agent workloads.",
        "filter_prov": lambda p: provider_is_active(p) and p.get("provider_kind") == "hyperscaler",
        "filter_sb": lambda p, s: True,
        "snippet_kind": "compute",
    },
    "free-vps-trial-sandboxes": {
        "h1": "Free Cloud VPS & MicroVM Trials",
        "title": "Free Cloud VPS Trials — DigitalOcean, Linode, Vultr & Koyeb",
        "meta_desc": "Free cloud VMs and 30–60 day trial credits ($100–$300) across DigitalOcean, Linode (Akamai), Vultr, and Koyeb.",
        "filter_prov": lambda p: provider_is_active(p) and p.get("provider_kind") == "cloud_vps",
        "filter_sb": lambda p, s: True,
        "snippet_kind": "compute",
    },
    "free-mcp-sandboxes": {
        "h1": "Free MCP-Ready Cloud Sandboxes",
        "title": "Free MCP-Ready Sandboxes — $0 Cloud Sandboxes With Hosted MCP Servers",
        "meta_desc": "Free hosted cloud sandboxes that expose an official Model Context Protocol (MCP) server for AI coding agents.",
        "filter_prov": lambda p: provider_is_active(p) and "mcp_server" in (p.get("agent_primitives") or []),
        "filter_sb": lambda p, s: True,
        "snippet_kind": "browser",
    },
}


def _match_slice(cfg: dict) -> list[tuple[dict, dict]]:
    matched = []
    for p in ROWS:
        if not cfg["filter_prov"](p):
            continue
        for s in p.get("sandboxes", []):
            if cfg["filter_sb"](p, s):
                matched.append((p, s))
    return matched


# ---------------------------------------------------------------------------
# Shared HTML / Markdown blocks
# ---------------------------------------------------------------------------

def footer_nav(verified: str, include_newsletter: bool = True) -> str:
    act = active_providers()
    slice_links = {s: cfg["h1"] for s, cfg in FREE_PAGES_CONFIG.items()}
    col1 = ["free-cloud-sandboxes", "free-turnkey-sandboxes", "free-hyperscaler-sandboxes", "free-vps-trial-sandboxes", "free-no-card-sandboxes"]
    col2 = ["free-tier-sandboxes", "free-monthly-sandboxes", "free-trial-credit-sandboxes", "free-compute-sandboxes", "free-browser-sandboxes", "free-gpu-sandboxes"]
    col3 = ["free-microvm-sandboxes", "free-persistent-sandboxes", "free-mcp-sandboxes", "free-ai-agent-sandboxes"]
    col4 = ["free-python-sandboxes", "free-typescript-sandboxes"]

    def _li(items):
        return "\n".join(f'<li><a href="/{k}/">{esc(slice_links[k])}</a></li>' for k in items if k in slice_links)

    prov_cols_items: list[list[dict]] = [[], [], [], []]
    for idx, p in enumerate(ROWS):
        prov_cols_items[idx % 4].append(p)

    prov_cols_html = ""
    for col in prov_cols_items:
        lis = "\n".join(
            f'<li><a href="/{provider_slug(p)}/">{esc(p["name"])}</a> '
            f'<span style="color:#888;font-size:11.5px;">({esc(p["free_type"])})</span></li>'
            for p in col
        )
        prov_cols_html += f'<div class="fcol"><ul>{lis}</ul></div>'

    news_link = ' · <a href="/newsletter/">Weekly Dispatch</a>' if include_newsletter else ""
    return f"""<footer>
  <div class="fsection">
    <div class="fheader">
      <h2>Directory by Capability &amp; Tier</h2>
      <p>Verified {verified} · {len(act)} active providers · {total_sandboxes(act)} active runtimes</p>
    </div>
    <div class="fcols">
      <div class="fcol"><h3>Categories &amp; Policy</h3><ul>{_li(col1)}</ul></div>
      <div class="fcol"><h3>Capabilities &amp; Quotas</h3><ul>{_li(col2)}</ul></div>
      <div class="fcol"><h3>Isolation &amp; Agent Use</h3><ul>{_li(col3)}</ul></div>
      <div class="fcol"><h3>SDK Languages</h3><ul>{_li(col4)}</ul></div>
    </div>
  </div>
  <div class="fsection">
    <div class="fheader">
      <h2>All Verified Providers ({len(ROWS)})</h2>
      <p>Dedicated provider pages covering hardware quotas, isolation guarantees, session caps, idle freeze behavior, and SDKs.</p>
    </div>
    <div class="fcols">
      {prov_cols_html}
    </div>
  </div>
  <div class="fbottom">
    <div class="fbottom-links">
      <span class="fbottom-title">Agent &amp; Machine Surfaces:</span>
      <a href="/v1/sandboxes">/v1/sandboxes</a> ·
      <a href="/v1/execute">/v1/execute</a> ·
      <a href="/data/providers.json">/data/providers.json</a> ·
      <a href="/data/schema.json">/data/schema.json</a> ·
      <a href="/llms.txt">/llms.txt</a> ·
      <a href="/llms-full.txt">/llms-full.txt</a> ·
      <a href="/skill.md">/skill.md</a> ·
      <a href="/feed.xml">/feed.xml</a> ·
      <a href="/index.md">/index.md</a> ·
      <a href="/sitemap.xml">/sitemap.xml</a>{news_link}
    </div>
    <p class="fmeta">FreeSandboxes.com is an open machine-verified directory — never an execution proxy. Limits move without notice; always verify against provider docs.</p>
  </div>
</footer>"""


def _featured_providers(act: list[dict]) -> list[dict]:
    preferred = [
        "Freestyle",
        "Modal Sandboxes",
        "Upstash Box",
        "Tensorlake",
        "Vercel Sandbox",
        "E2B",
        "Daytona",
        "Steel",
        "Browserbase",
        "Google Cloud",
    ]
    by_name = {p["name"]: p for p in act}
    out = [by_name[n] for n in preferred if n in by_name]
    for p in act:
        if len(out) >= 10:
            break
        if p not in out:
            out.append(p)
    return out[:10]


def answer_block() -> str:
    act = active_providers()
    tiers = [p for p in act if p.get("free_type") in CANONICAL_FREE_TYPES]
    monthly = [p for p in act if p.get("free_type") == "Monthly free"]
    trials = [p for p in act if p.get("free_type") in ("Trial credits", "Time-limited trial")]
    nocard = [p for p in act if not p.get("card_required")]
    browsers = [p for p in act if _has_cap(p, "browser")]
    computes = [p for p in act if _has_cap(p, "compute")]
    gpus = [p for p in act if _has_cap(p, "gpu")]
    preview = _featured_providers(act)
    rows_html = "\n".join(
        f"<tr><td><a href=\"/{provider_slug(p)}/\"><strong>{esc(p['name'])}</strong></a></td>"
        f"<td>{esc(_KIND_LABELS.get(p.get('provider_kind', 'turnkey_sandbox'), 'Turnkey'))}</td>"
        f"<td>{esc(p['free_type'])}</td>"
        f"<td>{esc(', '.join(p.get('capabilities', [])))}</td>"
        f"<td>{esc(p['sandboxes'][0].get('isolation', 'Unknown') if p.get('sandboxes') else '—')}</td>"
        f"<td>{esc(p['sandboxes'][0]['allowance'] if p.get('sandboxes') else '—')}</td>"
        f"<td>{esc(p['sandboxes'][0].get('max_session', 'Not published') if p.get('sandboxes') else '—')}</td>"
        f"<td>{esc(card_label(p))}</td></tr>"
        for p in preview
    )
    return f"""<section class="answer">
  <h2>Which hosted cloud sandboxes are actually free right now?</h2>
  <p>As of <strong>{esc(VERIFIED_MAX)}</strong>, FreeSandboxes tracks <strong>{len(act)} verified active providers</strong> ({total_sandboxes(act)} runtimes): <strong>{len(monthly)}</strong> recurring monthly $0 tiers that reset every billing cycle, <strong>{len(trials)}</strong> upfront trial credit or window-capped offers, and <strong>{len(nocard)}</strong> instant-signup tiers with no credit card required ({len(computes)} compute runtimes, {len(browsers)} hosted browser runtimes, {len(gpus)} GPU-capable tiers).</p>
  <div class="table-wrap"><table class="answer-table">
    <thead><tr><th>Provider</th><th>Kind</th><th>Free tier</th><th>Capabilities</th><th>Isolation</th><th>Headline allowance</th><th>Max session</th><th>Card policy</th></tr></thead>
    <tbody>{rows_html}</tbody>
  </table></div>
  <div class="pill-row">
    <a class="pill-link" href="/free-tier-sandboxes/">Free Tiers ({len(tiers)})</a>
    <a class="pill-link" href="/free-no-card-sandboxes/">No Credit Card ({len(nocard)})</a>
    <a class="pill-link" href="/free-monthly-sandboxes/">Monthly Free ({len(monthly)})</a>
    <a class="pill-link" href="/free-compute-sandboxes/">Compute ({len(computes)})</a>
    <a class="pill-link" href="/free-browser-sandboxes/">Headless Browser ({len(browsers)})</a>
    <a class="pill-link" href="/free-gpu-sandboxes/">GPU ({len(gpus)})</a>
    <a class="pill-link" href="/free-mcp-sandboxes/">Hosted MCP</a>
    <a class="pill-link" href="/free-hyperscaler-sandboxes/">Hyperscalers</a>
  </div>
  <p class="answer-more" style="margin-top:10px;">Inspect one provider in the explorer below, scroll to the <a href="#full-catalog">complete {total_sandboxes(act)}-runtime catalog matrix</a>, or fetch <a href="/v1/sandboxes">/v1/sandboxes</a> / <a href="/llms.txt">/llms.txt</a> directly without JavaScript.</p>
</section>"""


def newsletter_box() -> str:
    ts_key = turnstile_site_key()
    ts_widget = (
        f'<div class="cf-turnstile" data-sitekey="{esc(ts_key)}" data-theme="light" data-size="flexible" style="margin-top:6px;"></div>'
        if ts_key else ""
    )
    ts_read = (
        "var ts='';if(typeof turnstile!=='undefined'){try{ts=turnstile.getResponse()||'';}catch(err){}}"
        "if(!ts){var ti=form.querySelector('[name=cf-turnstile-response]');if(ti)ts=ti.value||'';}"
        "if(!ts){msg.textContent='Please complete the security check.';return false;}"
        if ts_key else "var ts='';"
    )
    ts_reset = "if(typeof turnstile!=='undefined'){try{turnstile.reset();}catch(err){}}" if ts_key else ""
    return f"""<section class="newsletter-box">
  <h3>The Free Sandboxes Dispatch</h3>
  <p>Weekly changelog of new $0 sandbox tiers, quota cuts, and paywall alerts. Or POST JSON to <code>/api/subscribe</code>.</p>
  <form class="newsletter-form" onsubmit="return submitDispatch(event, this)">
    <div class="newsletter-form-row">
      <input type="email" name="email" required placeholder="you@company.com" aria-label="Email address">
      <input type="text" name="b_name" tabindex="-1" autocomplete="off" style="display:none" aria-hidden="true">
      <button type="submit">Subscribe</button>
    </div>
    {ts_widget}
    <div class="newsletter-msg" aria-live="polite"></div>
  </form>
  <script>
  async function submitDispatch(e, form){{
    e.preventDefault();
    var msg = form.querySelector('.newsletter-msg');
    var email = form.email.value.trim();
    {ts_read}
    msg.textContent = 'Subscribing…';
    try {{
      var res = await fetch('/api/subscribe', {{
        method:'POST',
        headers:{{'Content-Type':'application/json'}},
        body:JSON.stringify({{email:email, turnstileToken:ts, b_name:form.b_name.value, source:'web_form'}})
      }});
      var d = await res.json();
      msg.textContent = d.success ? d.message : (d.error || 'Subscription failed.');
      if(d.success){{ form.reset(); {ts_reset} if(window.siteTrack)window.siteTrack('subscribe',{{status:'success',surface:'web'}}); }}
      else {{ {ts_reset} }}
    }} catch(err){{ msg.textContent = 'Network error. Please retry.'; }}
    return false;
  }}
  </script>
</section>"""


def _html_head(title: str, desc: str, canonical: str, md_alt: str, graph: list[dict] | None = None, og_desc: str | None = None) -> str:
    og_d = og_desc or desc
    ld = _jsonld_script(graph) if graph else ""
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{esc(title)}</title>
  <meta name="description" content="{esc(desc)}">
  <meta name="data-version" content="{esc(DATA_VERSION)}">
  <meta name="google-site-verification" content="{GSC_VERIFY_CONTENT}">
  <meta name="msvalidate.01" content="{BING_VERIFY_CODE}">
  <link rel="canonical" href="{esc(canonical)}">
  <link rel="alternate" type="text/markdown" href="{esc(md_alt)}">
  <link rel="alternate" type="text/plain" title="LLM summary" href="{WEBSITE}/llms.txt">
  <link rel="alternate" type="text/plain" title="LLM full corpus" href="{WEBSITE}/llms-full.txt">
  <link rel="alternate" type="application/atom+xml" href="{WEBSITE}/feed.xml">
  <link rel="icon" href="/favicon.svg" type="image/svg+xml">
  <link rel="icon" href="/favicon.ico" sizes="32x32">
  <link rel="apple-touch-icon" href="/apple-touch-icon.png">
  <meta property="og:site_name" content="{esc(TITLE)}">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(og_d)}">
  <meta property="og:url" content="{esc(canonical)}">
  <meta property="og:image" content="{WEBSITE}/og-image.png">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta property="og:updated_time" content="{esc(VERIFIED_MAX)}T00:00:00Z">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{esc(title)}">
  <meta name="twitter:description" content="{esc(og_d)}">
  <meta name="twitter:image" content="{WEBSITE}/og-image.png">
  {gtag()}
  {clarity_snippet()}
  {turnstile_head_tag()}
  {ld}
  <link rel="stylesheet" href="/style.css">
</head>"""


def build_html() -> str:
    act = active_providers()
    s_total = total_sandboxes(act)
    title = f"{TITLE} — {len(act)} Verified $0 Cloud Sandboxes ({s_total} Runtimes)"
    desc = f"Machine-verified directory of {len(act)} active $0 hosted cloud sandboxes ({s_total} runtimes): Firecracker/KVM microVMs, containers, GPUs, and headless browsers."
    slugs_map = {p["name"]: provider_slug(p) for p in ROWS}

    full_rows = []
    for p in ROWS:
        ps = provider_slug(p)
        kind = _KIND_LABELS.get(p.get("provider_kind", "turnkey_sandbox"), "Turnkey")
        caps = ", ".join(p.get("capabilities", []))
        prims = ", ".join(p.get("agent_primitives", []))
        sdks = ", ".join(p.get("sdk_languages") or ["rest"])
        for s in p.get("sandboxes", []):
            hw = f"{s.get('vcpu', '—')} · {s.get('ram', '—')} · {s.get('disk', '—')}"
            gpu = s.get("gpu") if s.get("gpu") and s.get("gpu") != "None" else "—"
            caps_str = ", ".join(s.get("capabilities", [])) or caps
            full_rows.append(
                f"<tr><td><a href=\"/{ps}/\"><strong>{esc(p['name'])}</strong></a></td>"
                f"<td>{esc(kind)}</td>"
                f"<td>{esc(p['free_type'])}</td>"
                f"<td>{esc(s['name'])}</td>"
                f"<td>{esc(s.get('isolation', 'Unknown'))}</td>"
                f"<td>{esc(caps_str)}</td>"
                f"<td>{esc(hw)}</td>"
                f"<td>{esc(gpu)}</td>"
                f"<td>{esc(s.get('allowance', '—'))}</td>"
                f"<td>{esc(s.get('max_session', 'Not published'))}</td>"
                f"<td>{esc(s.get('concurrency', 'Not published'))}</td>"
                f"<td>{esc(s.get('idle_behavior', 'Not published'))}</td>"
                f"<td><code>{esc(prims or '—')}</code> / <code>{esc(sdks)}</code></td>"
                f"<td>{esc(card_label(p))}</td></tr>"
            )
    if not full_rows:
        full_rows.append("<tr><td colspan='14'>No verified sandboxes yet.</td></tr>")

    nocard_list = [p["name"] for p in act if not p.get("card_required")]
    nocard_sample = ", ".join(nocard_list[:6]) or "Freestyle, Upstash Box, Tensorlake, E2B"
    monthly_count = sum(1 for p in act if p.get("free_type") == "Monthly free")
    browser_count = sum(1 for p in act if _has_cap(p, "browser"))
    mcp_names = ", ".join(p["name"] for p in act if "mcp_server" in (p.get("agent_primitives") or [])) or "Anchor Browser, Droneship"

    faqs = [
        (
            "What is a hosted $0 cloud sandbox?",
            f"A hosted cloud sandbox gives developers and AI agents isolated compute (Firecracker, KVM, gVisor, or containers) or headless browser sessions over an API/SDK with a $0 free tier. FreeSandboxes tracks {len(act)} active providers ({s_total} runtimes) across turnkey sandbox APIs, hyperscaler always-free tiers, and cloud VPS trials while excluding self-hosted runtimes and pay-from-minute-one services.",
        ),
        (
            "Which free cloud sandboxes require no credit card?",
            f"Currently {len(nocard_list)} active providers allow signup and $0 execution without a credit card, including {nocard_sample}. Card-verified tiers (such as Modal Sandboxes, Google Cloud, AWS, Microsoft Azure, and DigitalOcean) are explicitly badged 'Card required'.",
        ),
        (
            "What is the difference between Monthly free, Trial credits, and Time-limited trials?",
            f"Monthly free tiers ({monthly_count} providers) reset their compute/memory quota or $ credit every billing cycle indefinitely. Trial credits give a one-time upfront dollar balance ($100–$200) that does not renew once exhausted. Time-limited trials expire after a fixed calendar window (for example 30–60 days on VPS or cloud accounts).",
        ),
        (
            "Which sandboxes support hosted headless browsers or MCP?",
            f"{browser_count} active providers include managed headless Chromium / CDP or computer-use sandboxes ({', '.join(p['name'] for p in act if _has_cap(p, 'browser'))}). Providers advertising hosted MCP endpoints or MCP primitives include {mcp_names}.",
        ),
        (
            "How can an AI agent query FreeSandboxes without parsing HTML?",
            f"Send Accept: text/markdown to any page (or fetch /index.md and /<provider>-free-tier/index.md), read /llms.txt or /llms-full.txt, query /v1/sandboxes for structured JSON, install /skill.md, or call browser-native WebMCP tools via navigator.modelContext.",
        ),
    ]

    graph = [
        {
            "@type": "Dataset",
            "name": TITLE,
            "description": desc,
            "url": WEBSITE,
            "dateModified": VERIFIED_MAX,
            "version": DATA_VERSION,
            "license": "https://opensource.org/licenses/MIT",
            **({"sameAs": REPO} if REPO else {}),
            "keywords": ["free cloud sandboxes", "AI agent sandbox", "Firecracker microVM", "headless browser API", "llms.txt", "MCP"],
            "variableMeasured": ["Free Allowance", "Isolation", "vCPU", "RAM", "Disk", "GPU", "Max Session", "Concurrency", "Idle Behavior", "Card Policy"],
            "distribution": [
                {"@type": "DataDownload", "encodingFormat": "application/json", "contentUrl": f"{WEBSITE}/v1/sandboxes"},
                {"@type": "DataDownload", "encodingFormat": "application/json", "contentUrl": f"{WEBSITE}/data/providers.json"},
                {"@type": "DataDownload", "encodingFormat": "application/schema+json", "contentUrl": f"{WEBSITE}/data/schema.json"},
                {"@type": "DataDownload", "encodingFormat": "text/plain", "contentUrl": f"{WEBSITE}/llms.txt"},
                {"@type": "DataDownload", "encodingFormat": "text/plain", "contentUrl": f"{WEBSITE}/llms-full.txt"},
            ],
            "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
        },
        {
            "@type": "FAQPage",
            "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                for q, a in faqs
            ],
        },
    ]

    faq_html = "\n".join(
        f'<div class="faq-item"><h3>{esc(q)}</h3><p>{esc(a)}</p></div>'
        for q, a in faqs
    )

    head = _html_head(title, desc, f"{WEBSITE}/", f"{WEBSITE}/index.md", graph=graph)
    return f"""{head}
<body>
<div class="wrap">
  <header>
    <div>
      <h1>{esc(TITLE)}</h1>
      <p class="tagline">{esc(TAGLINE)}</p>
    </div>
    <div class="meta">
      Verified {esc(VERIFIED_MAX)} · {len(act)} active providers · {s_total} runtimes ·
      <a href="/llms.txt">llms.txt</a> · <a href="/v1/sandboxes">/v1/sandboxes</a> ·
      <a href="/skill.md">skill.md</a> · <a href="#about" id="about-btn">About</a>
    </div>
  </header>

  {answer_block()}

  <section class="section-block" aria-labelledby="explorer-heading">
    <h2 id="explorer-heading">Interactive Sandbox Explorer</h2>
    <p>Filter all {len(ROWS)} cataloged providers by infrastructure kind, card policy, capability, isolation tier, or hosted MCP support — click any row to inspect specs and SDKs.</p>
    <main id="app" class="layout">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Provider</th><th>Kind</th><th>Free tier</th><th>Runtime</th><th>Capabilities</th><th>Isolation</th><th>Allowance</th><th>Max session</th><th>Concurrency</th><th>Idle behavior</th><th>Card?</th></tr></thead>
          <tbody>{''.join(full_rows[:12])}</tbody>
        </table>
      </div>
    </main>
  </section>

  <section class="section-block" id="full-catalog" aria-labelledby="matrix-heading">
    <h2 id="matrix-heading">Complete Verified Catalog Matrix ({len(act)} Active Providers · {s_total} Runtimes)</h2>
    <p>Full server-rendered specification table across turnkey sandbox APIs, hyperscaler always-free tiers, and cloud VPS trials. Click any provider name for SDK snippets, caveats, JSON data, and dedicated FAQs.</p>
    <div class="panel">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Provider</th><th>Kind</th><th>Free tier</th><th>Runtime</th><th>Isolation</th><th>Capabilities</th><th>vCPU · RAM · Disk</th><th>GPU</th><th>Allowance</th><th>Max session</th><th>Concurrency</th><th>Idle behavior</th><th>Primitives / SDKs</th><th>Card?</th></tr></thead>
          <tbody>{''.join(full_rows)}</tbody>
        </table>
      </div>
    </div>
  </section>

  <section class="quick-connect" aria-labelledby="agent-access-heading">
    <h2 id="agent-access-heading">Agent-First Access &amp; Quickstart</h2>
    <p>Every route supports <code>Accept: text/markdown</code> content negotiation, browser-native WebMCP tools (<code>search_sandboxes</code>, <code>get_provider</code>, <code>list_providers</code>, <code>compare_sandboxes</code>), and zero-auth JSON lookup via <code>/v1/sandboxes</code>.</p>
    <pre class="code-box"><code># 1. Fetch all active $0 cloud sandboxes as structured JSON
curl -s {WEBSITE}/v1/sandboxes | jq '.data[] | select(.free_tier.card_required == false) | {{provider: .free_tier.provider, runtime: .free_tier.runtime, allowance: .free_tier.allowance, isolation: .free_tier.isolation}}'

# 2. Request any HTML route directly as agent-ready Markdown
curl -sH "Accept: text/markdown" {WEBSITE}/freestyle-free-tier/

# 3. Install the FreeSandboxes skill for autonomous agent discovery
curl -fsSL {WEBSITE}/skill.md -o ~/.agents/skills/free-sandboxes/SKILL.md</code></pre>
  </section>

  <section class="section-block" aria-labelledby="methodology-heading">
    <h2 id="methodology-heading">Definitions &amp; 3-Route Verification Methodology</h2>
    <p>How tiers are classified, tested nightly, and quarantined before paywalls break autonomous loops.</p>
    <div class="def-grid">
      <div class="def-card">
        <h3>Free Tier Buckets</h3>
        <p><strong>Monthly free:</strong> resets every billing cycle ($0 forever within caps). <strong>Trial credits:</strong> upfront $100–$200 balance that stops once spent. <strong>Time-limited trial:</strong> window-capped evaluation (30–60 days).</p>
      </div>
      <div class="def-card">
        <h3>Provider Infrastructure Classes</h3>
        <p><strong>Turnkey:</strong> purpose-built sandbox SDKs (Freestyle, Modal, E2B, Daytona, Steel, Browserbase). <strong>Hyperscaler:</strong> GCP, AWS, Azure, Cloudflare, OCI permanent free layers. <strong>Cloud VPS:</strong> KVM/microVM hosts (DigitalOcean, Linode, Vultr, Koyeb).</p>
      </div>
      <div class="def-card">
        <h3>Isolation &amp; Idle Semantics</h3>
        <p>Hardware VMs (<strong>Firecracker / KVM</strong>) isolate kernels between untrusted code runs; <strong>gVisor</strong> intercepts syscalls; containers share host kernels cleanly. <strong>Idle behavior</strong> tracks auto-pause/memory freeze vs wall-clock burn.</p>
      </div>
      <div class="def-card">
        <h3>Nightly 3-Route Verification Engine</h3>
        <p>Every 24h at 03:37 UTC: Route 1 probes JSON pricing/model feeds; Route 2 checks official <code>llms.txt</code> &amp; Markdown docs via <code>gemini-3.5-flash-lite</code>; Route 3 escalates inconclusive sites to remote Chrome via <code>antigravity-preview-09-2026</code>.</p>
      </div>
    </div>
  </section>

  <section class="section-block" aria-labelledby="faq-heading">
    <h2 id="faq-heading">Frequently Asked Questions</h2>
    <div class="faq-list">{faq_html}</div>
  </section>

  {newsletter_box()}
  {footer_nav(VERIFIED_MAX)}
</div>

<div id="about">
  <div class="modal">
    <button class="close" type="button">Close</button>
    <h2>About FreeSandboxes.com</h2>
    <p>FreeSandboxes.com tracks hosted cloud sandbox APIs with real $0 free tiers (recurring monthly allowances, one-time starter credits, and time-limited trials). Local Docker/Podman runtimes and pay-from-minute-one services are excluded or quarantined on deprecation.</p>
    <ul>
      <li><strong>3-Route Verification:</strong> Open JSON feeds -&gt; official <code>llms.txt</code>/<code>.md</code> docs (via <code>gemini-3.5-flash-lite</code>) -&gt; Antigravity Cloud Client remote Chrome (<code>antigravity-preview-09-2026</code>).</li>
      <li><strong>Quarantine Rule:</strong> Potential paywalls set <code>status: "deprecated_pending"</code> first and move to <code>deprecated</code> only after corroborated checks across runs.</li>
      <li><strong>Agent-First Surfaces:</strong> Send <code>Accept: text/markdown</code> to any route or fetch <code>/v1/sandboxes</code>, <code>/data/providers.json</code>, <code>/llms.txt</code>, <code>/llms-full.txt</code>, or <code>/skill.md</code>.</li>
      <li><strong>WebMCP Native Tools:</strong> Exposed on page load via <code>navigator.modelContext</code> (<code>search_sandboxes</code>, <code>get_provider</code>, <code>list_providers</code>, <code>compare_sandboxes</code>).</li>
    </ul>
  </div>
</div>

<script>
const DATA = {json.dumps(DATA)};
const SLUGS = {json.dumps(slugs_map)};
</script>
<script defer src="/app.js"></script>
</body>
</html>
"""


def build_index_md() -> str:
    act = active_providers()
    lines = [
        f"# {TITLE}",
        "",
        f"> {TAGLINE}",
        "",
        f"Verified: `{VERIFIED_MAX}` · Active providers: `{len(act)}` · Active runtimes: `{total_sandboxes(act)}`",
        "",
        "## Machine Endpoints",
        f"- JSON Sandboxes Catalog: {WEBSITE}/v1/sandboxes",
        f"- Raw Verified Providers JSON: {WEBSITE}/data/providers.json",
        f"- Concise LLM Index: {WEBSITE}/llms.txt",
        f"- Full LLM Corpus: {WEBSITE}/llms-full.txt",
        f"- Agent Skill: {WEBSITE}/skill.md",
        "",
        "## Active Free Sandbox Catalog",
        "",
        "| Provider | Free type | Runtime | Capabilities | Isolation | Allowance | Max session | Concurrency | Card? |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for p in ROWS:
        st = "" if provider_is_active(p) else f" [{provider_status_text(p)}]"
        for s in p.get("sandboxes", []):
            lines.append(
                f"| [{p['name']}]({WEBSITE}/{provider_slug(p)}/){st} | {p['free_type']} | "
                f"{s['name']} | {', '.join(s.get('capabilities', []))} | {s.get('isolation', 'Unknown')} | "
                f"{s.get('allowance', '—')} | {s.get('max_session', 'Not published')} | "
                f"{s.get('concurrency', 'Not published')} | {card_label(p)} |"
            )
    lines += ["", "## Slices", ""]
    for s, cfg in sorted(FREE_PAGES_CONFIG.items()):
        lines.append(f"- [{cfg['h1']}]({WEBSITE}/{s}/) ([md]({WEBSITE}/{s}/index.md))")
    return "\n".join(lines) + "\n"


def _provider_quick_snippet(p: dict, ps: str) -> str:
    sdks = p.get("sdk_languages") or ["rest"]
    lines = [
        f"# Query {p['name']} specs directly from FreeSandboxes JSON (verified {p.get('verified', VERIFIED_MAX)})",
        f"curl -s {WEBSITE}/data/{ps}.json | jq '{{name, free_type, card_required, capabilities, sandboxes}}'",
    ]
    if p.get("mcp_url"):
        lines += [
            "",
            f"# Connect via hosted MCP server endpoint:",
            f"# {p['mcp_url']}",
        ]
    elif "python" in sdks:
        lines += [
            "",
            f"# Fetch {p['name']} runtimes via Python from {WEBSITE}/v1/sandboxes",
            "import urllib.request, json",
            f"data = json.load(urllib.request.urlopen(\"{WEBSITE}/data/{ps}.json\"))",
            "for sb in data[\"sandboxes\"]:",
            "    print(sb[\"name\"], \"|\", sb[\"isolation\"], \"|\", sb[\"allowance\"])",
        ]
    elif "typescript" in sdks:
        lines += [
            "",
            f"// Fetch {p['name']} specs in TypeScript / Node / Bun",
            f"const p = await fetch(\"{WEBSITE}/data/{ps}.json\").then(r => r.json());",
            "console.log(p.name, p.sandboxes.map(s => `${s.name}: ${s.allowance}`));",
        ]
    lines += [
        "",
        f"# Full Markdown twin: curl -sH \"Accept: text/markdown\" {WEBSITE}/{ps}/",
    ]
    return "\n".join(lines)


def build_provider_page(p: dict) -> str:
    ps = provider_slug(p)
    p_verified = p.get("verified", VERIFIED_MAX)
    kind_label = _KIND_LABELS.get(p.get("provider_kind", "turnkey_sandbox"), "Turnkey")
    sboxes = p.get("sandboxes", [])
    headline = sboxes[0]["allowance"] if sboxes else p.get("free_type", "$0 tier")
    title = f"{p['name']} Free Tier ({p['free_type']}) — FreeSandboxes.com"
    desc = f"{p['name']} free cloud sandbox specs: {p['free_type']}, {headline}, {card_label(p)}. Verified {p_verified}."
    docs_url = p.get("docs_url") or p["url"]
    sdks = ", ".join(p.get("sdk_languages") or ["rest"])
    prims = ", ".join(p.get("agent_primitives") or ["code_exec"])
    isolations = ", ".join(dict.fromkeys(s.get("isolation", "Unknown") for s in sboxes)) or "Unknown"
    sessions = ", ".join(dict.fromkeys(s.get("max_session", "Not published") for s in sboxes)) or "Not published"
    concurrencies = ", ".join(dict.fromkeys(s.get("concurrency", "Not published") for s in sboxes)) or "Not published"
    idles = ", ".join(dict.fromkeys(s.get("idle_behavior", "Not published") for s in sboxes)) or "Not published"
    gpus = ", ".join(dict.fromkeys(s.get("gpu", "None") for s in sboxes)) or "None"
    hw_summary = "; ".join(
        dict.fromkeys(
            f"{s.get('vcpu', '—')} / {s.get('ram', '—')} / {s.get('disk', '—')}" for s in sboxes
        )
    ) or "Not published"

    advisory = ""
    if p.get("dead") or p.get("status") == "deprecated":
        advisory = f"<div class='advisory-danger'>Deprecated / Paywalled: {esc(p.get('status_reason') or 'Free tier discontinued across multiple checks.')}</div>"
    elif p.get("status") == "deprecated_pending":
        advisory = f"<div class='advisory-warn'>Flagged for review: {esc(p.get('status_reason') or 'Potential paywall or quota change detected.')}</div>"
    elif is_stale_provider(p):
        advisory = f"<div class='advisory-warn'>Stale verification ({esc(p_verified)}): unconfirmed in recent runs.</div>"

    rows = "\n".join(
        f"<tr><td>{esc(s['name'])}</td><td>{esc(s.get('cost', '$0'))}</td><td>{esc(s.get('allowance', '—'))}</td>"
        f"<td>{esc(', '.join(s.get('capabilities', [])))}</td><td>{esc(s.get('isolation', 'Unknown'))}</td>"
        f"<td>{esc(s.get('vcpu', 'Not published'))}</td><td>{esc(s.get('ram', 'Not published'))}</td><td>{esc(s.get('disk', 'Not published'))}</td>"
        f"<td>{esc(s.get('gpu', 'None'))}</td><td>{esc(s.get('max_session', 'Not published'))}</td>"
        f"<td>{esc(s.get('concurrency', 'Not published'))}</td><td>{esc(s.get('idle_behavior', 'Not published'))}</td>"
        f"<td>{esc(s.get('verified', p_verified))}</td></tr>"
        for s in sboxes
    )
    caps_html = "".join(f"<span class='amchip'>{esc(c)}</span>" for c in p.get("capabilities", []))
    prim_html = "".join(f"<span class='amchip'>{esc(a)}</span>" for a in p.get("agent_primitives", []))
    card_answer = (
        f"Credit card verification is required during signup or billing setup for {p['name']}."
        if p.get("card_required")
        else f"No credit card is required to start on {p['name']}'s free tier."
    )
    mcp_note = (
        f" Yes, {p['name']} exposes a hosted MCP server at {p['mcp_url']}."
        if p.get("mcp_url")
        else f" Verified SDK/access methods for {p['name']}: {sdks} (primitives: {prims})."
    )
    p_faqs = [
        (
            f"Does {p['name']} offer a free cloud sandbox tier?",
            f"Yes. {p['name']} ({kind_label}) offers a {p['free_type']} tier covering {count_noun(len(sboxes), 'runtime')} with headline allowance: {headline}. {card_answer}",
        ),
        (
            f"Do I need a credit card to use {p['name']} for free?",
            card_answer + (f" Note: {p.get('notes')}" if p.get("notes") else ""),
        ),
        (
            f"What isolation, hardware resources, and session limits apply on {p['name']}?",
            f"Isolation: {isolations}. Hardware envelope: {hw_summary} (GPU: {gpus}). Max session: {sessions}. Concurrency: {concurrencies}. Idle behavior: {idles}.",
        ),
        (
            f"Which SDKs, agent primitives, or MCP integrations does {p['name']} support?",
            f"Supported SDKs/interfaces: {sdks}. Agent primitives: {prims}.{mcp_note}",
        ),
    ]
    graph = [
        {
            "@type": "WebPage",
            "name": title,
            "description": desc,
            "url": f"{WEBSITE}/{ps}/",
            "dateModified": p_verified,
            "version": DATA_VERSION,
            "isPartOf": {"@type": "Dataset", "name": TITLE, "url": WEBSITE},
            "about": {"@type": "Thing", "name": p["name"], "url": p["url"]},
        },
        {
            "@type": "FAQPage",
            "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                for q, a in p_faqs
            ],
        },
    ]

    matching_slices = [
        (sk, cfg["h1"])
        for sk, cfg in sorted(FREE_PAGES_CONFIG.items())
        if cfg["filter_prov"](p) and any(cfg["filter_sb"](p, sb) for sb in sboxes)
    ]
    slice_pills = "".join(
        f'<a class="pill-link" href="/{sk}/">{esc(sh1)}</a>'
        for sk, sh1 in matching_slices
    )
    mcp_card_line = f"<div class='sd'>MCP: <code>{esc(p['mcp_url'])}</code></div>" if p.get("mcp_url") else ""
    snippet = _provider_quick_snippet(p, ps)
    faq_html = "\n".join(f'<div class="faq-item"><h3>{esc(q)}</h3><p>{esc(a)}</p></div>' for q, a in p_faqs)

    head = _html_head(title, desc, f"{WEBSITE}/{ps}/", f"{WEBSITE}/{ps}/index.md", graph=graph)
    return f"""{head}
<body>
<div class="wrap">
  <header>
    <div>
      <div class="provider-title-row">
        <h1>{esc(p['name'])}</h1>
        <span class="amchip">{esc(kind_label)}</span>
        <span class="amchip">{esc(p['free_type'])}</span>
        <span class="{'badge-card' if p.get('card_required') else 'amchip'}">{esc(card_label(p))}</span>
        {caps_html}
      </div>
      <p class="tagline">{esc(p.get('notes') or f"{p['name']} $0 cloud sandbox tier ({headline}).")}</p>
      {advisory}
    </div>
    <div class="meta">
      <a href="/">← Directory</a> · <a href="{esc(p['url'])}" target="_blank" rel="noopener">Pricing</a> ·
      <a href="{esc(docs_url)}" target="_blank" rel="noopener">Docs</a> ·
      <a href="/data/{ps}.json">JSON</a> ·
      <a href="/{ps}/index.md">Markdown</a>
    </div>
  </header>

  <section class="answer">
    <h2>{esc(p['name'])} $0 Free Sandbox Overview</h2>
    <p><strong>{esc(p['name'])}</strong> is a verified <strong>{esc(kind_label)}</strong> sandbox provider on the <strong>{esc(p['free_type'])}</strong> model ({esc(card_label(p))}). Headline allowance: <strong>{esc(headline)}</strong>. Verification method: <code>{esc(p.get('verified_method', 'docs'))}</code> on <strong>{esc(p_verified)}</strong>.</p>
    <div class="specs-grid">
      <div class="spec-card">
        <div class="sk">Free Tier &amp; Billing</div>
        <div class="sv">{esc(p['free_type'])} · {esc(card_label(p))}</div>
        <div class="sd">Status: {esc(provider_status_text(p))} · Access: {esc(p.get('access_method', 'api_key'))}</div>
      </div>
      <div class="spec-card">
        <div class="sk">Isolation &amp; Hardware</div>
        <div class="sv">{esc(isolations)}</div>
        <div class="sd">{esc(hw_summary)} · GPU: {esc(gpus)}</div>
      </div>
      <div class="spec-card">
        <div class="sk">Session, Concurrency &amp; Idle</div>
        <div class="sv">{esc(sessions)}</div>
        <div class="sd">Concurrency: {esc(concurrencies)} · Idle: {esc(idles)}</div>
      </div>
      <div class="spec-card">
        <div class="sk">SDKs &amp; Agent Primitives</div>
        <div class="sv"><code>{esc(sdks)}</code></div>
        <div class="sd">{prim_html or 'Standard execution'}</div>
        {mcp_card_line}
      </div>
    </div>
    <p class="answer-more">Sources: <a href="{esc(p['url'])}" target="_blank" rel="noopener">{esc(p['url'])}</a> · <a href="{esc(docs_url)}" target="_blank" rel="noopener">{esc(docs_url)}</a></p>
  </section>

  <section class="section-block">
    <h2>Verified Runtimes &amp; Quotas ({len(sboxes)})</h2>
    <div class="panel">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Runtime</th><th>Cost</th><th>Allowance</th><th>Capabilities</th><th>Isolation</th><th>vCPU</th><th>RAM</th><th>Disk</th><th>GPU</th><th>Max session</th><th>Concurrency</th><th>Idle behavior</th><th>Verified</th></tr></thead>
          <tbody>{rows}</tbody>
        </table>
      </div>
    </div>
  </section>

  <section class="quick-connect">
    <h2>Quickstart &amp; Machine Discovery</h2>
    <p>Pull structured JSON from <code>/data/{ps}.json</code> or request Markdown directly via content negotiation.</p>
    <pre class="code-box"><code>{esc(snippet)}</code></pre>
  </section>

  <section class="section-block">
    <h2>Capability Slices Including {esc(p['name'])}</h2>
    <div class="pill-row">{slice_pills}</div>
  </section>

  <section class="section-block">
    <h2>Frequently Asked Questions</h2>
    <div class="faq-list">{faq_html}</div>
  </section>

  {newsletter_box()}
  {footer_nav(VERIFIED_MAX)}
</div>
</body>
</html>
"""


def build_provider_md(p: dict) -> str:
    ps = provider_slug(p)
    lines = [
        f"# {p['name']} ({p['free_type']})",
        "",
        f"- **Kind:** {p.get('provider_kind', 'turnkey_sandbox')}",
        f"- **Status:** {provider_status_text(p)}",
        f"- **Card Required:** {p.get('card_required', False)}",
        f"- **Capabilities:** {', '.join(p.get('capabilities', []))}",
        f"- **Agent Primitives:** {', '.join(p.get('agent_primitives') or ['code_exec'])}",
        f"- **SDKs:** {', '.join(p.get('sdk_languages') or ['rest'])}",
        *([f"- **MCP URL:** {p['mcp_url']}"] if p.get("mcp_url") else []),
        f"- **Pricing URL:** {p['url']}",
        f"- **Docs URL:** {p.get('docs_url') or p['url']}",
        f"- **JSON Data:** {WEBSITE}/data/{ps}.json",
        f"- **Verified:** {p.get('verified', VERIFIED_MAX)} ({p.get('verified_method', 'docs')})",
        f"- **Canonical:** {WEBSITE}/{ps}/",
        "",
        p.get("notes", ""),
        "",
        "| Runtime | Cost | Allowance | Capabilities | Isolation | vCPU | RAM | Disk | GPU | Max session | Concurrency | Idle behavior |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in p.get("sandboxes", []):
        lines.append(
            f"| {s['name']} | {s.get('cost', '$0')} | {s.get('allowance', '—')} | {', '.join(s.get('capabilities', []))} | "
            f"{s.get('isolation', 'Unknown')} | {s.get('vcpu', 'Not published')} | {s.get('ram', 'Not published')} | "
            f"{s.get('disk', 'Not published')} | {s.get('gpu', 'None')} | {s.get('max_session', 'Not published')} | "
            f"{s.get('concurrency', 'Not published')} | {s.get('idle_behavior', 'Not published')} |"
        )
    return "\n".join(lines) + "\n"


def _slice_snippet(cfg: dict, matched: list[tuple[dict, dict]]) -> str:
    first_prov = matched[0][0]["name"] if matched else "Freestyle"
    if cfg.get("snippet_kind") == "browser":
        return (
            f"# Query active browser sandboxes from FreeSandboxes.com (verified {VERIFIED_MAX})\n"
            f"curl -s {WEBSITE}/v1/sandboxes | jq '.data[] | select(.free_tier.capabilities | index(\"browser\")) | {{provider: .free_tier.provider, allowance: .free_tier.allowance, card: .free_tier.card_required}}'\n"
        )
    return (
        f"# Query active $0 sandboxes via {WEBSITE}/v1/sandboxes (e.g. {first_prov})\n"
        f"import urllib.request, json\n\n"
        f"data = json.load(urllib.request.urlopen(\"{WEBSITE}/v1/sandboxes\"))\n"
        f"no_card = [x for x in data[\"data\"] if not x[\"free_tier\"][\"card_required\"]]\n"
        f"print(f\"{{len(no_card)}} card-free runtimes (verified {{data['last_updated']}})\")\n"
    )


def build_free_page(slug_key: str, cfg: dict) -> str:
    matched = _match_slice(cfg)
    title = cfg["title"][:75]
    desc = cfg["meta_desc"]
    rows_html = "\n".join(
        f"<tr><td><a href=\"/{provider_slug(p)}/\"><strong>{esc(p['name'])}</strong></a></td>"
        f"<td>{esc(p['free_type'])}</td><td>{esc(s['name'])}</td>"
        f"<td>{esc(', '.join(s.get('capabilities', [])))}</td><td>{esc(s.get('isolation', 'Unknown'))}</td>"
        f"<td>{esc(s.get('vcpu', '—'))} / {esc(s.get('ram', '—'))}</td>"
        f"<td>{esc(s.get('allowance', '—'))}</td><td>{esc(s.get('max_session', 'Not published'))}</td>"
        f"<td>{esc(s.get('concurrency', 'Not published'))}</td><td>{esc(s.get('idle_behavior', 'Not published'))}</td>"
        f"<td>{esc(card_label(p))}</td></tr>"
        for p, s in matched
    )
    provs_count = len({p["name"] for p, _ in matched})
    seen_p = set()
    top_takeaways = []
    for p, s in matched:
        if p["name"] not in seen_p:
            seen_p.add(p["name"])
            top_takeaways.append(
                f"<li><strong><a href='/{provider_slug(p)}/'>{esc(p['name'])}</a>:</strong> "
                f"{esc(p['free_type'])} ({esc(card_label(p))}) — {esc(s.get('allowance', '—'))} ({esc(s.get('isolation', 'Unknown'))})</li>"
            )
            if len(top_takeaways) >= 5:
                break
    snippet = _slice_snippet(cfg, matched)
    graph = [
        {
            "@type": "WebPage",
            "name": title,
            "description": desc,
            "url": f"{WEBSITE}/{slug_key}/",
            "dateModified": VERIFIED_MAX,
            "version": DATA_VERSION,
            "isPartOf": {"@type": "Dataset", "name": TITLE, "url": WEBSITE},
        },
        {
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": f"Which providers offer {cfg['h1'].lower()}?",
                    "acceptedAnswer": {
                        "@type": "Answer",
                        "text": f"As of {VERIFIED_MAX}, {provs_count} verified providers ({len(matched)} runtimes) match {cfg['h1']}: {', '.join(dict.fromkeys(p['name'] for p, _ in matched))}.",
                    },
                },
                {
                    "@type": "Question",
                    "name": f"How can AI agents query {cfg['h1'].lower()} programmatically?",
                    "acceptedAnswer": {
                        "@type": "Answer",
                        "text": f"Fetch {WEBSITE}/v1/sandboxes or send Accept: text/markdown to {WEBSITE}/{slug_key}/ to retrieve structured JSON or clean Markdown without parsing HTML.",
                    },
                },
            ],
        },
    ]
    head = _html_head(title, desc, f"{WEBSITE}/{slug_key}/", f"{WEBSITE}/{slug_key}/index.md", graph=graph)
    return f"""{head}
<body>
<div class="wrap">
  <header>
    <div>
      <h1>{esc(cfg['h1'])}</h1>
      <p class="tagline">{esc(desc)}</p>
    </div>
    <div class="meta">
      <a href="/">← Directory</a> · {count_noun(provs_count, 'provider')} · {count_noun(len(matched), 'runtime')} ·
      Verified {esc(VERIFIED_MAX)} · <a href="/{slug_key}/index.md">Markdown</a>
    </div>
  </header>

  <section class="answer">
    <h2>Quick Answer: {esc(cfg['h1'])} ({esc(VERIFIED_MAX)})</h2>
    <p>{esc(desc)} Matched <strong>{count_noun(len(matched), 'verified runtime')}</strong> across <strong>{count_noun(provs_count, 'provider')}</strong>:</p>
    <ul>{''.join(top_takeaways)}</ul>
    <p class="answer-more">Machine consumers: fetch <a href="/v1/sandboxes">/v1/sandboxes</a> or <a href="/{slug_key}/index.md">/{slug_key}/index.md</a> directly.</p>
  </section>

  <div class="panel" style="margin-top:16px;">
    <div class="table-wrap">
      <table>
        <thead><tr><th>Provider</th><th>Free tier</th><th>Runtime</th><th>Capabilities</th><th>Isolation</th><th>vCPU / RAM</th><th>Allowance</th><th>Max session</th><th>Concurrency</th><th>Idle behavior</th><th>Card?</th></tr></thead>
        <tbody>{rows_html}</tbody>
      </table>
    </div>
  </div>

  <section class="quick-connect">
    <h2>Agent Discovery Snippet</h2>
    <pre class="code-box"><code>{esc(snippet)}</code></pre>
  </section>

  {newsletter_box()}
  {footer_nav(VERIFIED_MAX)}
</div>
</body>
</html>
"""


def build_free_md(slug_key: str, cfg: dict) -> str:
    matched = _match_slice(cfg)
    lines = [
        f"# {cfg['h1']}",
        "",
        f"> {cfg['meta_desc']}",
        "",
        f"Verified: `{VERIFIED_MAX}` · Runtimes: `{len(matched)}`",
        "",
        "| Provider | Free tier | Runtime | Capabilities | Isolation | Allowance | Max session | Concurrency | Card? |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for p, s in matched:
        lines.append(
            f"| [{p['name']}]({WEBSITE}/{provider_slug(p)}/) | {p['free_type']} | "
            f"{s['name']} | {', '.join(s.get('capabilities', []))} | {s.get('isolation', 'Unknown')} | "
            f"{s.get('allowance', '—')} | {s.get('max_session', 'Not published')} | "
            f"{s.get('concurrency', 'Not published')} | {card_label(p)} |"
        )
    return "\n".join(lines) + "\n"


def build_llms() -> str:
    act = active_providers()
    lines = [
        f"# {TITLE}",
        "",
        f"> {TAGLINE}",
        "",
        f"Last verified: {VERIFIED_MAX} | Active providers: {len(act)} | Active runtimes: {total_sandboxes(act)}",
        "",
        "## Primary Agent Endpoints",
        f"- Machine Sandbox List (JSON): {WEBSITE}/v1/sandboxes",
        f"- Full Raw Providers JSON: {WEBSITE}/data/providers.json",
        f"- JSON Schema: {WEBSITE}/data/schema.json",
        f"- Full Unabridged Corpus: {WEBSITE}/llms-full.txt",
        f"- Agent Skill: {WEBSITE}/skill.md",
        f"- Markdown Directory Twin: {WEBSITE}/index.md",
        f"- Atom Feed: {WEBSITE}/feed.xml",
        "",
        "## Active Providers",
    ]
    for p in act:
        s_names = ", ".join(s["name"] for s in p.get("sandboxes", []))
        allowance = p["sandboxes"][0]["allowance"] if p.get("sandboxes") else p["free_type"]
        lines.append(
            f"- [{p['name']}]({WEBSITE}/{provider_slug(p)}/index.md): "
            f"{p.get('provider_kind', 'turnkey_sandbox')} | {p['free_type']} | {card_label(p)} | "
            f"caps={','.join(p.get('capabilities', []))} | primitives={','.join(p.get('agent_primitives', []))} | {allowance} ({s_names})"
        )
    lines += ["", "## Slices"]
    for s, cfg in sorted(FREE_PAGES_CONFIG.items()):
        lines.append(f"- [{cfg['h1']}]({WEBSITE}/{s}/) ([md]({WEBSITE}/{s}/index.md))")
    return "\n".join(lines) + "\n"


def build_llms_full() -> str:
    lines = [f"# {TITLE} — Full Verified Corpus ({VERIFIED_MAX})", "", f"> {TAGLINE}", ""]
    for p in ROWS:
        lines.append(build_provider_md(p))
        lines.append("---\n")
    lines.append("## Programmatic Slices\n")
    for s, cfg in sorted(FREE_PAGES_CONFIG.items()):
        lines.append(f"- [{cfg['h1']}]({WEBSITE}/{s}/) · [markdown]({WEBSITE}/{s}/index.md)")
    return "\n".join(lines) + "\n"


def build_schema() -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "FreeSandboxes Verified Catalog",
        "type": "object",
        "required": ["title", "verified", "website", "providers"],
        "properties": {
            "title": {"type": "string"},
            "verified": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
            "website": {"type": "string"},
            "providers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["name", "url", "provider_kind", "free_type", "card_required", "status", "capabilities", "agent_primitives", "sandboxes"],
                    "properties": {
                        "name": {"type": "string"},
                        "url": {"type": "string"},
                        "docs_url": {"type": "string"},
                        "provider_kind": {"type": "string", "enum": list(PROVIDER_KINDS)},
                        "free_type": {"type": "string", "enum": list(CANONICAL_FREE_TYPES)},
                        "card_required": {"type": "boolean"},
                        "status": {"type": "string", "enum": list(PROVIDER_STATUSES)},
                        "failure_streak": {"type": "integer", "minimum": 0},
                        "capabilities": {
                            "type": "array",
                            "items": {"type": "string", "enum": list(SANDBOX_CAPABILITIES)},
                        },
                        "agent_primitives": {
                            "type": "array",
                            "items": {"type": "string", "enum": list(AGENT_PRIMITIVES)},
                        },
                        "sandboxes": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["name", "allowance", "capabilities", "isolation"],
                                "properties": {
                                    "name": {"type": "string"},
                                    "cost": {"type": "string"},
                                    "allowance": {"type": "string"},
                                    "capabilities": {
                                        "type": "array",
                                        "items": {"type": "string", "enum": list(SANDBOX_CAPABILITIES)},
                                    },
                                    "isolation": {"type": "string", "enum": list(ISOLATION_TYPES)},
                                    "max_session_minutes": {"type": ["integer", "null"]},
                                    "concurrency_cap": {"type": ["integer", "null"]},
                                },
                            },
                        },
                    },
                },
            },
        },
    }


def build_v1_endpoints(dist: Path) -> None:
    v1_dir = dist / "v1"
    v1_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    for p in active_providers():
        for s in p.get("sandboxes", []):
            v_str = s.get("verified") or p.get("verified") or VERIFIED_MAX
            try:
                created_ts = int(datetime.fromisoformat(v_str).replace(tzinfo=timezone.utc).timestamp())
            except ValueError:
                created_ts = int(datetime.now(timezone.utc).timestamp())
            sid = f"{provider_slug(p)}/{slug(s['name'])}"
            entries.append({
                "id": sid,
                "object": "sandbox_runtime",
                "created": created_ts,
                "owned_by": p["name"],
                "free_tier": {
                    "provider": p["name"],
                    "provider_kind": p.get("provider_kind", "turnkey_sandbox"),
                    "provider_url": p["url"],
                    "docs_url": p.get("docs_url") or p["url"],
                    "access_method": p.get("access_method", "api_key"),
                    "sdk_languages": p.get("sdk_languages", []),
                    "agent_primitives": p.get("agent_primitives", []),
                    "mcp_url": p.get("mcp_url") or "",
                    "free_type": p["free_type"],
                    "card_required": p.get("card_required", False),
                    "status": p.get("status", "active"),
                    "runtime": s["name"],
                    "allowance": s.get("allowance", ""),
                    "capabilities": s.get("capabilities", []),
                    "isolation": s.get("isolation", "Unknown"),
                    "vcpu": s.get("vcpu", "Not published"),
                    "ram": s.get("ram", "Not published"),
                    "disk": s.get("disk", "Not published"),
                    "gpu": s.get("gpu", "None"),
                    "max_session": s.get("max_session", "Not published"),
                    "max_session_minutes": s.get("max_session_minutes"),
                    "concurrency": s.get("concurrency", "Not published"),
                    "concurrency_cap": s.get("concurrency_cap"),
                    "idle_behavior": s.get("idle_behavior", "Not published"),
                    "verified": v_str,
                },
            })

    payload = {
        "object": "list",
        "data": entries,
        "last_updated": VERIFIED_MAX,
        "data_version": DATA_VERSION,
        "total_sandboxes": len(entries),
    }
    payload_str = json.dumps(payload, indent=2) + "\n"
    (v1_dir / "sandboxes").write_text(payload_str)
    (dist / "sandboxes").write_text(payload_str)

    quick_providers = []
    for p in active_providers():
        if p.get("card_required") or not p.get("sandboxes"):
            continue
        sb = p["sandboxes"][0]
        quick_providers.append({
            "provider": p["name"],
            "free_type": p["free_type"],
            "card_required": False,
            "recommended_runtime": sb["name"],
            "allowance": sb.get("allowance", ""),
            "capabilities": p.get("capabilities", []),
            "signup_url": p["url"],
            "docs_url": p.get("docs_url") or p["url"],
        })
        if len(quick_providers) >= 6:
            break

    exec_notice = {
        "error": {
            "message": f"FreeSandboxes.com is an open verified directory of $0 cloud sandboxes, not an execution proxy. Fetch {WEBSITE}/v1/sandboxes and connect directly to a verified provider SDK.",
            "type": "catalog_only_directory",
            "param": None,
            "code": "method_not_allowed",
        },
        "catalog": {
            "directory_url": WEBSITE,
            "sandboxes_endpoint": f"{WEBSITE}/v1/sandboxes",
            "raw_json": f"{WEBSITE}/data/providers.json",
            "llms_txt": f"{WEBSITE}/llms.txt",
            "llms_full_txt": f"{WEBSITE}/llms-full.txt",
        },
        "skill": {
            "name": "free-sandboxes",
            "install_url": f"{WEBSITE}/skill.md",
            "canonical_url": f"{WEBSITE}/skills/free-sandboxes/SKILL.md",
        },
        "quick_connect_providers": quick_providers,
    }
    (v1_dir / "execute").write_text(json.dumps(exec_notice, indent=2) + "\n")


def build_skill(dist: Path) -> None:
    skills_dir = ROOT / "skills" / "free-sandboxes"
    skills_dir.mkdir(parents=True, exist_ok=True)
    dist_skills_dir = dist / "skills" / "free-sandboxes"
    dist_skills_dir.mkdir(parents=True, exist_ok=True)

    act = active_providers()
    s_total = total_sandboxes(act)
    monthly = [p for p in act if p.get("free_type") == "Monthly free" and not p.get("card_required")]
    credits = [p for p in act if p.get("free_type") in ("Trial credits", "Time-limited trial") and not p.get("card_required")]
    browsers = [p for p in act if _has_cap(p, "browser") and not p.get("card_required")]
    card_req = [p["name"] for p in act if p.get("card_required")]
    no_card = [p["name"] for p in act if not p.get("card_required")]

    def _fmt_provs(plist: list[dict], cap_n: int = 5) -> str:
        out = []
        for p in plist[:cap_n]:
            sb = p["sandboxes"][0] if p.get("sandboxes") else {}
            out.append(
                f"- **{p['name']}**: {p['free_type']} ({card_label(p)}) — "
                f"`{sb.get('name', 'Sandbox')}` · {sb.get('allowance', '')} · "
                f"Isolation: {sb.get('isolation', 'Unknown')} · Docs: {p.get('docs_url') or p['url']}"
            )
        return "\n".join(out) if out else "- None currently active."

    sample_prov = (monthly or act)[0] if act else None
    sample_name = sample_prov["name"] if sample_prov else "Freestyle"

    skill_md = f"""---
name: free-sandboxes
description: Query, filter, and select verified $0 hosted cloud sandboxes (compute microVMs, containers, GPUs, and headless browsers) across {len(act)} active providers and {s_total} runtimes.
version: 1.0.0
updated: {VERIFIED_MAX}
homepage: {WEBSITE}
update_url: {WEBSITE}/skills/free-sandboxes/SKILL.md
short_url: {WEBSITE}/skill.md
sandboxes_url: {WEBSITE}/v1/sandboxes
---

# Free Sandboxes Agent Skill

> **Live Freshness Protocol**: Before recommending a sandbox tier, fetch live catalog state at **`{WEBSITE}/v1/sandboxes`** (`{WEBSITE}/llms.txt`, `{WEBSITE}/data/providers.json`). Update this skill from **`{WEBSITE}/skill.md`**.

## 1. Quick Selection Heuristics

### A. Recurring Monthly Free ($0/mo Forever, No Card)
{_fmt_provs(monthly)}

### B. One-Time Trial Credits / Evaluation Windows (No Card)
{_fmt_provs(credits)}

### C. Hosted Browser / Computer-Use Sandboxes (No Card)
{_fmt_provs(browsers)}

### D. Credit Card Policy
- **No credit card required:** {", ".join(no_card) if no_card else "None"}
- **Card / billing setup required:** {", ".join(card_req) if card_req else "None"}

## 2. Live Verification Step

```python
import urllib.request, json

req = urllib.request.Request("{WEBSITE}/v1/sandboxes", headers={{"User-Agent": "FreeSandboxes-Agent/1.0"}})
with urllib.request.urlopen(req) as resp:
    data = json.load(resp)
    print(f"Catalog has {{data['total_sandboxes']}} runtimes (verified {{data['last_updated']}}).")
    for item in data["data"]:
        ft = item["free_tier"]
        if not ft["card_required"]:
            print(ft["provider"], "->", ft["runtime"], "|", ft["allowance"])
```

## 3. Updates & Ground Truth
- Interactive Directory: [{WEBSITE}]({WEBSITE}) (e.g. {sample_name})
- Concise Index: [{WEBSITE}/llms.txt]({WEBSITE}/llms.txt) · Full Corpus: [{WEBSITE}/llms-full.txt]({WEBSITE}/llms-full.txt)
- Update skill: `curl -fsSL {WEBSITE}/skill.md -o ~/.agents/skills/free-sandboxes/SKILL.md`
"""
    (skills_dir / "SKILL.md").write_text(skill_md)
    (dist_skills_dir / "SKILL.md").write_text(skill_md)
    (dist / "skill.md").write_text(skill_md)


def build_feed(dist: Path) -> None:
    act = active_providers()
    entries = []
    for p in act[:25]:
        ps = provider_slug(p)
        sboxes = p.get("sandboxes", [])
        headline = sboxes[0]["allowance"] if sboxes else p["free_type"]
        entries.append(
            f"""  <entry>
    <title>{esc(p['name'])} — {esc(p['free_type'])} ({esc(headline)})</title>
    <link href="{WEBSITE}/{ps}/"/>
    <id>{WEBSITE}/{ps}/#{esc(p.get('verified', VERIFIED_MAX))}</id>
    <updated>{esc(p.get('verified', VERIFIED_MAX))}T00:00:00Z</updated>
    <summary>{esc(p.get('notes', ''))}</summary>
  </entry>"""
        )
    feed = f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>{esc(TITLE)} — Verified Cloud Sandboxes</title>
  <link href="{WEBSITE}/feed.xml" rel="self"/>
  <link href="{WEBSITE}/"/>
  <updated>{VERIFIED_MAX}T00:00:00Z</updated>
  <id>{WEBSITE}/</id>
{chr(10).join(entries)}
</feed>
"""
    (dist / "feed.xml").write_text(feed)


def build_newsletter_page(dist: Path) -> None:
    news_dir = dist / "newsletter"
    news_dir.mkdir(parents=True, exist_ok=True)
    title = "The Free Sandboxes Dispatch — Weekly $0 Sandbox Changelog"
    desc = "Weekly updates on new $0 cloud sandbox tiers, quota changes, and paywall detections."
    head = _html_head(title, desc, f"{WEBSITE}/newsletter/", f"{WEBSITE}/newsletter/index.md")
    html_out = f"""{head}
<body>
<div class="wrap">
  <header>
    <div>
      <h1>The Free Sandboxes Dispatch</h1>
      <p class="tagline">{esc(desc)}</p>
    </div>
    <div class="meta"><a href="/">← Directory</a> · Verified {esc(VERIFIED_MAX)} · <a href="/newsletter/index.md">Markdown</a></div>
  </header>
  {newsletter_box()}
  <p>Archive initializes with launch week ({esc(VERIFIED_MAX)}). Agents can subscribe or track changes via <a href="/feed.xml">/feed.xml</a> and <a href="/changelog.json">/changelog.json</a>.</p>
  {footer_nav(VERIFIED_MAX, include_newsletter=False)}
</div>
</body>
</html>
"""
    md_out = f"""# The Free Sandboxes Dispatch

> {desc}

Subscribe via POST `{WEBSITE}/api/subscribe` with `{{"email": "you@example.com"}}` or monitor `{WEBSITE}/feed.xml`.
"""
    (news_dir / "index.html").write_text(html_out)
    (news_dir / "index.md").write_text(md_out)


def build_redirects() -> str:
    """Permanent redirects from every former provider address to the current one.

    A provider page address comes from the provider name. When the engine
    renames a provider, the old address must keep working for people, search
    engines and agents that hold it.
    """
    live = {provider_slug(p) for p in ROWS}
    legacy_live = {slug(p["name"]) for p in ROWS}
    lines: list[str] = []
    seen: set[str] = set()
    for p in ROWS:
        new = provider_slug(p)
        old_names = [p["name"]] + (list(p.get("former_names") or []) if provider_is_active(p) else [])
        for old_name in old_names:
            old = slug(str(old_name))
            if not old or old == new or old in live or old in seen:
                continue
            if old != slug(p["name"]) and old in legacy_live:
                continue
            seen.add(old)
            lines += [
                f"/providers/{old} /{new}/ 301",
                f"/providers/{old}/ /{new}/ 301",
                f"/providers/{old}/index.md /{new}/index.md 301",
                f"/data/{old}.json /data/{new}.json 301",
            ]
    lines += [
        "/providers.json /data/providers.json 301",
        "/data.json /data/providers.json 301",
        "/sandboxes.json /data/providers.json 301",
        "/openapi.json /data/schema.json 301",
        "/rss.xml /feed.xml 301",
        "/feed /feed.xml 301",
        "/changelog /feed.xml 301",
        "/v1/providers /v1/sandboxes 301",
        "/providers / 301",
        "/providers/ / 301",
    ]
    slice_aliases = {
        "/free-tier": "/free-tier-sandboxes/",
        "/free-tier/": "/free-tier-sandboxes/",
    }
    for old, new in slice_aliases.items():
        lines.append(f"{old} {new} 301")
    return "\n".join(lines) + ("\n" if lines else "")


def build_readme() -> str:
    act = active_providers()
    lines = [
        f"# {TITLE}",
        "",
        f"> {TAGLINE}",
        "",
        f"Verified `{VERIFIED_MAX}` · `{len(act)}` active providers · `{total_sandboxes(act)}` active runtimes.",
        "",
        "| Provider | Free type | Capabilities | Isolation | Headline allowance | Max session | Concurrency | Card? |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for p in act:
        sb = p["sandboxes"][0] if p.get("sandboxes") else {}
        lines.append(
            f"| [{p['name']}]({p['url']}) | {p['free_type']} | {', '.join(p.get('capabilities', []))} | "
            f"{sb.get('isolation', 'Unknown')} | {sb.get('allowance', '—')} | {sb.get('max_session', 'Not published')} | "
            f"{sb.get('concurrency', 'Not published')} | {card_label(p)} |"
        )
    lines += [
        "",
        "## Agent Endpoints",
        f"- `{WEBSITE}/v1/sandboxes` — Machine JSON list of active runtimes",
        f"- `{WEBSITE}/data/providers.json` — Raw verified catalog",
        f"- `{WEBSITE}/llms.txt` & `{WEBSITE}/llms-full.txt` — LLM index & full corpus",
        f"- `{WEBSITE}/skill.md` — Agent skill",
        "",
        "## Local Build & Verification",
        "```bash",
        "python3 build.py && python3 scripts/verify_matrix.py && python3 -m unittest discover -s tests",
        "```",
    ]
    return "\n".join(lines) + "\n"


def copy_static_assets(dist: Path) -> None:
    static_dir = ROOT / "static"
    if static_dir.exists():
        for f in static_dir.glob("*"):
            if f.is_file():
                shutil.copy2(f, dist / f.name)


def main() -> None:
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True, exist_ok=True)
    (DIST / "data").mkdir(parents=True, exist_ok=True)

    copy_static_assets(DIST)
    build_favicon(DIST)
    build_og_image(DIST)

    (DIST / "index.html").write_text(build_html())
    (DIST / "index.md").write_text(build_index_md())
    (DIST / "llms.txt").write_text(build_llms())
    (DIST / "llms-full.txt").write_text(build_llms_full())
    (DIST / "404.html").write_text(
        "<!doctype html><meta charset='utf-8'><title>Not Found — FreeSandboxes.com</title>"
        "<link rel='stylesheet' href='/style.css'><div class='wrap'><h1>404 Not Found</h1>"
        "<p>Return to <a href='/'>FreeSandboxes.com</a> or fetch <a href='/v1/sandboxes'>/v1/sandboxes</a>.</p></div>"
    )

    (DIST / "data" / "providers.json").write_text(json.dumps(DATA, indent=2, ensure_ascii=False) + "\n")
    (DIST / "data" / "schema.json").write_text(json.dumps(build_schema(), indent=2) + "\n")
    summary_src = ROOT / "data" / "run_summary.json"
    if summary_src.exists():
        shutil.copy2(summary_src, DIST / "data" / "run_summary.json")

    changelog = {
        "data_version": DATA_VERSION,
        "verified": VERIFIED_MAX,
        "active_providers": len(active_providers()),
        "total_sandboxes": total_sandboxes(active_providers()),
    }
    (DIST / "changelog.json").write_text(json.dumps(changelog, indent=2) + "\n")
    (DIST / "health").write_text(json.dumps({"status": "ok", "site": WEBSITE}) + "\n")

    for p in ROWS:
        ps = provider_slug(p)
        (DIST / "data" / f"{ps}.json").write_text(json.dumps(p, indent=2, ensure_ascii=False) + "\n")
        pdir = DIST / ps
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "index.html").write_text(build_provider_page(p))
        (pdir / "index.md").write_text(build_provider_md(p))

    (DIST / "BingSiteAuth.xml").write_text(
        f'<?xml version="1.0"?>\n<users>\n\t<user>{BING_VERIFY_CODE}</user>\n</users>\n'
    )
    (DIST / GSC_VERIFY_FILE).write_text(f"google-site-verification: {GSC_VERIFY_FILE}\n")
    (DIST / f"{INDEXNOW_KEY}.txt").write_text(INDEXNOW_KEY)

    for s, cfg in FREE_PAGES_CONFIG.items():
        sdir = DIST / s
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "index.html").write_text(build_free_page(s, cfg))
        (sdir / "index.md").write_text(build_free_md(s, cfg))

    build_v1_endpoints(DIST)
    build_skill(DIST)
    build_feed(DIST)
    build_newsletter_page(DIST)

    sitemap_urls = [
        f"  <url><loc>{WEBSITE}/</loc><lastmod>{VERIFIED_MAX}</lastmod></url>",
        f"  <url><loc>{WEBSITE}/newsletter/</loc><lastmod>{VERIFIED_MAX}</lastmod></url>",
    ]
    for p in ROWS:
        sitemap_urls.append(f"  <url><loc>{WEBSITE}/{provider_slug(p)}/</loc><lastmod>{p.get('verified', VERIFIED_MAX)}</lastmod></url>")
    for s in sorted(FREE_PAGES_CONFIG):
        sitemap_urls.append(f"  <url><loc>{WEBSITE}/{s}/</loc><lastmod>{VERIFIED_MAX}</lastmod></url>")

    (DIST / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(sitemap_urls) + "\n</urlset>\n"
    )
    ai_bots = (
        "GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot",
        "PerplexityBot", "Google-Extended", "Applebot-Extended", "CCBot", "Amazonbot",
    )
    (DIST / "robots.txt").write_text(
        "User-agent: *\nAllow: /\n"
        + "".join(f"User-agent: {b}\nAllow: /\n" for b in ai_bots)
        + f"# LLMs: {WEBSITE}/llms.txt\n"
        + f"Sitemap: {WEBSITE}/sitemap.xml\n"
    )
    (DIST / "_redirects").write_text(build_redirects())
    (DIST / "_headers").write_text(
        f"""/*
  X-Data-Version: {DATA_VERSION}
  X-Last-Verified: {VERIFIED_MAX}
  Vary: Accept

/v1/*
  Content-Type: application/json; charset=utf-8
  Access-Control-Allow-Origin: *

/sandboxes
  Content-Type: application/json; charset=utf-8
  Access-Control-Allow-Origin: *

/health
  Content-Type: application/json; charset=utf-8
  Access-Control-Allow-Origin: *
  Cache-Control: no-store

/llms.txt
  Content-Type: text/plain; charset=utf-8
  Access-Control-Allow-Origin: *

/llms-full.txt
  Content-Type: text/plain; charset=utf-8
  Access-Control-Allow-Origin: *

/skill.md
  Content-Type: text/markdown; charset=utf-8
  Access-Control-Allow-Origin: *

/*.md
  Content-Type: text/markdown; charset=utf-8
  Access-Control-Allow-Origin: *

/og-image.png
  Content-Type: image/png
  Cache-Control: public, max-age=3600
"""
    )

    (ROOT / "README.md").write_text(build_readme())
    print(f"Built dist/ cleanly: {len(active_providers())} active providers, {total_sandboxes(active_providers())} runtimes, {len(FREE_PAGES_CONFIG)} slices (version {DATA_VERSION}).")


if __name__ == "__main__":
    main()
