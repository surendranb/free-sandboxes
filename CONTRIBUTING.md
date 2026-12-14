# Contributing to FreeSandboxes.dev

FreeSandboxes.dev is an open, machine-verified directory of `$0` hosted cloud sandboxes (compute microVMs, containers, GPU sandboxes, and headless browser/computer-use sandboxes) that agents and developers can call with an API key or CLI login—no local setup or paid subscription required.

## Rules

1. **Hosted cloud endpoints only**: Exclude self-hosted runtimes (Docker, local Firecracker, local Playwright).
2. **Real `$0` access**: Exclude tiers that bill from minute one or require a paid base plan to unlock sandboxes.
3. **Verify before committing**: Every provider change must pass the 3-route verifier (`python3 -m core.runner --verify --provider "<Name>"`), `python3 build.py`, `python3 scripts/verify_matrix.py`, and `python3 -m unittest discover -s tests`.
4. **Canonical schema**: `core/catalog_schema.py` and `data/providers.json` are the single source of truth; never hand-edit generated files in `dist/`.
