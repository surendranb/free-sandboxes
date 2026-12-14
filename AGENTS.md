# FreeSandboxes.dev — Agent Operating Rules

## Core Directive: Real-World Ground Truth Verification

1. **Three-Route Verification Priority**:
   - **Route 1 (Open Feeds)**: Prefer provider-published structured JSON/OpenAPI/pricing feeds where available.
   - **Route 2 (APIs & Machine Docs)**: Use live REST APIs and agent-native Markdown endpoints (`/llms.txt`, `/llms-full.txt`, `*.md` mirrors, `Accept: text/markdown`) navigated and reasoned over dynamically (`gemini-3.5-flash-lite` cascade).
   - **Route 3 (Antigravity Cloud Client)**: Whenever a provider lacks valid machine-readable feeds/Markdown docs—or those docs are `inconclusive` (never on Gemini API failures)—verification escalates to `antigravity-preview-09-2026` driving real Chrome via the Interactions API.

2. **Never Degrade to HTML Scrapers**:
   Do not scrape raw HTML websites (`urllib`, `requests`, `curl`) or parse HTML tags with regex to verify `web` provider offerings. Only accept genuine machine-readable JSON/Markdown/RSS feeds or real Chrome execution via Antigravity Cloud Client.

3. **Ground Truth Over Assumptions**:
   Never catalog a sandbox tier or provider from parametric memory or unverified claims. Every catalog entry must trace to an empirical verification event (live feed/API probe, official `.md`/`llms.txt` doc verification, or Antigravity browser agent audit).

4. **Capabilities Are Attributes, Not Exclusions**:
   Track `capabilities` (`compute`, `browser`, `gpu`, `persistent_fs`, `macos`) as structured capabilities per provider and sandbox runtime. Exclude paid-gate tiers that charge from minute one or require a paid subscription to unlock sandboxes.

5. **Surface Completeness**:
   Every programmatic `/free-*-sandboxes/` page must maintain >= 1 verified sandbox runtime. Rebuild `dist/` cleanly with `build.py` and pass `scripts/verify_matrix.py` + `tests/test_update_system.py` before opening a PR.

6. **Deployment Invariants**:
   - Work in dedicated Git feature branches; never commit directly to `main`.
   - Zero hardcoded prose or model lists in `functions/[[path]].js`—serve build-generated artifacts from `dist/`.
