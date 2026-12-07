#!/usr/bin/env python3
"""Tests for the free-tool fallback chains.

The failure mode this guards: a provider gets called "wired" because it is free
or because the owner listed it. Here, wiring means an adapter file exists.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import unittest
from unittest import mock
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "free_tool_fallback_chains", REPO_ROOT / "scripts" / "free_tool_fallback_chains.py")
chains_mod = importlib.util.module_from_spec(SPEC)
sys.modules["free_tool_fallback_chains"] = chains_mod
SPEC.loader.exec_module(chains_mod)


class FallbackChainTests(unittest.TestCase):
    def setUp(self) -> None:
        self.doc = chains_mod.build()

    def test_every_declared_chain_has_at_least_one_live_hop(self):
        for chain in self.doc["chains"]:
            self.assertIsNotNone(chain["live"], chain["chain"])

    def test_a_hop_is_missing_when_its_adapter_does_not_exist(self):
        fake = {"id": "x", "label": "x", "adapter": "scripts/does_not_exist_xyz.py", "env": []}
        self.assertEqual(chains_mod.hop_state(fake), "MISSING")

    def test_no_adapter_means_missing_even_with_a_key(self):
        fake = {"id": "groq", "label": "Groq", "adapter": None, "env": ["GROQ_API_KEY"]}
        os.environ["GROQ_API_KEY"] = "present-but-useless-without-adapter"
        try:
            self.assertEqual(chains_mod.hop_state(fake), "MISSING")
        finally:
            os.environ.pop("GROQ_API_KEY", None)

    def test_wired_without_key_is_not_available(self):
        fake = {"id": "x", "label": "x", "adapter": "scripts/ch1_script_writer.py",
                "env": ["SOME_KEY_THAT_IS_NOT_SET_12345"]}
        self.assertEqual(chains_mod.hop_state(fake), "WIRED_NO_KEY")

    def test_wired_with_key_is_available(self):
        os.environ["SOME_KEY_ABC"] = "1"
        try:
            fake = {"id": "x", "label": "x", "adapter": "scripts/ch1_script_writer.py",
                    "env": ["SOME_KEY_ABC"]}
            self.assertEqual(chains_mod.hop_state(fake), "AVAILABLE")
        finally:
            os.environ.pop("SOME_KEY_ABC", None)

    def test_proven_requires_a_real_backup_not_a_wish(self):
        for chain in self.doc["chains"]:
            available = [h["id"] for h in chain["hops"] if h["state"] == "AVAILABLE"]
            if chain["tested"]:
                self.assertGreaterEqual(len(available), 2, chain["chain"])
            else:
                self.assertNotEqual(chain["status"], "PROVEN", chain["chain"])

    def test_voice_never_claims_gtts_in_production(self):
        voice = next(c for c in self.doc["chains"] if c["chain"] == "voice")
        gtts = next(h for h in voice["hops"] if h["id"] == "gtts")
        self.assertEqual(gtts["state"], "MISSING")
        self.assertNotIn("gtts", voice["backup"])

    def test_storage_backup_is_not_a_single_point(self):
        storage = next(c for c in self.doc["chains"] if c["chain"] == "storage_backup")
        self.assertTrue(storage["backup"], "storage needs at least one real backup")

    def test_percent_matches_the_rows(self):
        tested = sum(1 for c in self.doc["chains"] if c["tested"])
        self.assertEqual(self.doc["chains_failover_tested"], tested)
        self.assertEqual(self.doc["percent"],
                         round(100.0 * tested / self.doc["chains_total"], 1))

    def test_no_paid_service_is_ever_used(self):
        self.assertIs(self.doc["paid_service_used"], False)
        self.assertIs(self.doc["readonly"], True)
        self.assertIs(self.doc["publish_authorized"], False)

    def test_every_pin_points_at_a_real_file(self):
        report = chains_mod.pin_report()
        self.assertTrue(report["ok"], report["broken"])
        self.assertGreaterEqual(report["pins"], 5)

    def test_no_pin_requires_a_card(self):
        self.assertEqual(chains_mod.pin_report()["card_required_tools"], [])

    def test_unpinned_tools_are_not_claimed_as_coverage(self):
        pins = json.loads((REPO_ROOT / "config" / "free-tool-pins.json")
                          .read_text(encoding="utf-8"))
        names = {p["tool"] for p in pins["pins"]}
        for gap in pins["not_pinned_because_not_present"]:
            tool = gap.split(" ")[0]
            self.assertNotIn(tool, names)

    def test_outputs_are_written(self):
        self.assertEqual(chains_mod.main(["--json"]), 0)
        doc = json.loads((REPO_ROOT / "state" / "free-tool-fallback-chains.json")
                         .read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], "FREE_TOOL_FALLBACK_CHAINS_V1")
        self.assertTrue((REPO_ROOT / "docs" / "FREE-TOOL-CHAINS.md").is_file())


if __name__ == "__main__":
    unittest.main()

class BrainChainUpgradeTests(unittest.TestCase):
    """The brain chain stops being single once a real free-LLM adapter is keyed."""

    def test_brain_chain_is_proven_when_a_free_llm_key_is_present(self):
        chain = chains_mod.CHAINS["brain_script_writer"]
        gemini = next(h for h in chain["hops"] if h["id"] == "gemini")
        self.assertTrue((REPO_ROOT / gemini["adapter"]).is_file(),
                        "gemini hop must point at a real adapter file")
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "dummy"}):
            self.assertEqual(chains_mod.hop_state(gemini), "AVAILABLE")

    def test_brain_chain_stays_honestly_single_without_any_key(self):
        chain = chains_mod.CHAINS["brain_script_writer"]
        gemini = next(h for h in chain["hops"] if h["id"] == "gemini")
        cleared = {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}
        with mock.patch.dict(os.environ, cleared):
            for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
                os.environ.pop(name, None)
            self.assertEqual(chains_mod.hop_state(gemini), "WIRED_NO_KEY")

    def test_alternative_env_name_does_not_mark_a_hop_dead(self):
        chain = chains_mod.CHAINS["brain_script_writer"]
        gemini = next(h for h in chain["hops"] if h["id"] == "gemini")
        with mock.patch.dict(os.environ, {"GOOGLE_API_KEY": "dummy"}):
            os.environ.pop("GEMINI_API_KEY", None)
            self.assertEqual(chains_mod.hop_state(gemini), "AVAILABLE")
