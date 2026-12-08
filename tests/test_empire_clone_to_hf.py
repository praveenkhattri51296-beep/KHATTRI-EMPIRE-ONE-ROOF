#!/usr/bin/env python3
"""Tests for the lifetime clone planner.

The danger here is not a crash — it is uploading something that should have
stayed private, or claiming a backup that does not exist. Both are tested.
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_clone_to_hf as clone  # noqa: E402


class PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = clone.plan()

    def test_plan_is_read_only_and_free(self):
        self.assertTrue(self.doc["readonly"])
        self.assertEqual(self.doc["network_calls"], 0)
        self.assertEqual(self.doc["writes"], 0)
        self.assertFalse(self.doc["paid_service_used"])

    def test_plan_finds_the_owner_originals(self):
        self.assertGreater(self.doc["files"], 0, "keyframes must be cloneable")
        self.assertGreater(self.doc["total_bytes"], 0)
        paths = " ".join(row["local"] for row in self.doc["rows"])
        self.assertIn("generated-concepts", paths)

    def test_nothing_credential_like_is_ever_planned(self):
        for row in self.doc["rows"]:
            self.assertFalse(clone._is_credential(row["local"]), row["local"])
            self.assertFalse(clone._is_excluded(row["local"]), row["local"])

    def test_remote_paths_stay_under_the_empire_prefix(self):
        for row in self.doc["rows"]:
            self.assertTrue(row["remote"].startswith("khattri-empire/"), row["remote"])
            self.assertNotIn("..", row["remote"])

    def test_sizes_add_up(self):
        self.assertEqual(self.doc["total_bytes"], sum(r["bytes"] for r in self.doc["rows"]))
        self.assertEqual(self.doc["files"], len(self.doc["rows"]))

    def test_no_open_source_tree_is_copied(self):
        for row in self.doc["rows"]:
            self.assertFalse(row["local"].startswith("kit-source"), row["local"])
            self.assertFalse(row["local"].startswith(".github/"), row["local"])


class CredentialGuardTests(unittest.TestCase):
    def test_credential_shapes_are_refused(self):
        for bad in ("config/ch1-secrets-dropbox.json", ".env", "keys/id_rsa",
                    "cert.pem", "state/google-oauth-token.json", ".netrc",
                    "scripts/api_key.txt", "client_secret.json"):
            self.assertTrue(clone._is_credential(bad), bad)

    def test_plain_assets_are_allowed(self):
        for good in ("toonbaazi/production/episodes/tb-s01e01/generated-concepts/A.png",
                     "channel-kits/ch2/branding/profile-picture.png"):
            self.assertFalse(clone._is_credential(good), good)

    def test_archive_and_vault_blobs_are_excluded(self):
        for bad in ("personal-vault/x.png", "pack.zip", "owner-safe-archive/y.png"):
            self.assertTrue(clone._is_excluded(bad), bad)


class UploadGateTests(unittest.TestCase):
    def test_upload_without_token_does_nothing(self):
        for name in ("HF_TOKEN", "HUGGINGFACE_TOKEN"):
            os.environ.pop(name, None)
        doc = clone.plan()
        result = clone.upload(doc, "someone/x")
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "no_token")
        self.assertEqual(result["uploaded"], 0)

    def test_upload_never_runs_when_plan_is_empty(self):
        os.environ["HF_TOKEN"] = "dummy"
        try:
            with mock.patch.object(clone, "plan", return_value={"rows": []}):
                result = clone.upload({"rows": []}, "someone/x")
            self.assertFalse(result["ok"])
        finally:
            os.environ.pop("HF_TOKEN", None)

    def test_dry_run_cli_makes_no_network_call(self):
        with mock.patch("subprocess.run", side_effect=AssertionError("no subprocess")):
            self.assertEqual(clone.main([]), 0)

    def test_json_cli_is_valid_and_declares_truth(self):
        import io
        from contextlib import redirect_stdout
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(clone.main(["--json"]), 0)
        doc = json.loads(buffer.getvalue())
        self.assertEqual(doc["schema"], clone.SCHEMA)
        self.assertIn("pinned sources", doc["truth"])


if __name__ == "__main__":
    unittest.main()

class ApiUploadTests(unittest.TestCase):
    """The upload path must use the official client and never leak a token."""

    def test_no_token_is_a_clean_failure(self):
        for name in ("HF_TOKEN", "HUGGINGFACE_TOKEN"):
            os.environ.pop(name, None)
        result = clone.upload({"rows": [{"local": "README.md", "remote": "x/README.md"}]}, "a/b")
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "no_token")

    def test_empty_plan_uploads_nothing(self):
        os.environ["HF_TOKEN"] = "hf_dummy"
        try:
            result = clone.upload({"rows": []}, "a/b")
        finally:
            os.environ.pop("HF_TOKEN", None)
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "empty_plan")

    def test_token_shaped_repo_is_refused(self):
        os.environ["HF_TOKEN"] = "hf_dummy"
        try:
            result = clone.upload({"rows": [{"local": "README.md", "remote": "x/y"}]},
                                  "hf_" + "a" * 30)
        finally:
            os.environ.pop("HF_TOKEN", None)
        self.assertEqual(result["reason"], "argument_looks_like_a_token")

    def test_client_errors_become_reasons_not_tracebacks(self):
        os.environ["HF_TOKEN"] = "hf_dummy"
        fake_api = mock.MagicMock()
        fake_api.whoami.return_value = {"name": "a"}
        fake_api.create_repo.side_effect = OSError("boom")
        try:
            with mock.patch.dict(sys.modules, {"huggingface_hub": mock.MagicMock(HfApi=lambda token: fake_api)}):
                result = clone.upload({"rows": [{"local": "README.md", "remote": "x/y"}]}, "a/b")
        finally:
            os.environ.pop("HF_TOKEN", None)
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "repo_unavailable")

    def test_token_rejected_is_its_own_reason(self):
        os.environ["HF_TOKEN"] = "hf_dummy"
        fake_api = mock.MagicMock()
        fake_api.whoami.side_effect = OSError("401")
        try:
            with mock.patch.dict(sys.modules, {"huggingface_hub": mock.MagicMock(HfApi=lambda token: fake_api)}):
                result = clone.upload({"rows": [{"local": "README.md", "remote": "x/y"}]}, "a/b")
        finally:
            os.environ.pop("HF_TOKEN", None)
        self.assertEqual(result["reason"], "token_rejected")

    def test_token_owner_must_match_repo_owner(self):
        os.environ["HF_TOKEN"] = "hf_dummy"
        fake_api = mock.MagicMock()
        fake_api.whoami.return_value = {"name": "someone-else"}
        try:
            with mock.patch.dict(sys.modules, {"huggingface_hub": mock.MagicMock(HfApi=lambda token: fake_api)}):
                result = clone.upload({"rows": [{"local": "README.md", "remote": "x/y"}]}, "a/b")
        finally:
            os.environ.pop("HF_TOKEN", None)
        self.assertEqual(result["reason"], "token_user_mismatch")
        self.assertIn("someone-else", result["detail"])

    def test_missing_client_is_reported_not_raised(self):
        os.environ["HF_TOKEN"] = "hf_dummy"
        try:
            with mock.patch.dict(sys.modules, {"huggingface_hub": None}):
                result = clone.upload({"rows": [{"local": "README.md", "remote": "x/y"}]}, "a/b")
        finally:
            os.environ.pop("HF_TOKEN", None)
        self.assertEqual(result["reason"], "hf_client_missing")
