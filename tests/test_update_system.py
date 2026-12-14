"""Unit tests for FreeSandboxes schema, verification Write Gate, resilience guards, and build contracts."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from core.catalog_schema import (
    CANONICAL_FREE_TYPES,
    enrich_catalog_types,
    infer_card_required,
    infer_sandbox_capabilities,
    normalize_free_type,
    normalize_isolation,
    parse_concurrency_cap,
    parse_duration_minutes,
)
from core.intake import fetch_markdown_only, make_observation
from core.verifier import apply_write_gate, verify_provider


class TestCatalogSchema(unittest.TestCase):
    def test_normalize_free_type_aliases(self):
        self.assertEqual(normalize_free_type("$0/mo forever"), "Monthly free")
        self.assertEqual(normalize_free_type("One-time trial credits"), "Trial credits")
        self.assertEqual(normalize_free_type("30-day window trial"), "Time-limited trial")
        self.assertEqual(normalize_free_type("Promo free"), "Promo free (limited time)")

    def test_duration_and_concurrency_parsing(self):
        self.assertEqual(parse_duration_minutes("45m"), 45)
        self.assertEqual(parse_duration_minutes("2 hours"), 120)
        self.assertEqual(parse_duration_minutes("1 day"), 1440)
        self.assertIsNone(parse_duration_minutes("Not published"))
        self.assertEqual(parse_concurrency_cap("10 concurrent KVM VMs"), 10)
        self.assertEqual(parse_concurrency_cap("100 containers (10 GPU)"), 100)
        self.assertIsNone(parse_concurrency_cap("Unlimited"))

    def test_infer_card_required_respects_negatives(self):
        p_no = {"notes": "No credit card required for Hobby tier.", "sandboxes": [{"cost": "$0"}]}
        p_yes = {"notes": "Requires credit card pre-auth hold.", "sandboxes": [{"cost": "$0"}]}
        self.assertFalse(infer_card_required(p_no, prefer_existing=False))
        self.assertTrue(infer_card_required(p_yes, prefer_existing=False))

    def test_capabilities_non_exclusive(self):
        caps = infer_sandbox_capabilities(
            {"name": "Hybrid Sandbox", "notes": "Firecracker microVM + Playwright browser"},
            {"name": "Cloud Agent Box", "isolation": "Firecracker", "gpu": "T4 available", "idle_behavior": "memory freeze standby"},
        )
        self.assertIn("compute", caps)
        self.assertIn("browser", caps)
        self.assertIn("gpu", caps)
        self.assertIn("checkpoints", caps)
        self.assertIn("persistent_fs", caps)


class TestVerificationResilience(unittest.TestCase):
    def test_html_rejected_in_fetch_markdown_only(self):
        with patch("core.intake._http_get_text", return_value=(200, "text/html; charset=utf-8", "<html><body>Pricing</body></html>")):
            ok, status, body = fetch_markdown_only("https://example.com/pricing")
            self.assertFalse(ok)
            self.assertEqual(status, 200)
            self.assertEqual(body, "")

    def test_model_failure_blocks_chrome_escalation(self):
        prov = {"name": "TestSandbox", "url": "https://example.com", "sandboxes": [{"name": "VM", "allowance": "$0", "capabilities": ["compute"], "isolation": "KVM"}]}
        md_obs = make_observation("web", "TestSandbox", True, docs_text="# Pricing\nFree tier: $0/mo", agent_meta={"acquisition_mode": "llms_md"})
        with patch("core.verifier.acquire_observation", return_value=md_obs), \
             patch("core.verifier.call_with_self_correction", return_value={"status": "inconclusive", "is_free_active": None, "sandboxes": [], "_model_failed": True, "summary": "429"}), \
             patch("core.verifier.fetch_web_route_antigravity") as mock_chrome:
            res = verify_provider(prov, key="fake-key", apply_updates=False)
            mock_chrome.assert_not_called()
            self.assertEqual(res["status"], "inconclusive")

    def test_multi_run_deprecation_corroboration_and_write_gate(self):
        prov = {
            "name": "TestSandbox",
            "url": "https://example.com",
            "free_type": "Monthly free",
            "card_required": False,
            "status": "active",
            "failure_streak": 0,
            "sandboxes": [{"name": "Box", "cost": "$0", "allowance": "10 hrs/mo", "capabilities": ["compute"], "isolation": "Firecracker"}],
        }
        obs = make_observation("web", "TestSandbox", True, docs_text="Now paid only")
        verdict = {"status": "deprecated", "is_free_active": False, "sandboxes": [], "summary": "Requires $20/mo plan"}

        g1 = apply_write_gate(prov, obs, verdict, today="2026-12-14", apply_updates=True)
        self.assertTrue(g1["review_required"])
        self.assertEqual(prov["status"], "deprecated_pending")
        self.assertEqual(prov["failure_streak"], 1)
        self.assertFalse(prov.get("dead"))
        self.assertEqual(len(prov["sandboxes"]), 1)

        g2 = apply_write_gate(prov, obs, verdict, today="2026-12-15", apply_updates=True)
        self.assertTrue(g2["review_required"])
        self.assertEqual(prov["status"], "deprecated")
        self.assertEqual(prov["failure_streak"], 2)
        self.assertTrue(prov["dead"])

    def test_write_gate_blocks_catastrophic_shrink(self):
        prov = {
            "name": "ShrinkTest",
            "url": "https://example.com",
            "sandboxes": [
                {"name": "Linux VM", "allowance": "10h", "capabilities": ["compute"], "isolation": "KVM"},
                {"name": "GPU VM", "allowance": "2h", "capabilities": ["compute", "gpu"], "isolation": "KVM"},
                {"name": "Browser", "allowance": "5h", "capabilities": ["browser"], "isolation": "Managed Browser"},
                {"name": "macOS", "allowance": "1h", "capabilities": ["compute", "macos"], "isolation": "VM"},
            ],
        }
        obs = make_observation("web", "ShrinkTest", True, docs_text="partial")
        verdict = {
            "status": "changed",
            "is_free_active": True,
            "sandboxes": [{"name": "Linux VM", "cost": "$0", "allowance": "10h", "capabilities": ["compute"], "isolation": "KVM"}],
            "summary": "Only saw 1",
        }
        g = apply_write_gate(prov, obs, verdict, today="2026-12-14", apply_updates=True)
        self.assertTrue(g["review_required"])
        self.assertFalse(g["write_applied"])
        self.assertEqual(len(prov["sandboxes"]), 4)


if __name__ == "__main__":
    unittest.main()
