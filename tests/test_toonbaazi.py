import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from autopilot.toonbaazi import audit, validate_episode, validate_season
from scripts import toonbaazi_sources

ROOT = Path(__file__).resolve().parents[1]


class ToonbaaziCanonTests(unittest.TestCase):
    def setUp(self):
        self.bank = json.loads((ROOT / "toonbaazi/episodes.json").read_text())

    def test_repository_canon_passes_strict_audit(self):
        result = audit(ROOT)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["episodes"], 12)
        self.assertEqual(len(result["canon_digest"]), 64)

    def test_60_second_episode_is_never_long_form(self):
        job = copy.deepcopy(self.bank["jobs"][0])
        job["runtime_target_sec"] = 60
        self.assertTrue(any("runtime outside" in e for e in validate_episode(job)))

    def test_required_story_beat_is_fail_closed(self):
        job = copy.deepcopy(self.bank["jobs"][0])
        job["story_beats"].remove("relationship_cost")
        self.assertTrue(any("missing beats" in e for e in validate_episode(job)))

    def test_three_identical_payoff_owners_fail_balance(self):
        jobs = copy.deepcopy(self.bank["jobs"][:3])
        for job in jobs:
            job["payoff_owner"] = "Khattri"
        self.assertTrue(any("payoff owner repeats" in e for e in validate_season(jobs)))

    def test_proposals_are_not_silently_owner_approved(self):
        proposals = [j for j in self.bank["jobs"] if j["canon"] == "proposal"]
        self.assertTrue(proposals)
        self.assertTrue(all(j["approval"] == "not_approved" for j in proposals))

    def test_source_import_is_all_or_nothing_and_checksum_locked(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp); source = base / "source"; dest = base / "dest"
            source.mkdir(); (source / "one.txt").write_bytes(b"verified")
            manifest = {"sources": [
                {"role": "one", "name": "one.txt", "sha256": hashlib.sha256(b"verified").hexdigest()},
                {"role": "two", "name": "missing.txt", "sha256": hashlib.sha256(b"missing").hexdigest()},
            ]}
            manifest_path = base / "manifest.json"
            manifest_path.write_text(json.dumps(manifest))
            with patch.object(toonbaazi_sources, "MANIFEST", manifest_path), patch.object(toonbaazi_sources, "DEST", dest):
                self.assertEqual(toonbaazi_sources.main([str(source), "--import-verified"]), 1)
            self.assertFalse(dest.exists(), "partial source packs must never be imported")


if __name__ == "__main__":
    unittest.main()
