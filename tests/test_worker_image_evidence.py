"""The worker image may carry exactly two evidence files, and no secret value."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGES = (
    (ROOT / "deployment" / "ch1_ch2_worker" / "Dockerfile",
     ROOT / "deployment" / "ch1_ch2_worker" / "Dockerfile.dockerignore"),
    # The live Render service builds this one, per render.yaml.
    (ROOT / "deployment" / "ch1_ch2_worker" / "Dockerfile.one-roof",
     ROOT / "deployment" / "ch1_ch2_worker" / "Dockerfile.one-roof.dockerignore"),
)
DOCKERFILE = IMAGES[0][0]
IGNORE = IMAGES[0][1]

ALLOWED = {
    "state/env-presence-attestation.json",   # boolean presence map
    "state/one-roof-keepalive.json",         # HTTP 200 receipt
    "state/security-control-center.json",    # provider security verdicts
}


class ImageCopyTests(unittest.TestCase):
    def setUp(self):
        self.lines = DOCKERFILE.read_text(encoding="utf-8").splitlines()

    def test_exactly_two_state_files_are_copied(self):
        copied = {tok for line in self.lines if line.startswith("COPY")
                  for tok in line.split() if tok.startswith("state/")}
        self.assertEqual(copied, ALLOWED)

    def test_no_media_or_credential_path_is_copied(self):
        banned = (".mp4", ".mov", ".wav", ".enc", ".pem", ".key", "secrets.json")
        for line in self.lines:
            if not line.startswith("COPY"):
                continue
            for token in line.split():
                for suffix in banned:
                    with self.subTest(token=token, suffix=suffix):
                        self.assertNotIn(suffix, token)

    def test_both_files_are_whitelisted_in_every_dockerignore(self):
        for _docker, ignore in IMAGES:
            text = ignore.read_text(encoding="utf-8")
            for rel in ALLOWED:
                with self.subTest(ignore=ignore.name, rel=rel):
                    self.assertIn(f"!{rel}", text)

    def test_the_live_image_copies_the_same_two_files(self):
        """render.yaml builds Dockerfile.one-roof for the live service."""
        live = (ROOT / "deployment" / "ch1_ch2_worker" / "Dockerfile.one-roof"
                ).read_text(encoding="utf-8")
        copied = {tok for line in live.splitlines() if line.startswith("COPY")
                  for tok in line.split() if tok.startswith("state/")}
        self.assertEqual(copied, ALLOWED)

    def test_render_yaml_points_at_the_one_roof_image(self):
        blueprint = (ROOT / "render.yaml").read_text(encoding="utf-8")
        self.assertIn("Dockerfile.one-roof", blueprint)
        self.assertIn("autoDeploy: true", blueprint)

    def test_the_two_cloud_sync_workflows_are_present(self):
        """The probe checks for these files; the workflows live only on GitHub."""
        for docker, _ignore in IMAGES:
            text = docker.read_text(encoding="utf-8")
            for name in ("one-roof-drive-sync.yml", "one-roof-dropbox-sync.yml"):
                with self.subTest(image=docker.name, workflow=name):
                    self.assertIn(name, text)

    def test_the_dropbox_bridge_script_is_present(self):
        for docker, _ignore in IMAGES:
            with self.subTest(image=docker.name):
                self.assertIn("scripts/ch1_secrets_dropbox_sync.py",
                              docker.read_text(encoding="utf-8"))

    def test_the_worker_still_copies_itself(self):
        self.assertTrue(any("deployment/ch1_ch2_worker/worker.py" in line
                            for line in self.lines))

    def test_it_still_runs_as_an_unprivileged_user(self):
        self.assertTrue(any(line.startswith("USER 65532") for line in self.lines))


class EvidenceContentTests(unittest.TestCase):
    def test_the_presence_file_holds_booleans_only(self):
        doc = json.loads((ROOT / "state" / "env-presence-attestation.json").read_text())
        self.assertIsInstance(doc["present"], dict)
        for name, value in doc["present"].items():
            with self.subTest(name=name):
                self.assertIsInstance(value, bool, "a secret VALUE would not be a bool")

    def test_the_presence_file_lists_no_value_string(self):
        blob = (ROOT / "state" / "env-presence-attestation.json").read_text()
        for marker in ("ya29.", "EAAG", "ghp_", "1//", "BEGIN PRIVATE KEY"):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, blob)

    def test_the_keepalive_file_holds_a_status_not_a_body(self):
        doc = json.loads((ROOT / "state" / "one-roof-keepalive.json").read_text())
        self.assertIn("answered", doc)
        self.assertIsInstance(doc["answered"]["status"], int)
        self.assertNotIn("access_token", json.dumps(doc).lower())

    def test_the_security_centre_carries_no_token(self):
        blob = (ROOT / "state" / "security-control-center.json").read_text().lower()
        for marker in ("ya29.", "eaag", "ghp_", "1//", "begin private key",
                       "access_token", "client_secret", "refresh_token"):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, blob)

    def test_the_security_centre_holds_verdicts_not_credentials(self):
        doc = json.loads((ROOT / "state" / "security-control-center.json").read_text())
        for name, service in doc["services"].items():
            with self.subTest(service=name):
                self.assertIn(service.get("credential_validation"), {"PASS", None},
                              "a credential verdict, never a credential")

    def test_the_keepalive_file_carries_no_header_material(self):
        blob = (ROOT / "state" / "one-roof-keepalive.json").read_text().lower()
        for marker in ("authorization", "bearer ", "cookie"):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, blob)


if __name__ == "__main__":
    unittest.main()
