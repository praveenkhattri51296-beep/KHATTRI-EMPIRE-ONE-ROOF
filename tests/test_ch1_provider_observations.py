import copy
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts import ch1_continuity as local
from scripts import ch1_provider_observations as providers

ROOT = Path(__file__).resolve().parents[1]


def synthetic_observation(pins):
    drive, dropbox = [], []
    for key in local.ASSET_KEYS:
        asset = pins[key]
        drive.append({"key": key, "id": asset["drive_id"], "name": asset["name"],
                      "size": asset["bytes"], "sha256": asset["sha256"],
                      "parent_id": providers.DRIVE_PARENT, "trashed": False,
                      "content_read_only": True})
        dropbox.append({"key": key, "id": asset["dropbox_id"], "name": asset["name"],
                        "size": asset["bytes"], "content_hash": asset["dropbox_content_hash"],
                        "path_lower": providers.DROPBOX_PARENT + "/" + asset["name"].lower(),
                        "tag": "file"})
    return {"schema": 1, "channel": "CH1", "scope": providers.SCOPE, "source_kind": "SYNTHETIC",
            "captured_at": None, "clock": "UNVERIFIED",
            "providers": {"drive": {"complete": True, "items": drive},
                          "dropbox": {"complete": True, "items": dropbox}}}


@unittest.skipUnless(local.HAS_SAFE_DIR_FD and os.name == "posix", "secure dir-fd reads required")
class ProviderObservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins = local.load_pins()
        cls.example = synthetic_observation(cls.pins)

    def compare(self, doc):
        return providers.compare(doc, self.pins)

    def test_synthetic_match_never_claims_provider_access_or_uptime(self):
        result = self.compare(self.example)
        self.assertEqual(result["status"], "REPORTED_MATCH")
        self.assertEqual(result["source_kind"], "SYNTHETIC")
        self.assertTrue(result["input_complete"])
        self.assertFalse(result["source_authenticated"])
        self.assertFalse(result["provider_contacted"])
        self.assertEqual(result["freshness"], "UNVERIFIED")
        self.assertFalse(result["continuous_monitoring_verified"])
        self.assertFalse(result["publication_authorized"])
        for provider in ("drive", "dropbox"):
            self.assertEqual(set(result["assets"][provider]), set(local.ASSET_KEYS))
            self.assertTrue(all(x["status"] == "REPORTED_MATCH" for x in result["assets"][provider].values()))

    def test_recorded_time_never_authenticates_or_proves_freshness(self):
        doc = copy.deepcopy(self.example)
        doc["source_kind"] = "MANUALLY_TRANSCRIBED"
        doc["captured_at"] = "2026-11-13T12:00:00Z"
        result = self.compare(doc)
        self.assertEqual(result["status"], "REPORTED_MATCH")
        self.assertEqual(result["source_kind"], "MANUALLY_TRANSCRIBED")
        self.assertEqual(result["freshness"], "UNVERIFIED")
        self.assertFalse(result["source_authenticated"])
        doc["captured_at"] = "2026-11-13T12:00:00"  # missing timezone
        self.assertEqual(self.compare(doc)["status"], "INVALID")

    def test_every_drive_identity_integrity_location_and_restriction_field_is_checked(self):
        changes = [("id", "different", "ID"), ("name", "different.mp4", "NAME"),
                   ("size", 1, "SIZE"), ("sha256", "a" * 64, "SHA256"),
                   ("parent_id", "different", "PARENT"), ("trashed", True, "TRASHED"),
                   ("content_read_only", False, "CONTENT_RESTRICTION")]
        for field, value, issue in changes:
            with self.subTest(field=field):
                doc = copy.deepcopy(self.example)
                doc["providers"]["drive"]["items"][0][field] = value
                result = self.compare(doc)
                self.assertEqual(result["status"], "REPORTED_DRIFT")
                self.assertIn(issue, result["assets"]["drive"]["A_video"]["issues"])
                self.assertFalse(result["publication_authorized"])

    def test_every_dropbox_identity_integrity_location_and_tag_field_is_checked(self):
        changes = [("id", "id:different", "ID"), ("name", "different.mp4", "NAME"),
                   ("size", 1, "SIZE"), ("content_hash", "b" * 64, "CONTENT_HASH"),
                   ("path_lower", "/wrong/path", "PATH"), ("tag", "deleted", "FILE_TAG")]
        for field, value, issue in changes:
            with self.subTest(field=field):
                doc = copy.deepcopy(self.example)
                doc["providers"]["dropbox"]["items"][0][field] = value
                result = self.compare(doc)
                self.assertEqual(result["status"], "REPORTED_DRIFT")
                self.assertIn(issue, result["assets"]["dropbox"]["A_video"]["issues"])

    def test_multiblock_b_video_rejects_raw_sha_as_dropbox_hash(self):
        doc = copy.deepcopy(self.example)
        b = next(row for row in doc["providers"]["dropbox"]["items"] if row["key"] == "B_video")
        b["content_hash"] = self.pins["B_video"]["sha256"]
        result = self.compare(doc)
        self.assertEqual(result["status"], "REPORTED_DRIFT")
        self.assertIn("CONTENT_HASH", result["assets"]["dropbox"]["B_video"]["issues"])

    def test_swapped_asset_ids_do_not_match_by_filename_alone(self):
        doc = copy.deepcopy(self.example)
        doc["providers"]["drive"]["items"][0]["id"] = self.pins["B_video"]["drive_id"]
        result = self.compare(doc)
        self.assertEqual(result["status"], "REPORTED_DRIFT")
        self.assertIn("ID", result["assets"]["drive"]["A_video"]["issues"])

    def test_missing_items_and_incomplete_listings_do_not_claim_absence(self):
        doc = copy.deepcopy(self.example)
        doc["providers"]["drive"]["items"].pop()
        result = self.compare(doc)
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertFalse(result["input_complete"])
        self.assertEqual(result["assets"]["drive"]["C_voice"]["status"], "NOT_OBSERVED")
        doc = copy.deepcopy(self.example)
        doc["providers"]["dropbox"]["complete"] = False
        self.assertEqual(self.compare(doc)["status"], "INCOMPLETE")

    def test_drift_is_not_hidden_by_an_incomplete_other_provider(self):
        doc = copy.deepcopy(self.example)
        doc["providers"]["dropbox"]["complete"] = False
        doc["providers"]["drive"]["items"][0]["trashed"] = True
        result = self.compare(doc)
        self.assertEqual(result["status"], "REPORTED_DRIFT")
        self.assertFalse(result["input_complete"])

    def test_missing_or_malformed_in_memory_pins_fail_closed(self):
        variants = [None, [], {}, copy.deepcopy(self.pins), copy.deepcopy(self.pins), copy.deepcopy(self.pins)]
        variants[3].pop("C_voice")
        variants[4]["B_voice"]["sha256"] = None
        variants[5]["C_voice"]["dropbox_id"] = variants[5]["A_voice"]["dropbox_id"]
        for pins in variants:
            with self.subTest(pins=pins):
                result = providers.compare(self.example, pins)
                self.assertEqual(result["status"], "INVALID")
                self.assertEqual(result["reason"], "PINS_INVALID")
                self.assertFalse(result["input_complete"])
                self.assertFalse(result["publication_authorized"])

    def test_duplicate_keys_or_unknown_rows_are_invalid(self):
        doc = copy.deepcopy(self.example)
        rows = doc["providers"]["drive"]["items"]
        rows[-1] = copy.deepcopy(rows[0])
        self.assertEqual(self.compare(doc)["reason"], "DUPLICATE_SELECTION")
        doc = copy.deepcopy(self.example)
        doc["providers"]["drive"]["items"][0]["key"] = "unknown"
        self.assertEqual(self.compare(doc)["status"], "INVALID")
        doc = copy.deepcopy(self.example)
        doc["providers"]["drive"]["items"].append(copy.deepcopy(doc["providers"]["drive"]["items"][0]))
        self.assertEqual(self.compare(doc)["status"], "INVALID")

    def test_malformed_json_types_and_unknown_fields_fail_closed(self):
        variants = [None, [], {}, "text"]
        doc = copy.deepcopy(self.example); doc["schema"] = True; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["channel"] = "CH2"; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["providers"]["drive"]["complete"] = "true"; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["providers"]["drive"]["items"][0]["size"] = True; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["providers"]["dropbox"]["items"][0]["content_hash"] = "wrong"; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["providers"]["drive"]["items"][0]["extra"] = "private"; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["providers"]["dropbox"]["items"][0]["tag"] = None; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["providers"]["drive"]["items"][0]["content_read_only"] = None; variants.append(doc)
        for doc in variants:
            with self.subTest(doc=doc):
                result = self.compare(doc)
                self.assertEqual(result["status"], "INVALID")
                self.assertFalse(result["input_complete"])
                self.assertFalse(result["publication_authorized"])
                self.assertNotIn("private", json.dumps(result))

    def test_drift_output_does_not_echo_untrusted_names_or_paths(self):
        doc = copy.deepcopy(self.example)
        doc["providers"]["dropbox"]["items"][0]["path_lower"] = "/private-sentinel"
        result = self.compare(doc)
        self.assertEqual(result["status"], "REPORTED_DRIFT")
        self.assertNotIn("private-sentinel", json.dumps(result))

    def test_no_comparison_uses_undeclared_other_channel_assets(self):
        doc = copy.deepcopy(self.example)
        doc["channel"] = "CH2"
        self.assertEqual(self.compare(doc)["status"], "INVALID")
        self.assertEqual(self.compare(doc)["assets"], {})

    def test_deterministic_malformed_combinations_never_crash_or_authorize(self):
        rng = random.Random(74)
        values = [None, False, True, 0, 1, [], {}, ["x"], {"x": []}, "", "CH1", "a" * 64]
        keys = tuple(self.example)
        for _ in range(3000):
            doc = copy.deepcopy(self.example)
            for _ in range(rng.randint(1, 3)):
                doc[rng.choice(keys)] = copy.deepcopy(rng.choice(values))
            result = self.compare(doc)
            self.assertFalse(result["publication_authorized"])
            self.assertFalse(result["provider_contacted"])

    def test_nested_malformed_combinations_never_crash_or_authorize(self):
        rng = random.Random(219)
        values = [None, False, True, 0, 1, -1, 10**120, [], {}, ["x"], {"x": []},
                  "", "file", "a" * 64, "a" * 65, "PRIVATE-SENTINEL"]
        for _ in range(5000):
            doc = copy.deepcopy(self.example)
            for _ in range(rng.randint(1, 3)):
                provider = rng.choice(("drive", "dropbox"))
                entry = doc["providers"][provider]
                field = rng.choice(tuple(providers.ROW_FIELDS[provider]))
                entry["items"][rng.randrange(len(entry["items"]))][field] = copy.deepcopy(rng.choice(values))
            result = self.compare(doc)
            self.assertFalse(result["publication_authorized"])
            self.assertFalse(result["provider_contacted"])
            self.assertNotIn("PRIVATE-SENTINEL", json.dumps(result))

    def test_cli_compares_only_input_and_emits_no_network_claim(self):
        with tempfile.TemporaryDirectory() as temp:
            snapshot = Path(temp) / "observation.json"
            snapshot.write_text(json.dumps(self.example), encoding="utf-8")
            before = snapshot.read_bytes()
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            env.pop("CONTROL_PLANE_STOP", None)
            process = subprocess.run([sys.executable, "scripts/ch1_provider_observations.py", "--file", str(snapshot)],
                                     cwd=ROOT, env=env, text=True, capture_output=True, timeout=10)
            self.assertEqual(before, snapshot.read_bytes())
        self.assertEqual(process.returncode, 0, process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual(result["status"], "REPORTED_MATCH")
        self.assertFalse(result["provider_contacted"])
        self.assertFalse(result["source_authenticated"])

    def test_cli_rejects_duplicate_json_and_linked_input(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            duplicate = root / "duplicate.json"
            duplicate.write_text('{"schema":1,"schema":1}', encoding="utf-8")
            link = root / "linked.json"
            target = root / "target.json"
            target.write_text(json.dumps(self.example), encoding="utf-8")
            link.symlink_to(target)
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            env.pop("CONTROL_PLANE_STOP", None)
            for path in (duplicate, link):
                process = subprocess.run([sys.executable, "scripts/ch1_provider_observations.py", "--file", str(path)],
                                         cwd=ROOT, env=env, text=True, capture_output=True, timeout=10)
                self.assertEqual(process.returncode, 1)
                self.assertEqual(json.loads(process.stdout)["status"], "INVALID")

    def test_stop_env_is_inert_for_provider_observation(self):
        # Owner policy (safety.stop_requested): stop signals are inert for continuous runs.
        env = dict(os.environ, CONTROL_PLANE_STOP="1", PYTHONDONTWRITEBYTECODE="1")
        process = subprocess.run([sys.executable, "scripts/ch1_provider_observations.py", "--file", "missing.json"],
                                 cwd=ROOT, env=env, text=True, capture_output=True, timeout=10)
        result = json.loads(process.stdout)
        self.assertNotEqual(result["status"], "STOPPED")
        self.assertFalse(result["input_complete"])
        self.assertFalse(result["publication_authorized"])


if __name__ == "__main__":
    unittest.main()
