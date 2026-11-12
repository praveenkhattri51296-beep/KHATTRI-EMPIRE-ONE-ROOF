import hashlib
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EP = ROOT / "toonbaazi/production/episodes/tb-s01e01"


class ActiveTableReadTests(unittest.TestCase):
    def test_packet_is_exact_hash_bound_and_fail_closed(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/build_active_table_read.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        packet = json.loads((EP / "active-table-read-packet.json").read_text(encoding="utf-8"))
        script = EP / "ultimate-battle/version-b-event-level.md"
        self.assertTrue(report["ok"])
        self.assertEqual(packet["candidate_sha256"], hashlib.sha256(script.read_bytes()).hexdigest())
        self.assertEqual(packet["scene_count"], 14)
        self.assertEqual(packet["cue_count"], 46)
        self.assertEqual(packet["language_comparison_count"], 3)
        self.assertTrue(all(value is False for value in packet["boundaries"].values()))
        self.assertTrue(all(cue["recording_state"] == "not_recorded" for scene in packet["scenes"] for cue in scene["cues"]))
        self.assertTrue(all(cue["consent_state"] == "not_verified" for scene in packet["scenes"] for cue in scene["cues"]))

    def test_dashboard_has_table_read_button_and_truth_boundary(self):
        index = (ROOT / "dashboard/index.html").read_text(encoding="utf-8")
        page = (ROOT / "dashboard/table-read.html").read_text(encoding="utf-8")
        self.assertIn('href="/table-read.html"', index)
        self.assertIn("🎙️ OPEN TABLE-READ PACKET", index)
        self.assertIn("Packet ready ≠ table read passed", page)
        self.assertIn("Consent pending", page)
        self.assertNotIn("https://", page)
        self.assertNotIn("http://", page)


if __name__ == "__main__":
    unittest.main()
