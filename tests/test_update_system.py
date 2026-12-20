"""Unit tests for FreeSandboxes 3-stage schema, Decisions API, evaluation Write Gate, and build contracts."""

from __future__ import annotations

import os
# These tests mock the network: lift the API budgets so they do not wait on real minutes.
os.environ.setdefault("ENGINE_LIMITS", '{"text": {"rpm": 100000, "tpm": 1000000000, "rpd": 1000000}, "decision": {"rpm": 100000, "tpm": 1000000000, "rpd": 1000000}, "agent": {"rpm": 100000, "tpm": 1000000000, "rpd": 1000000}}')

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core.catalog_schema import (
    enrich_catalog_types,
    infer_agent_primitives,
    infer_card_required,
    infer_sandbox_capabilities,
    normalize_free_type,
    normalize_provider_kind,
    parse_concurrency_cap,
    parse_duration_minutes,
)
from core.decision import parse_choice_top, parse_noul_prob
from core.discover import discover_candidates
from core.evaluate import apply_write_gate, evaluate_all, evaluate_entity
from core.intake import fetch_markdown_only, make_observation


class TestCatalogSchema(unittest.TestCase):
    def test_normalize_free_type_aliases(self):
        self.assertEqual(normalize_free_type("$0/mo forever"), "Monthly free")
        self.assertEqual(normalize_free_type("Always Free"), "Monthly free")
        self.assertEqual(normalize_free_type("One-time trial credits"), "Trial credits")
        self.assertEqual(normalize_free_type("30-day window trial"), "Time-limited trial")

    def test_normalize_provider_kind(self):
        self.assertEqual(normalize_provider_kind("", "Google Cloud"), "hyperscaler")
        self.assertEqual(normalize_provider_kind("", "AWS"), "hyperscaler")
        self.assertEqual(normalize_provider_kind("", "Microsoft Azure"), "hyperscaler")
        self.assertEqual(normalize_provider_kind("", "Cloudflare Workers"), "hyperscaler")
        self.assertEqual(normalize_provider_kind("", "Oracle Cloud (OCI)"), "hyperscaler")
        self.assertEqual(normalize_provider_kind("", "DigitalOcean"), "cloud_vps")
        self.assertEqual(normalize_provider_kind("", "Linode (Akamai)"), "cloud_vps")
        self.assertEqual(normalize_provider_kind("", "E2B"), "turnkey_sandbox")

    def test_duration_and_concurrency_parsing(self):
        self.assertEqual(parse_duration_minutes("45m"), 45)
        self.assertEqual(parse_duration_minutes("2 hours"), 120)
        self.assertEqual(parse_duration_minutes("1 day"), 1440)
        self.assertIsNone(parse_duration_minutes("Not published"))
        self.assertEqual(parse_concurrency_cap("10 concurrent KVM VMs"), 10)
        self.assertIsNone(parse_concurrency_cap("Unlimited"))

    def test_infer_card_required_respects_negatives(self):
        p_no = {"notes": "No credit card required for Hobby tier.", "sandboxes": [{"cost": "$0"}]}
        p_yes = {"notes": "Requires credit card pre-auth hold.", "sandboxes": [{"cost": "$0"}]}
        self.assertFalse(infer_card_required(p_no, prefer_existing=False))
        self.assertTrue(infer_card_required(p_yes, prefer_existing=False))

    def test_capabilities_and_primitives_non_exclusive(self):
        caps = infer_sandbox_capabilities(
            {"name": "Hybrid Sandbox", "notes": "Firecracker microVM + Playwright browser"},
            {"name": "Cloud Agent Box", "isolation": "Firecracker", "gpu": "T4 available", "idle_behavior": "memory freeze standby"},
        )
        self.assertIn("compute", caps)
        self.assertIn("browser", caps)
        self.assertIn("gpu", caps)
        self.assertIn("checkpoints", caps)
        prims = infer_agent_primitives({"name": "Anchor", "notes": "Hosted MCP server", "capabilities": ["compute", "browser"]})
        self.assertIn("code_exec", prims)
        self.assertIn("browser_cdp", prims)
        self.assertIn("mcp_server", prims)


class TestDecisionAndPipeline(unittest.TestCase):
    def test_decision_parsers(self):
        resp = {
            "answers": {
                "is_free": {"noul": 0.91, "confidence": 0.91},
                "free_type": {"choice": "Monthly free", "probabilities": {"Monthly free": 0.88}},
            }
        }
        self.assertAlmostEqual(parse_noul_prob(resp, "is_free"), 0.91)
        self.assertEqual(parse_choice_top(resp, "free_type")[0], "Monthly free")

    def test_html_rejected_in_fetch_markdown_only(self):
        with patch("core.intake._http_get_text", return_value=(200, "text/html; charset=utf-8", "<html><body>Pricing</body></html>")):
            ok, status, body = fetch_markdown_only("https://example.com/pricing")
            self.assertFalse(ok)
            self.assertEqual(status, 200)
            self.assertEqual(body, "")

    def test_unchanged_hash_skips_llm_calls(self):
        obs = make_observation("web", "E2B", True, docs_text="# E2B Free $100", agent_meta={"acquisition_mode": "llms_md"})
        prov = {
            "name": "E2B",
            "url": "https://e2b.dev/pricing",
            "status": "active",
            "docs_sha256": obs["docs_sha256"],
            "sandboxes": [{"name": "Hobby", "allowance": "$100", "capabilities": ["compute"], "isolation": "Firecracker"}],
        }
        with patch("core.evaluate.acquire_observation", return_value=obs), \
             patch("core.evaluate.run_decision_gate") as mock_dec, \
             patch("core.evaluate.call_with_self_correction") as mock_llm:
            res = evaluate_entity(prov, key="k", apply_updates=True, today="2026-12-14")
            mock_dec.assert_not_called()
            mock_llm.assert_not_called()
            self.assertEqual(res["acquisition_mode"], "llms_md:hash_match")

    def test_decision_uncertainty_triggers_chrome_escalation(self):
        prov = {"name": "AmbiguousCloud", "url": "https://example.com/pricing", "sandboxes": []}
        md_obs = make_observation("web", "AmbiguousCloud", True, docs_text="SDK overview only", agent_meta={"acquisition_mode": "llms_md"})
        chrome_obs = make_observation("web", "AmbiguousCloud", True, docs_text="Free tier: $50/mo credits", agent_meta={"acquisition_mode": "antigravity_chrome"})
        dec_uncertain = {"available": True, "p_pricing": 0.30, "p_cloud": 0.90, "p_free": 0.50, "p_card": 0.10}
        dec_clear = {"available": True, "p_pricing": 0.95, "p_cloud": 0.95, "p_free": 0.92, "p_card": 0.10}
        verdict = {
            "status": "changed",
            "is_free_active": True,
            "payment_method_required": False,
            "free_type": "Monthly free",
            "provider_kind": "turnkey_sandbox",
            "sandboxes": [{"name": "Box", "cost": "$0", "allowance": "$50/mo", "capabilities": ["compute"], "isolation": "KVM"}],
            "summary": "Verified via Chrome.",
        }
        with patch("core.evaluate.acquire_observation", return_value=md_obs), \
             patch("core.evaluate.run_decision_gate", side_effect=[dec_uncertain, dec_clear]), \
             patch("core.evaluate.fetch_web_route_antigravity", return_value=chrome_obs) as mock_chrome, \
             patch("core.evaluate.call_with_self_correction", return_value=verdict):
            res = evaluate_entity(prov, key="fake-key", apply_updates=True, is_new_candidate=True)
            mock_chrome.assert_called_once()
            self.assertEqual(res["acquisition_mode"], "llms_then_chrome")
            self.assertTrue(res["write_applied"])

    def test_model_failure_blocks_chrome_escalation(self):
        prov = {"name": "TestSandbox", "url": "https://example.com", "sandboxes": [{"name": "VM", "allowance": "$0", "capabilities": ["compute"], "isolation": "KVM"}]}
        md_obs = make_observation("web", "TestSandbox", True, docs_text="# Pricing\nFree tier: $0/mo", agent_meta={"acquisition_mode": "llms_md"})
        with patch("core.evaluate.acquire_observation", return_value=md_obs), \
             patch("core.evaluate.run_decision_gate", return_value={"available": False}), \
             patch("core.evaluate.call_with_self_correction", return_value={"status": "inconclusive", "is_free_active": None, "sandboxes": [], "_model_failed": True, "summary": "429"}), \
             patch("core.evaluate.fetch_web_route_antigravity") as mock_chrome:
            res = evaluate_entity(prov, key="fake-key", apply_updates=False)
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

        g2 = apply_write_gate(prov, obs, verdict, today="2026-12-15", apply_updates=True)
        self.assertEqual(prov["status"], "deprecated")
        self.assertEqual(prov["failure_streak"], 2)
        self.assertTrue(prov["dead"])

    def test_discover_deduplicates_providers(self):
        with tempfile.TemporaryDirectory() as tmp:
            cpath = Path(tmp) / "candidates.json"
            cpath.write_text("[]")
            hits = [
                {"name": "E2B", "url": "https://e2b.dev", "title": "dup", "source": "hn_algolia"},
                {"name": "NewBox", "url": "https://newbox.dev", "title": "NewBox cloud sandbox", "source": "llms_cross_link"},
            ]
            with patch("core.discover._collect_raw_hits", return_value=hits):
                added = discover_candidates({"providers": [{"name": "E2B", "url": "https://e2b.dev"}]}, apply_updates=True, key=None, candidates_path=cpath)
                self.assertEqual(len(added), 1)
                self.assertEqual(added[0]["name"], "NewBox")
                saved = json.loads(cpath.read_text())
                self.assertEqual(len(saved), 1)

    def test_candidate_promotion_in_evaluate_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            cpath = Path(tmp) / "candidates.json"
            cpath.write_text(json.dumps([{"name": "NewAgentBox", "url": "https://newagentbox.dev", "status": "pending"}]))
            catalog = {"providers": []}
            obs = make_observation("web", "NewAgentBox", True, docs_text="Free $10/mo credits", agent_meta={"acquisition_mode": "llms_md"})
            verdict = {
                "status": "changed",
                "is_free_active": True,
                "payment_method_required": False,
                "free_type": "Monthly free",
                "provider_kind": "turnkey_sandbox",
                "sandboxes": [{"name": "Default Box", "cost": "$0", "allowance": "$10/mo", "capabilities": ["compute"], "isolation": "Firecracker"}],
                "summary": "Verified $10/mo free tier.",
            }
            with patch("core.evaluate.acquire_observation", return_value=obs), \
                 patch("core.evaluate.run_decision_gate", return_value={"available": False}), \
                 patch("core.evaluate.call_with_self_correction", return_value=verdict):
                _, promoted = evaluate_all(catalog, apply_updates=True, candidates_path=cpath)
                self.assertEqual(len(promoted), 1)
                self.assertEqual(len(catalog["providers"]), 1)
                self.assertEqual(json.loads(cpath.read_text())[0]["status"], "promoted")


if __name__ == "__main__":
    unittest.main()
