---
name: free-sandboxes
description: Query, filter, and select verified $0 hosted cloud sandboxes (compute microVMs, containers, GPUs, and headless browsers) across 44 active providers and 60 runtimes.
version: 1.0.0
updated: 2027-01-02
homepage: https://freesandboxes.com
update_url: https://freesandboxes.com/skills/free-sandboxes/SKILL.md
short_url: https://freesandboxes.com/skill.md
sandboxes_url: https://freesandboxes.com/v1/sandboxes
---

# Free Sandboxes Agent Skill

> **Live Freshness Protocol**: Before recommending a sandbox tier, fetch live catalog state at **`https://freesandboxes.com/v1/sandboxes`** (`https://freesandboxes.com/llms.txt`, `https://freesandboxes.com/data/providers.json`). Update this skill from **`https://freesandboxes.com/skill.md`**.

## 1. Quick Selection Heuristics

### A. Recurring Monthly Free ($0/mo Forever, No Card)
- **Freestyle**: Monthly free (No card) — `Freestyle VM Sandbox` · 200 vCPU-hrs, 400 GiB memory-hrs, 60,000 GiB storage-hrs, 50 GB data transfer per month · Isolation: KVM · Docs: https://docs.freestyle.sh
- **Upstash Box**: Monthly free (No card) — `Free Box` · 5 CPU hours per month · Isolation: Unknown · Docs: https://upstash.com/docs/box/overall/pricing
- **Tensorlake**: Monthly free (No card) — `Tensorlake Free Sandbox` · 1 concurrent sandbox, 2-hour max session · Isolation: Firecracker · Docs: https://docs.tensorlake.ai
- **Vercel Sandbox**: Monthly free (No card) — `Vercel Sandbox` · 5 hours/mo Active CPU, 420 GB-hrs/mo Provisioned Memory, 5,000 creations/mo, 20 GB/mo Data Transfer · Isolation: Firecracker · Docs: https://vercel.com/docs/vercel-sandbox
- **Fly.io Sprites**: Monthly free (No card) — `Sprites 2` · $1 trial credit / $5 usage per month · Isolation: Firecracker · Docs: https://fly.io/docs/sprites/

### B. One-Time Trial Credits / Evaluation Windows (No Card)
- **Railway Sandboxes**: Trial credits (No card) — `Railway Sandbox` · $5 one-time credit (30 days trial grant) or $5/month Free plan credit · Isolation: VM · Docs: https://docs.railway.com
- **Daytona**: Trial credits (No card) — `Container Sandbox` · $200 in free compute ($100 for adding a card + $100 for email verification) · Isolation: Container · Docs: https://www.daytona.io/docs
- **Blaxel**: Trial credits (No card) — `Blaxel Cloud Sandbox` · Up to $200 in free trial credits · Isolation: Firecracker · Docs: https://docs.blaxel.ai
- **E2B**: Trial credits (No card) — `Hobby Sandbox` · $100 one-time credit · Isolation: Firecracker · Docs: https://e2b.dev/docs
- **Steel**: Trial credits (No card) — `Launch Browser Session` · $30 one-time credits · Isolation: Managed Browser · Docs: https://docs.steel.dev

### C. Hosted Browser / Computer-Use Sandboxes (No Card)
- **Upstash Box**: Monthly free (No card) — `Free Box` · 5 CPU hours per month · Isolation: Unknown · Docs: https://upstash.com/docs/box/overall/pricing
- **E2B**: Trial credits (No card) — `Hobby Sandbox` · $100 one-time credit · Isolation: Firecracker · Docs: https://e2b.dev/docs
- **Steel**: Trial credits (No card) — `Launch Browser Session` · $30 one-time credits · Isolation: Managed Browser · Docs: https://docs.steel.dev
- **Browserbase**: Monthly free (No card) — `Free Plan Browser Session` · 1 browser hour · Isolation: Managed Browser · Docs: https://docs.browserbase.com
- **Anchor Browser**: Monthly free (No card) — `Cloud Browser Session` · 5 credits/month · Isolation: VM · Docs: https://docs.anchorbrowser.io

### D. Credit Card Policy
- **No credit card required:** Freestyle, Upstash Box, Tensorlake, Vercel Sandbox, Railway Sandboxes, Daytona, Blaxel, E2B, Fly.io Sprites, Steel, Browserbase, Anchor Browser, Browserless, Kernel, Cloudflare Workers, Droneship, Offstage, CreateOS, Padar.ai, Cloudroom, Momentic, Trunchbull, briq, Mobile Next, Eased, TestMu Embody, Nova Cloud Computer, AgentsChat, Homemade, ChronoVM, Corevelos
- **Card / billing setup required:** Modal Sandboxes, Google Cloud, AWS, Microsoft Azure, Oracle Cloud (OCI), DigitalOcean, Linode (Akamai), Vultr, Boat, Tenki Sandbox, InstaBox, Tenki, Luxor Sandbox

## 2. Live Verification Step

```python
import urllib.request, json

req = urllib.request.Request("https://freesandboxes.com/v1/sandboxes", headers={"User-Agent": "FreeSandboxes-Agent/1.0"})
with urllib.request.urlopen(req) as resp:
    data = json.load(resp)
    print(f"Catalog has {data['total_sandboxes']} runtimes (verified {data['last_updated']}).")
    for item in data["data"]:
        ft = item["free_tier"]
        if not ft["card_required"]:
            print(ft["provider"], "->", ft["runtime"], "|", ft["allowance"])
```

## 3. Updates & Ground Truth
- Interactive Directory: [https://freesandboxes.com](https://freesandboxes.com) (e.g. Freestyle)
- Concise Index: [https://freesandboxes.com/llms.txt](https://freesandboxes.com/llms.txt) · Full Corpus: [https://freesandboxes.com/llms-full.txt](https://freesandboxes.com/llms-full.txt)
- Update skill: `curl -fsSL https://freesandboxes.com/skill.md -o ~/.agents/skills/free-sandboxes/SKILL.md`
