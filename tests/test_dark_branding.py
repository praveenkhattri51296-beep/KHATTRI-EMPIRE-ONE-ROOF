import json
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "channel1-dark-v3" / "branding"


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise AssertionError(f"not a PNG: {path}")
    return struct.unpack(">II", data[16:24])


class DarkBrandingTests(unittest.TestCase):
    def test_upload_assets_have_youtube_dimensions(self):
        self.assertEqual(png_size(BRAND / "unfortunately-human-profile-800.png"), (800, 800))
        self.assertEqual(png_size(BRAND / "unfortunately-human-banner-youtube-2560x1440.png"), (2560, 1440))

    def test_branding_is_bound_to_expected_handle_and_fail_closed(self):
        data = json.loads((BRAND / "channel-branding.json").read_text())
        self.assertEqual(data["channel"]["handle"], "@unfortunatelyhuman_")
        self.assertEqual(data["activation_status"], "assets_approved_locally_not_applied_to_youtube")
        self.assertIn("exact UC channel ID verified through official read-only OAuth", data["activation_requirements"])
        description = data["description"].lower()
        self.assertIn("not armchair diagnosis", description)
        self.assertIn("not medical or mental-health advice", description)

    def test_packaging_rules_reject_diagnosis_and_unlicensed_assets(self):
        data = json.loads((BRAND / "channel-branding.json").read_text())
        rules = " ".join(data["packaging_rules"]).lower()
        self.assertIn("no diagnostic labels", rules)
        self.assertIn("rights evidence", rules)


if __name__ == "__main__":
    unittest.main()
