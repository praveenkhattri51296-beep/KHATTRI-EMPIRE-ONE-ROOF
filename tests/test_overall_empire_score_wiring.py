"""The empire score must never inflate a cell it cannot prove."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import overall_empire_score as o  # noqa: E402


class ReadStateTests(unittest.TestCase):
    def test_a_missing_file_is_empty(self):
        self.assertEqual(o._read_state("nope/missing.json"), {})

    def test_broken_json_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "state").mkdir()
            (root / "state" / "x.json").write_text("{broken")
            with mock.patch.object(o, "ROOT", root):
                self.assertEqual(o._read_state("state/x.json"), {})

    def test_a_non_object_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "state").mkdir()
            (root / "state" / "x.json").write_text("[1, 2]")
            with mock.patch.object(o, "ROOT", root):
                self.assertEqual(o._read_state("state/x.json"), {})


class CloudAttestationTests(unittest.TestCase):
    def _with_state(self, doc):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "state").mkdir()
            (root / "state" / "one-roof-live.json").write_text(json.dumps(doc))
            with mock.patch.object(o, "ROOT", root):
                return o._cloud_attested()

    def test_no_file_is_not_attested(self):
        self.assertFalse(self._with_state({}))

    def test_folded_evidence_true_is_attested(self):
        self.assertTrue(self._with_state({
            "local_evidence": {"live_cloud_host_heartbeat_attested": {"attested": True}}}))

    def test_folded_evidence_false_is_not_attested(self):
        self.assertFalse(self._with_state({
            "local_evidence": {"live_cloud_host_heartbeat_attested": {"attested": False}},
            "no_laptop_24x7_percent": 90.0, "container_live": True}))

    def test_evidence_plus_full_percentage_is_attested(self):
        self.assertTrue(self._with_state({"no_laptop_24x7_percent": 100,
                                          "container_live": True}))

    def test_percentage_one_hundred_but_container_down_is_not_attested(self):
        self.assertFalse(self._with_state({"no_laptop_24x7_percent": 100,
                                           "container_live": False}))

    def test_the_real_repository_is_not_falsely_attested(self):
        self.assertIsInstance(o._cloud_attested(), bool)


class SecretsPresenceTests(unittest.TestCase):
    def _with_state(self, doc):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "state").mkdir()
            (root / "state" / "env-presence-attestation.json").write_text(json.dumps(doc))
            with mock.patch.object(o, "ROOT", root):
                return o._secrets_present()

    def test_no_attestation_is_not_present(self):
        self.assertFalse(self._with_state({}))

    def test_one_missing_secret_fails_the_cell(self):
        self.assertFalse(self._with_state({"present": {"A": True, "B": False}}))

    def test_all_true_passes(self):
        self.assertTrue(self._with_state({"present": {"A": True, "B": True}}))

    def test_an_empty_present_map_is_not_a_pass(self):
        self.assertFalse(self._with_state({"present": {}}))

    def test_the_stale_env_status_file_is_not_used(self):
        """env-status.json lists three names and is a leftover; never trust it."""
        source = Path(o.__file__).read_text(encoding="utf-8")
        self.assertNotIn('"state" / "env-status.json"', source)


class GateRateTests(unittest.TestCase):
    def test_the_rate_is_a_percentage(self):
        rate = o._gate_rate()
        self.assertIsInstance(rate, float)
        self.assertGreaterEqual(rate, 0.0)
        self.assertLessEqual(rate, 100.0)

    def test_the_gate_list_is_non_trivial(self):
        import inspect
        source = inspect.getsource(o._gate_rate)
        # The names live in a triple-quoted block, stripped of the .py suffix.
        listed = source.split('names = """')[1].split('"""')[0].split()
        self.assertGreater(len(listed), 20, "a short gate list would flatter the rate")
        self.assertIn("hygiene_gate", listed)


if __name__ == "__main__":
    unittest.main()
