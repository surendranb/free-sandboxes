#!/usr/bin/env python3
"""Build static, agent-first FreeSandboxes.dev outputs from data/providers.json."""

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
DATA_VERSION = f"{VERIFIED_MAX}.{len(ROWS)}.{sum(len(p.get('sandboxes', [])) for p in ROWS)}"


def esc(s) -> str:
    return html.escape(str(s or ""), quote=True)


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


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


def card_label(p: dict) -> str:
    return "Card required" if p.get("card_required") else "No card"


def gtag() -> str:
    return ""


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

    draw_text(112, 122, "FREESANDBOXES.DEV", 9, white)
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
    draw_text(458, 506, "AGENT /V1/SANDBOXES", 3, dark)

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
    col1 = ["free-cloud-sandboxes", "free-turnkey-sandboxes", "free-hyperscaler-sandboxes", "free-vps-trial-sandboxes", "free-no-card-sandboxes", "free-monthly-sandboxes"]
    col2 = ["free-compute-sandboxes", "free-browser-sandboxes", "free-gpu-sandboxes", "free-persistent-sandboxes", "free-trial-credit-sandboxes"]
    col3 = ["free-microvm-sandboxes", "free-mcp-sandboxes", "free-python-sandboxes", "free-typescript-sandboxes", "free-ai-agent-sandboxes"]

    def _li(items):
        return "\n".join(f'<li><a href="/{k}/">{esc(slice_links[k])}</a></li>' for k in items if k in slice_links)

    prov_lis = "\n".join(
        f'<li><a href="/providers/{slug(p["name"])}/">{esc(p["name"])}</a></li>'
        for p in ROWS
    )
    news_link = ' · <a href="/newsletter/">Weekly Dispatch</a>' if include_newsletter else ""
    return f"""<footer>
  <div class="fsection">
    <div class="fheader">
      <h2>Directory by Capability &amp; Tier</h2>
      <p>Verified {verified} · {len(act)} active providers · {total_sandboxes(act)} active runtimes</p>
    </div>
    <div class="fcols">
      <div class="fcol"><h3>Free Tiers &amp; Access</h3><ul>{_li(col1)}</ul></div>
      <div class="fcol"><h3>Capabilities</h3><ul>{_li(col2)}</ul></div>
      <div class="fcol"><h3>Isolation &amp; SDKs</h3><ul>{_li(col3)}</ul></div>
      <div class="fcol"><h3>All Providers ({len(ROWS)})</h3><ul>{prov_lis}</ul></div>
    </div>
  </div>
  <div class="fbottom">
    <div class="fbottom-links">
      <span class="fbottom-title">Agent &amp; Machine Surfaces:</span>
      <a href="/v1/sandboxes">/v1/sandboxes</a> ·
      <a href="/data/providers.json">/data/providers.json</a> ·
      <a href="/data/schema.json">/data/schema.json</a> ·
      <a href="/llms.txt">/llms.txt</a> ·
      <a href="/llms-full.txt">/llms-full.txt</a> ·
      <a href="/skill.md">/skill.md</a> ·
      <a href="/feed.xml">/feed.xml</a>{news_link}
    </div>
    <p class="fmeta">FreeSandboxes.dev is an open machine-verified directory — never an execution proxy. Built for agents first.</p>
  </div>
</footer>"""


def answer_block() -> str:
    act = active_providers()
    monthly = [p for p in act if p.get("free_type") == "Monthly free"]
    nocard = [p for p in act if not p.get("card_required")]
    browsers = [p for p in act if _has_cap(p, "browser")]
    computes = [p for p in act if _has_cap(p, "compute")]
    preview = act[:6]
    rows_html = "\n".join(
        f"<tr><td><a href='/providers/{slug(p['name'])}/'>{esc(p['name'])}</a></td>"
        f"<td>{esc(p['free_type'])}</td>"
        f"<td>{esc(', '.join(p.get('capabilities', [])))}</td>"
        f"<td>{esc(p['sandboxes'][0]['allowance'] if p.get('sandboxes') else '—')}</td>"
        f"<td>{esc(card_label(p))}</td></tr>"
        for p in preview
    )
    return f"""<section class="answer">
  <h2>Which hosted cloud sandboxes are actually free right now?</h2>
  <p>As of <strong>{esc(VERIFIED_MAX)}</strong>, FreeSandboxes tracks <strong>{len(act)} verified active providers</strong> ({total_sandboxes(act)} runtimes): <strong>{len(monthly)}</strong> recurring monthly free tiers, <strong>{len(nocard)}</strong> no-card-required providers, <strong>{len(computes)}</strong> compute runtimes, and <strong>{len(browsers)}</strong> hosted browser sandboxes.</p>
  <div class="table-wrap"><table class="answer-table">
    <thead><tr><th>Provider</th><th>Free type</th><th>Capabilities</th><th>Headline allowance</th><th>Card policy</th></tr></thead>
    <tbody>{rows_html}</tbody>
  </table></div>
  <p class="answer-more">Agents: fetch <a href="/v1/sandboxes">/v1/sandboxes</a> or <a href="/llms.txt">/llms.txt</a> directly without JavaScript.</p>
</section>"""


def newsletter_box() -> str:
    return """<section class="newsletter-box">
  <h3>The Free Sandboxes Dispatch</h3>
  <p>Weekly changelog of new $0 sandbox tiers, quota cuts, and paywall alerts. Or POST JSON to <code>/api/subscribe</code>.</p>
  <form class="newsletter-form" onsubmit="return submitDispatch(event, this)">
    <div class="newsletter-form-row">
      <input type="email" name="email" required placeholder="you@company.com" aria-label="Email address">
      <input type="text" name="b_name" tabindex="-1" autocomplete="off" style="display:none" aria-hidden="true">
      <button type="submit">Subscribe</button>
    </div>
    <div class="newsletter-msg" aria-live="polite"></div>
  </form>
  <script>
  async function submitDispatch(e, form){
    e.preventDefault();
    var msg = form.querySelector('.newsletter-msg');
    var email = form.email.value.trim();
    msg.textContent = 'Subscribing…';
    try {
      var res = await fetch('/api/subscribe', {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({email:email, b_name:form.b_name.value, source:'web_form'})
      });
      var d = await res.json();
      msg.textContent = d.success ? d.message : (d.error || 'Subscription failed.');
      if(d.success) form.reset();
    } catch(err){ msg.textContent = 'Network error. Please retry.'; }
    return false;
  }
  </script>
</section>"""


def _html_head(title: str, desc: str, canonical: str, md_alt: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{esc(title)}</title>
  <meta name="description" content="{esc(desc)}">
  <meta name="data-version" content="{esc(DATA_VERSION)}">
  <link rel="canonical" href="{esc(canonical)}">
  <link rel="alternate" type="text/markdown" href="{esc(md_alt)}">
  <link rel="alternate" type="application/atom+xml" href="{WEBSITE}/feed.xml">
  <link rel="icon" href="/favicon.svg" type="image/svg+xml">
  <link rel="icon" href="/favicon.ico" sizes="32x32">
  <link rel="apple-touch-icon" href="/apple-touch-icon.png">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(desc)}">
  <meta property="og:url" content="{esc(canonical)}">
  <meta property="og:image" content="{WEBSITE}/og-image.png">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{esc(title)}">
  <meta name="twitter:description" content="{esc(desc)}">
  <meta name="twitter:image" content="{WEBSITE}/og-image.png">
  <link rel="stylesheet" href="/style.css">
</head>"""


def build_html() -> str:
    act = active_providers()
    title = f"{TITLE} — $0 Cloud Sandboxes for Agents & Developers"
    desc = f"Machine-verified directory of {len(act)} active $0 hosted cloud sandboxes ({total_sandboxes(act)} runtimes): microVMs, containers, GPUs, and headless browsers."
    slugs_map = {p["name"]: slug(p["name"]) for p in ROWS}

    noscript_rows = []
    for p in ROWS:
        for s in p.get("sandboxes", []):
            noscript_rows.append(
                f"<tr><td><a href='/providers/{slug(p['name'])}/'>{esc(p['name'])}</a></td>"
                f"<td>{esc(p['free_type'])}</td>"
                f"<td>{esc(s['name'])}</td>"
                f"<td>{esc(', '.join(s.get('capabilities', [])))}</td>"
                f"<td>{esc(s.get('isolation', 'Unknown'))}</td>"
                f"<td>{esc(s.get('allowance', '—'))}</td>"
                f"<td>{esc(s.get('max_session', 'Not published'))}</td>"
                f"<td>{esc(s.get('concurrency', 'Not published'))}</td>"
                f"<td>{esc(s.get('idle_behavior', 'Not published'))}</td>"
                f"<td>{esc(card_label(p))}</td></tr>"
            )
    if not noscript_rows:
        noscript_rows.append("<tr><td colspan='10'>No verified sandboxes yet.</td></tr>")

    head = _html_head(title, desc, f"{WEBSITE}/", f"{WEBSITE}/index.md")
    return f"""{head}
<body>
<div class="wrap">
  <header>
    <div>
      <h1>{esc(TITLE)}</h1>
      <p class="tagline">{esc(TAGLINE)}</p>
    </div>
    <div class="meta">
      Verified {esc(VERIFIED_MAX)} · {len(act)} active providers · {total_sandboxes(act)} runtimes ·
      <a href="/llms.txt">llms.txt</a> · <a href="/v1/sandboxes">/v1/sandboxes</a> ·
      <a href="#about" id="about-btn">About</a>
    </div>
  </header>

  <main id="app">
    <div class="table-wrap">
      <table>
        <thead><tr><th>Provider</th><th>Free tier</th><th>Runtime</th><th>Capabilities</th><th>Isolation</th><th>Allowance</th><th>Max session</th><th>Concurrency</th><th>Idle behavior</th><th>Card?</th></tr></thead>
        <tbody>{''.join(noscript_rows)}</tbody>
      </table>
    </div>
  </main>

  {answer_block()}
  {newsletter_box()}
  {footer_nav(VERIFIED_MAX)}
</div>

<div id="about">
  <div class="modal">
    <button class="close" type="button">Close</button>
    <h2>About FreeSandboxes.dev</h2>
    <p>FreeSandboxes.dev tracks hosted cloud sandbox APIs with real $0 free tiers (recurring monthly allowances, one-time starter credits, and time-limited trials). Self-hosted runtimes and pay-from-minute-one sandboxes are excluded.</p>
    <ul>
      <li><strong>3-Route Verification:</strong> Open JSON feeds -&gt; official <code>llms.txt</code>/<code>.md</code> docs (via <code>gemini-3.5-flash-lite</code>) -&gt; Antigravity Cloud Client remote Chrome (<code>antigravity-preview-09-2026</code>).</li>
      <li><strong>Agent-First Surfaces:</strong> Send <code>Accept: text/markdown</code> to any route or fetch <code>/v1/sandboxes</code>, <code>/data/providers.json</code>, <code>/llms.txt</code>, or <code>/skill.md</code>.</li>
    </ul>
  </div>
</div>

<script>
const DATA = {json.dumps(DATA)};
const SLUGS = {json.dumps(slugs_map)};
</script>
<script src="/app.js"></script>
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
                f"| [{p['name']}]({WEBSITE}/providers/{slug(p['name'])}/){st} | {p['free_type']} | "
                f"{s['name']} | {', '.join(s.get('capabilities', []))} | {s.get('isolation', 'Unknown')} | "
                f"{s.get('allowance', '—')} | {s.get('max_session', 'Not published')} | "
                f"{s.get('concurrency', 'Not published')} | {card_label(p)} |"
            )
    lines += ["", "## Slices", ""]
    for s, cfg in sorted(FREE_PAGES_CONFIG.items()):
        lines.append(f"- [{cfg['h1']}]({WEBSITE}/{s}/) ([md]({WEBSITE}/{s}/index.md))")
    return "\n".join(lines) + "\n"


def build_provider_page(p: dict) -> str:
    ps = slug(p["name"])
    title = f"{p['name']} Free Tier — FreeSandboxes.dev"
    sboxes = p.get("sandboxes", [])
    headline = sboxes[0]["allowance"] if sboxes else p.get("free_type", "$0 tier")
    desc = f"{p['name']} free cloud sandbox specs: {p['free_type']}, {headline}, {card_label(p)}. Verified {p.get('verified', VERIFIED_MAX)}."
    advisory = ""
    if p.get("dead") or p.get("status") == "deprecated":
        advisory = f"<div class='advisory-danger'>Deprecated / Paywalled: {esc(p.get('status_reason') or 'Free tier discontinued across multiple checks.')}</div>"
    elif p.get("status") == "deprecated_pending":
        advisory = f"<div class='advisory-warn'>Flagged for review: {esc(p.get('status_reason') or 'Potential paywall or quota change detected.')}</div>"
    elif is_stale_provider(p):
        advisory = f"<div class='advisory-warn'>Stale verification ({esc(p.get('verified', ''))}): unconfirmed in recent runs.</div>"

    rows = "\n".join(
        f"<tr><td>{esc(s['name'])}</td><td>{esc(s.get('allowance', '—'))}</td>"
        f"<td>{esc(', '.join(s.get('capabilities', [])))}</td><td>{esc(s.get('isolation', 'Unknown'))}</td>"
        f"<td>{esc(s.get('vcpu', 'Not published'))} / {esc(s.get('ram', 'Not published'))} / {esc(s.get('disk', 'Not published'))}</td>"
        f"<td>{esc(s.get('gpu', 'None'))}</td><td>{esc(s.get('max_session', 'Not published'))}</td>"
        f"<td>{esc(s.get('concurrency', 'Not published'))}</td><td>{esc(s.get('idle_behavior', 'Not published'))}</td>"
        f"<td>{esc(s.get('verified', p.get('verified', VERIFIED_MAX)))}</td></tr>"
        for s in sboxes
    )
    caps_html = "".join(f"<span class='amchip'>{esc(c)}</span>" for c in p.get("capabilities", []))
    sdks = ", ".join(p.get("sdk_languages") or ["rest"])
    head = _html_head(title, desc, f"{WEBSITE}/providers/{ps}/", f"{WEBSITE}/providers/{ps}/index.md")
    return f"""{head}
<body>
<div class="wrap">
  <header>
    <div>
      <div class="provider-title-row">
        <h1>{esc(p['name'])}</h1>
        <span class="amchip">{esc(p['free_type'])}</span>
        <span class="amchip">{esc(card_label(p))}</span>
        {caps_html}
      </div>
      <p class="tagline">{esc(p.get('notes', ''))}</p>
      {advisory}
    </div>
    <div class="meta">
      <a href="/">← All providers</a> · <a href="{esc(p['url'])}" target="_blank" rel="noopener">Official pricing</a> ·
      <a href="/providers/{ps}/index.md">Markdown</a>
    </div>
  </header>

  <section class="answer">
    <h2>{esc(p['name'])} $0 Free Sandbox Summary</h2>
    <p><strong>{esc(p['name'])}</strong> offers <strong>{esc(p['free_type'])}</strong> access ({esc(card_label(p))}) with <strong>{count_noun(len(sboxes), 'verified runtime')}</strong>. SDKs: <code>{esc(sdks)}</code>. Verified <strong>{esc(p.get('verified', VERIFIED_MAX))}</strong>.</p>
  </section>

  <div class="panel" style="margin-top:18px;">
    <div class="table-wrap">
      <table>
        <thead><tr><th>Runtime</th><th>Allowance</th><th>Capabilities</th><th>Isolation</th><th>vCPU / RAM / Disk</th><th>GPU</th><th>Max session</th><th>Concurrency</th><th>Idle behavior</th><th>Verified</th></tr></thead>
        <tbody>{rows}</tbody>
      </table>
    </div>
  </div>

  {newsletter_box()}
  {footer_nav(VERIFIED_MAX)}
</div>
</body>
</html>
"""


def build_provider_md(p: dict) -> str:
    ps = slug(p["name"])
    lines = [
        f"# {p['name']} ({p['free_type']})",
        "",
        f"- **Status:** {provider_status_text(p)}",
        f"- **Card Required:** {p.get('card_required', False)}",
        f"- **Capabilities:** {', '.join(p.get('capabilities', []))}",
        f"- **SDKs:** {', '.join(p.get('sdk_languages') or ['rest'])}",
        f"- **Pricing URL:** {p['url']}",
        f"- **Docs URL:** {p.get('docs_url') or p['url']}",
        f"- **Verified:** {p.get('verified', VERIFIED_MAX)}",
        f"- **Canonical:** {WEBSITE}/providers/{ps}/",
        "",
        p.get("notes", ""),
        "",
        "| Runtime | Allowance | Capabilities | Isolation | vCPU | RAM | Disk | GPU | Max session | Concurrency | Idle behavior |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in p.get("sandboxes", []):
        lines.append(
            f"| {s['name']} | {s.get('allowance', '—')} | {', '.join(s.get('capabilities', []))} | "
            f"{s.get('isolation', 'Unknown')} | {s.get('vcpu', 'Not published')} | {s.get('ram', 'Not published')} | "
            f"{s.get('disk', 'Not published')} | {s.get('gpu', 'None')} | {s.get('max_session', 'Not published')} | "
            f"{s.get('concurrency', 'Not published')} | {s.get('idle_behavior', 'Not published')} |"
        )
    return "\n".join(lines) + "\n"


def _slice_snippet(cfg: dict, matched: list[tuple[dict, dict]]) -> str:
    first_prov = matched[0][0]["name"] if matched else "Freestyle"
    if cfg.get("snippet_kind") == "browser":
        return (
            f"# Query active browser sandboxes from FreeSandboxes.dev (verified {VERIFIED_MAX})\n"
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
        f"<tr><td><a href='/providers/{slug(p['name'])}/'>{esc(p['name'])}</a></td>"
        f"<td>{esc(p['free_type'])}</td><td>{esc(s['name'])}</td>"
        f"<td>{esc(', '.join(s.get('capabilities', [])))}</td><td>{esc(s.get('isolation', 'Unknown'))}</td>"
        f"<td>{esc(s.get('allowance', '—'))}</td><td>{esc(s.get('max_session', 'Not published'))}</td>"
        f"<td>{esc(s.get('concurrency', 'Not published'))}</td><td>{esc(card_label(p))}</td></tr>"
        for p, s in matched
    )
    provs_count = len({p["name"] for p, _ in matched})
    snippet = _slice_snippet(cfg, matched)
    head = _html_head(title, desc, f"{WEBSITE}/{slug_key}/", f"{WEBSITE}/{slug_key}/index.md")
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
    <h2>Verified {esc(cfg['h1'])} ({esc(VERIFIED_MAX)})</h2>
    <p>Matched <strong>{count_noun(len(matched), 'verified runtime')}</strong> across <strong>{count_noun(provs_count, 'provider')}</strong>. Fetch machine JSON at <a href="/v1/sandboxes">/v1/sandboxes</a>.</p>
  </section>

  <div class="panel" style="margin-top:16px;">
    <div class="table-wrap">
      <table>
        <thead><tr><th>Provider</th><th>Free tier</th><th>Runtime</th><th>Capabilities</th><th>Isolation</th><th>Allowance</th><th>Max session</th><th>Concurrency</th><th>Card?</th></tr></thead>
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
            f"| [{p['name']}]({WEBSITE}/providers/{slug(p['name'])}/) | {p['free_type']} | "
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
            f"- [{p['name']}]({WEBSITE}/providers/{slug(p['name'])}/index.md): "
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
            sid = f"{slug(p['name'])}/{slug(s['name'])}"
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
            "message": f"FreeSandboxes.dev is an open verified directory of $0 cloud sandboxes, not an execution proxy. Fetch {WEBSITE}/v1/sandboxes and connect directly to a verified provider SDK.",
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
        ps = slug(p["name"])
        sboxes = p.get("sandboxes", [])
        headline = sboxes[0]["allowance"] if sboxes else p["free_type"]
        entries.append(
            f"""  <entry>
    <title>{esc(p['name'])} — {esc(p['free_type'])} ({esc(headline)})</title>
    <link href="{WEBSITE}/providers/{ps}/"/>
    <id>{WEBSITE}/providers/{ps}/#{esc(p.get('verified', VERIFIED_MAX))}</id>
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
        "<!doctype html><meta charset='utf-8'><title>Not Found — FreeSandboxes.dev</title>"
        "<link rel='stylesheet' href='/style.css'><div class='wrap'><h1>404 Not Found</h1>"
        "<p>Return to <a href='/'>FreeSandboxes.dev</a> or fetch <a href='/v1/sandboxes'>/v1/sandboxes</a>.</p></div>"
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

    for p in ROWS:
        ps = slug(p["name"])
        pdir = DIST / "providers" / ps
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "index.html").write_text(build_provider_page(p))
        (pdir / "index.md").write_text(build_provider_md(p))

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
        sitemap_urls.append(f"  <url><loc>{WEBSITE}/providers/{slug(p['name'])}/</loc><lastmod>{p.get('verified', VERIFIED_MAX)}</lastmod></url>")
    for s in sorted(FREE_PAGES_CONFIG):
        sitemap_urls.append(f"  <url><loc>{WEBSITE}/{s}/</loc><lastmod>{VERIFIED_MAX}</lastmod></url>")

    (DIST / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(sitemap_urls) + "\n</urlset>\n"
    )
    (DIST / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {WEBSITE}/sitemap.xml\n")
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
