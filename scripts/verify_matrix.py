#!/usr/bin/env python3
"""Automated verification suite for the programmatic free-* matrix & authoritative projections on freesandboxes.com."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
sys.path.insert(0, str(ROOT))

from build import DATA_VERSION, FREE_PAGES_CONFIG, ROWS, WEBSITE, slug
from core.catalog_schema import AGENT_PRIMITIVES, CANONICAL_FREE_TYPES, ISOLATION_TYPES, PROVIDER_KINDS, PROVIDER_STATUSES, SANDBOX_CAPABILITIES

ALLOWED_MISSING_DIST = {"/api/subscribe"}


def _internal_target_exists(raw_url: str) -> bool:
    path = raw_url.split("#", 1)[0].split("?", 1)[0].strip()
    if not path.startswith("/") or path.startswith("//"):
        return True
    if path in ALLOWED_MISSING_DIST or path.startswith("/api/"):
        return True
    rel = path.lstrip("/")
    if not rel:
        return (DIST / "index.html").exists()
    candidate = DIST / rel
    return candidate.is_file() or (candidate / "index.html").is_file()


def _collect_broken_links(html_text: str, page_label: str) -> list[str]:
    errs = []
    for attr in ("href", "src"):
        for target in re.findall(rf'{attr}=["\'](/[^"\']*)["\']', html_text):
            if not _internal_target_exists(target):
                errs.append(f"{page_label}: broken internal {attr}='{target}'")
    return errs


def verify_matrix() -> None:
    print(f"--> Verifying authoritative projections & free-* matrix ({len(FREE_PAGES_CONFIG)} slices)...")
    errors: list[str] = []

    og_path = DIST / "og-image.png"
    if not og_path.is_file() or not og_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
        errors.append("Missing or invalid dist/og-image.png")

    sitemap = (DIST / "sitemap.xml").read_text()
    llmstxt = (DIST / "llms.txt").read_text()
    llms_full = (DIST / "llms-full.txt").read_text()

    if len(llmstxt.encode("utf-8")) > 25600:
        errors.append(f"dist/llms.txt exceeds 25KB budget ({len(llmstxt.encode('utf-8'))} bytes)")
    if "/llms-full.txt" not in llmstxt or not llms_full.strip():
        errors.append("dist/llms-full.txt missing or not linked from llms.txt")

    pdata = json.loads((DIST / "data" / "providers.json").read_text())
    sdata = json.loads((DIST / "data" / "schema.json").read_text())
    schema_ft = sdata["properties"]["providers"]["items"]["properties"]["free_type"]["enum"]
    if list(schema_ft) != list(CANONICAL_FREE_TYPES):
        errors.append(f"schema.json free_type enum drift: {schema_ft}")

    active_provs = {}
    for p in pdata.get("providers", []):
        if p.get("free_type") not in CANONICAL_FREE_TYPES:
            errors.append(f"{p['name']}: non-canonical free_type {p.get('free_type')!r}")
        if p.get("provider_kind") not in PROVIDER_KINDS:
            errors.append(f"{p['name']}: invalid provider_kind {p.get('provider_kind')!r}")
        if not isinstance(p.get("card_required"), bool):
            errors.append(f"{p['name']}: card_required missing/non-bool")
        if p.get("status") not in PROVIDER_STATUSES:
            errors.append(f"{p['name']}: invalid status {p.get('status')!r}")
        if not set(p.get("capabilities") or []).issubset(SANDBOX_CAPABILITIES):
            errors.append(f"{p['name']}: invalid capabilities {p.get('capabilities')}")
        if not set(p.get("agent_primitives") or []).issubset(AGENT_PRIMITIVES):
            errors.append(f"{p['name']}: invalid agent_primitives {p.get('agent_primitives')}")
        for s in p.get("sandboxes", []):
            if s.get("isolation") not in ISOLATION_TYPES:
                errors.append(f"{p['name']}/{s.get('name')}: invalid isolation {s.get('isolation')!r}")
        if not p.get("dead") and p.get("status") != "deprecated":
            active_provs[p["name"]] = p

    v1_sb = json.loads((DIST / "v1" / "sandboxes").read_text())
    for entry in v1_sb.get("data", []):
        ft = entry.get("free_tier", {})
        if ft.get("status") == "deprecated":
            errors.append(f"/v1/sandboxes entry {entry.get('id')!r} belongs to deprecated provider")
        if ft.get("provider") not in active_provs:
            errors.append(f"/v1/sandboxes entry {entry.get('id')!r} references inactive/unknown provider")

    exec_guidance = json.loads((DIST / "v1" / "execute").read_text())
    for qp in exec_guidance.get("quick_connect_providers", []):
        if qp.get("provider") not in active_provs or qp.get("card_required") is not False:
            errors.append(f"/v1/execute invalid quick_connect_provider: {qp.get('provider')}")

    skill_md = (DIST / "skill.md").read_text()
    if skill_md != (DIST / "skills" / "free-sandboxes" / "SKILL.md").read_text():
        errors.append("dist/skill.md and dist/skills/free-sandboxes/SKILL.md diverged")

    titles: set[str] = set()
    summary: list[tuple[str, int, int]] = []
    for s, cfg in sorted(FREE_PAGES_CONFIG.items()):
        html_path = DIST / s / "index.html"
        md_path = DIST / s / "index.md"
        if not html_path.exists() or not md_path.exists():
            errors.append(f"Missing {s}/index.html or index.md")
            continue
        html_content = html_path.read_text()
        md_content = md_path.read_text()

        m_title = re.search(r"<title>(.*?)</title>", html_content)
        if not m_title:
            errors.append(f"{s}: missing <title>")
        else:
            t = m_title.group(1)
            if len(t) > 75:
                errors.append(f"{s}: title too long ({len(t)} > 75)")
            if t in titles:
                errors.append(f"{s}: duplicate title '{t}'")
            titles.add(t)

        if f'<link rel="canonical" href="{WEBSITE}/{s}/">' not in html_content:
            errors.append(f"{s}: canonical link missing")
        if f'<link rel="alternate" type="text/markdown" href="{WEBSITE}/{s}/index.md">' not in html_content:
            errors.append(f"{s}: markdown alternate missing")
        if f'<meta property="og:image" content="{WEBSITE}/og-image.png">' not in html_content:
            errors.append(f"{s}: og:image missing")
        if '<meta name="twitter:card" content="summary_large_image">' not in html_content:
            errors.append(f"{s}: twitter:card missing")

        m_tbody = re.search(r"<tbody>(.*?)</tbody>", html_content, re.DOTALL)
        row_count = m_tbody.group(1).count("<tr>") if m_tbody else 0
        if row_count == 0:
            errors.append(f"{s}: 0 verified sandbox rows in table")

        page_url = f"{WEBSITE}/{s}/"
        if page_url not in sitemap or page_url not in llmstxt:
            errors.append(f"{s}: missing from sitemap.xml or llms.txt")
        if not md_content.startswith(f"# {cfg['h1']}"):
            errors.append(f"{s}: index.md missing matching H1")

        errors.extend(_collect_broken_links(html_content, s))
        summary.append((s, row_count, len(m_title.group(1)) if m_title else 0))

    index_html = (DIST / "index.html").read_text()
    if f'name="data-version" content="{DATA_VERSION}"' not in index_html:
        errors.append("Homepage data-version missing")
    if f'<meta property="og:image" content="{WEBSITE}/og-image.png">' not in index_html:
        errors.append("Homepage og:image missing")
    if 'application/ld+json' not in index_html or '"@type": "Dataset"' not in index_html:
        errors.append("Homepage Dataset JSON-LD missing")
    if 'id="full-catalog"' not in index_html:
        errors.append("Homepage full catalog matrix missing")
    if index_html.count('href="/providers/') < len(ROWS) * 2:
        errors.append("Homepage matrix or footer provider links incomplete")
    if not (DIST / "BingSiteAuth.xml").is_file():
        errors.append("Missing dist/BingSiteAuth.xml")
    if not (DIST / "google1d4627a9fe998e53.html").is_file():
        errors.append("Missing dist/google1d4627a9fe998e53.html")
    errors.extend(_collect_broken_links(index_html, "index.html"))

    news_html = (DIST / "newsletter" / "index.html").read_text()
    if not (DIST / "newsletter" / "index.md").is_file():
        errors.append("Missing dist/newsletter/index.md")
    errors.extend(_collect_broken_links(news_html, "newsletter/index.html"))

    for p in ROWS:
        ps = slug(p["name"])
        if not (DIST / "data" / f"{ps}.json").is_file():
            errors.append(f"Missing dist/data/{ps}.json")
        p_html = (DIST / "providers" / ps / "index.html").read_text()
        if f'<meta property="og:image" content="{WEBSITE}/og-image.png">' not in p_html:
            errors.append(f"providers/{ps}: missing og:image")
        if 'application/ld+json' not in p_html or '"@type": "FAQPage"' not in p_html:
            errors.append(f"providers/{ps}: missing FAQPage JSON-LD")
        errors.extend(_collect_broken_links(p_html, f"providers/{ps}"))

    print(f"\n{'SLUG':<32} {'RUNTIMES':<12} {'TITLE LEN':<10}")
    print("-" * 56)
    for s, count, tlen in summary:
        print(f"{s:<32} {count:<12} {tlen:<10}")
    print("-" * 56)

    if errors:
        print(f"\nFAILED: {len(errors)} error(s) detected:")
        for err in errors:
            print(f"  - {err}")
        sys.exit(1)

    print(f"\nSUCCESS: All {len(FREE_PAGES_CONFIG)} slices & {len(ROWS)} providers verified with zero errors!")


if __name__ == "__main__":
    verify_matrix()
