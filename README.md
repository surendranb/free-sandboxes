# Free Sandboxes

> Free hosted cloud sandboxes you can build and run agents with: grab an API key or CLI login and spin up microVMs, containers, GPUs, or headless browsers for $0. Self-hosted runtimes and pay-from-minute-one sandboxes are excluded.

Verified `2026-12-14` · `18` active providers · `25` active runtimes.

| Provider | Free type | Capabilities | Isolation | Headline allowance | Max session | Concurrency | Card? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [Freestyle](https://www.freestyle.sh/pricing) | Monthly free | compute, persistent_fs, checkpoints | KVM | 200 vCPU-hrs, 400 GiB memory-hrs, 60,000 GiB storage-hrs, 50 GB data transfer per month | Unlimited (persistent) | 10 concurrent VMs | No card |
| [Modal Sandboxes](https://modal.com/pricing) | Monthly free | compute, gpu, persistent_fs, checkpoints | gVisor | $30/month recurring compute credit | 24 hours | Not published | Card required |
| [Upstash Box](https://upstash.com/pricing) | Monthly free | compute, browser, persistent_fs | Unknown | 5 CPU hours per month | Not published | 10 concurrent | No card |
| [Tensorlake](https://www.tensorlake.ai/pricing) | Monthly free | compute, persistent_fs, checkpoints | Firecracker | 1 concurrent sandbox, 2-hour max session | 2 hours | 1 | No card |
| [Vercel Sandbox](https://vercel.com/pricing) | Monthly free | compute, persistent_fs, checkpoints | Firecracker | 5 hours/mo Active CPU, 420 GB-hrs/mo Provisioned Memory, 5,000 creations/mo, 20 GB/mo Data Transfer | 45 minutes | 10 | No card |
| [Railway Sandboxes](https://railway.com/pricing) | Monthly free | compute, persistent_fs, checkpoints | VM | $5 monthly credit | Up to 5 min idle timeout | 10 running sandboxes per environment | No card |
| [Google Cloud Run](https://cloud.google.com/run/pricing) | Monthly free | compute | gVisor | 180,000 vCPU-sec + 360,000 GiB-sec + 2M requests/mo | Not published | Not published | Card required |
| [Koyeb](https://www.koyeb.com/pricing) | Monthly free | compute | VM | 1 Free Eco VM ($0/hr, scale-to-zero) | Not published | 1 | Card required |
| [Daytona](https://www.daytona.io/pricing) | Trial credits | compute, gpu, persistent_fs, checkpoints | Container | $200 in free compute | Not published | Not published | No card |
| [Blaxel](https://blaxel.ai/pricing) | Trial credits | compute, persistent_fs, checkpoints | Firecracker | Up to $200 in free trial credits | Multiple days | 10 concurrent (Tier 0) | No card |
| [E2B](https://e2b.dev/pricing) | Trial credits | compute, persistent_fs, checkpoints | Firecracker | $100 one-time credit | 1 hour | 10 concurrent | No card |
| [Namespace](https://namespace.so/pricing) | Monthly free | compute, macos, persistent_fs | VM | Pay-as-you-go developer tier | 3 hours | 32 vCPU Linux, 12 vCPU macOS | No card |
| [Fly.io Sprites](https://sprites.dev) | Monthly free | compute, persistent_fs, checkpoints | Firecracker | $1 trial credit / $5 usage per month | Not published | Not published | No card |
| [Steel](https://steel.dev/pricing) | Trial credits | compute, browser, persistent_fs | Managed Browser | $30 one-time credits | 15 minutes | 10 | No card |
| [Browserbase](https://www.browserbase.com/pricing) | Monthly free | compute, browser | Managed Browser | 1 browser hour | 15 minutes | 3 concurrent | No card |
| [Anchor Browser](https://anchorbrowser.io/pricing) | Monthly free | compute, browser | VM | 5 credits/month | Not published | Up to 5 | No card |
| [Browserless](https://www.browserless.io/pricing) | Monthly free | browser | Managed Browser | 1,000 units/mo | 2 min | 2 concurrent | No card |
| [Kernel](https://www.onkernel.com/pricing) | Monthly free | compute, browser, persistent_fs, checkpoints | VM | $5 credit/mo | 72h (259200 seconds) | 5 concurrent | No card |

## Agent Endpoints
- `https://freesandboxes.dev/v1/sandboxes` — Machine JSON list of active runtimes
- `https://freesandboxes.dev/data/providers.json` — Raw verified catalog
- `https://freesandboxes.dev/llms.txt` & `https://freesandboxes.dev/llms-full.txt` — LLM index & full corpus
- `https://freesandboxes.dev/skill.md` — Agent skill

## Local Build & Verification
```bash
python3 build.py && python3 scripts/verify_matrix.py && python3 -m unittest discover -s tests
```
