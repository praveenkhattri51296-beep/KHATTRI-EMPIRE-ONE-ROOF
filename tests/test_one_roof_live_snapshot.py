"""Tests for scripts/one_roof_live_snapshot.py.

The script writes the single owner-facing truth file from the live /one-roof
probe. These tests cover the pure reduction, the writer, and the fail-closed
unreachable path; the network call itself is mocked.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import one_roof_live_snapshot as snap


PROBE_BODY = {
    "live": True,
    "cycle": 14,
    "publish_authorized": False,
    "uploads_performed": 0,
    "one_roof": {
        "state": "NOT_PACKAGED_IN_CONTAINER",
        "contracts_valid": False,
        "lanes": {
            "CH1": {"state": "OWNER_PROTECTED_STATUS_ONLY", "publish_authorized": False},
            "TRADING": {"state": "LOCKED_CANON", "publish_authorized": False},
        },
        "no_laptop_24x7": {
            "percent": 10.0,
            "passed": 1,
            "total": 10,
            "one_roof_packaged": False,
            "checkpoints": {
                "telegram_runtime_env_present": True,
                "live_cloud_host_heartbeat_attested": False,
                "drive_mapping_and_security_verified": False,
            },
        },
    },
}


class BuildStateTests(unittest.TestCase):
    def test_reduces_probe_to_owner_fields(self):
        state = snap.build_state(200, PROBE_BODY, url="https://example.invalid/one-roof")
        self.assertEqual(state["schema"], "ONE_ROOF_LIVE_STATE_V1")
        self.assertEqual(state["contracts_valid"], False)
        self.assertEqual(state["one_roof_state"], "NOT_PACKAGED_IN_CONTAINER")
        self.assertEqual(state["no_laptop_24x7_percent"], 10.0)
        self.assertEqual(state["lane_states"]["CH1"], "OWNER_PROTECTED_STATUS_ONLY")
        self.assertEqual(
            state["missing_checkpoints"],
            ["drive_mapping_and_security_verified", "live_cloud_host_heartbeat_attested"],
        )
        self.assertIs(state["publish_authorized"], False)
        self.assertIn("does not authorize publishing", state["truth"])

    def test_missing_sections_do_not_crash(self):
        state = snap.build_state(200, {"live": True}, url="https://example.invalid")
        self.assertEqual(state["lane_states"], {})
        self.assertEqual(state["missing_checkpoints"], [])
        self.assertIsNone(state["no_laptop_24x7_percent"])

    def test_container_packaged_flag_is_boolean(self):
        body = json.loads(json.dumps(PROBE_BODY))
        body["one_roof"]["state"] = "ONE_ROOF_CONTRACTS_VALID_NOT_LIVE"
        body["one_roof"]["contracts_valid"] = True
        body["one_roof"]["no_laptop_24x7"].update(one_roof_packaged=True, percent=50.0, passed=5)
        state = snap.build_state(200, body, url="https://example.invalid")
        self.assertIs(state["container_image_packaged"], True)
        self.assertEqual(state["no_laptop_24x7_percent"], 50.0)


class RenderMarkdownTests(unittest.TestCase):
    def test_renders_every_lane_and_missing_checkpoint(self):
        state = snap.build_state(200, PROBE_BODY, url="https://example.invalid")
        page = snap.render_markdown(state)
        for name in ("CH1", "CH2", "CH3", "FACEBOOK", "INSTAGRAM", "TRADING"):
            self.assertIn(name, page)
        self.assertIn("`NOT_PACKAGED_IN_CONTAINER`", page)
        self.assertIn("drive_mapping_and_security_verified", page)
        self.assertIn("`False`", page)

    def test_renders_downtime_page_when_unreachable(self):
        page = snap.render_markdown(snap.unavailable_state("https://example.invalid", "URLError"))
        self.assertIn("did not answer", page)
        self.assertIn("downtime evidence", page)

    def test_packaged_container_is_reported_honestly(self):
        body = json.loads(json.dumps(PROBE_BODY))
        body["one_roof"]["no_laptop_24x7"]["one_roof_packaged"] = True
        page = snap.render_markdown(snap.build_state(200, body, url="https://example.invalid"))
        self.assertIn("packaged for probes:** yes", page)
        self.assertNotIn("still the narrow image", page)


class WriteStateTests(unittest.TestCase):
    def test_writes_sorted_json_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "state" / "one-roof-live.json"
            written = snap.write_state({"schema": snap.SCHEMA, "b": 1, "a": 2}, out)
            self.assertEqual(written, out)
            text = out.read_text(encoding="utf-8")
            self.assertTrue(text.endswith("\n"))
            self.assertLess(text.index('"a"'), text.index('"b"'))
            self.assertFalse((Path(tmp) / "state" / "one-roof-live.json.tmp").exists())


class MainTests(unittest.TestCase):
    def test_rejects_non_https(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = snap.main(["--url", "http://example.invalid", "--out", str(Path(tmp) / "s.json")])
            self.assertEqual(code, 2)

    def test_writes_state_on_success(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(snap, "_get", return_value=(200, PROBE_BODY)):
            out = Path(tmp) / "state" / "one-roof-live.json"
            page = Path(tmp) / "docs" / "ONE-ROOF-LIVE.md"
            code = snap.main(["--url", "https://example.invalid/one-roof", "--out", str(out),
                              "--markdown-out", str(page)])
            self.assertEqual(code, 0)
            self.assertTrue(out.is_file())
            self.assertIn("One Roof status", page.read_text(encoding="utf-8"))

    def test_unreachable_writes_downtime_evidence_and_fails(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(snap, "_get", side_effect=OSError("boom")), \
                mock.patch.object(snap.time, "sleep", return_value=None):
            out = Path(tmp) / "state" / "one-roof-live.json"
            code = snap.main(["--url", "https://example.invalid/one-roof", "--out", str(out)])
            self.assertEqual(code, 1)
            doc = json.loads(out.read_text(encoding="utf-8"))
            self.assertIs(doc["container_live"], False)
            self.assertIs(doc["publish_authorized"], False)
            self.assertEqual(doc["uploads_performed"], 0)
            self.assertIn("downtime evidence", doc["truth"])


if __name__ == "__main__":
    unittest.main()
