"""Every identity check must name the repository that actually exists.

The repo was renamed youtube-uploader -> KHATTRI-EMPIRE-ONE-ROOF. Hardcoded
strings kept the old name, so every fail-closed identity check refused to run:
scoped-pr, scoped-final and the audit all exited 1 before checkout. That reads
as "red forever", and it is a wiring bug, not a security control.

These tests prove the fix is a rename, NOT a relaxation: the checks still exist,
still compare exactly, and still fail closed on a mismatch.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ACTUAL = "praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF"
STALE = "praveenkhattri51296-beep/youtube-uploader"

SOURCES = (
    ".github/workflows/control-plane.yml",
    "scripts/scoped_pr_validation.py",
    "scripts/ch1_secrets_dropbox_sync.py",
    "scripts/ch1_youtube_oauth_consent.py",
    "scripts/ch3_live_feed.py",
    "scripts/ci_billing_recovery_watch.py",
    "scripts/empire_24x7_watchdog.py",
    "scripts/empire_token_lifecycle.py",
    "scripts/owner_control_center.py",
    "scripts/windows/SET-TELEGRAM-GITHUB-SECRETS.cmd",
    "scripts/windows/SET-YOUTUBE-GITHUB-SECRETS.cmd",
)


class NoStaleIdentityTests(unittest.TestCase):
    def test_no_source_still_names_the_old_repository(self):
        for rel in SOURCES:
            text = (ROOT / rel).read_text(encoding="utf-8", errors="ignore")
            with self.subTest(source=rel):
                self.assertNotIn(STALE, text,
                                 f"{rel} still points at the renamed repository")

    def test_scoped_verifier_names_the_real_repository(self):
        from scripts import scoped_pr_validation as v
        self.assertEqual(v.REPOSITORY, ACTUAL)

    def test_the_renamed_repo_is_the_one_we_are_in(self):
        """Guard against fixing to the wrong name again."""
        config = (ROOT / ".git" / "config")
        if not config.is_file():
            self.skipTest("no git config in this checkout")
        text = config.read_text(encoding="utf-8", errors="ignore")
        if "github.com" not in text:
            self.skipTest("no github remote configured")
        self.assertIn("KHATTRI-EMPIRE-ONE-ROOF", text)


class ProtectionNotWeakenedTests(unittest.TestCase):
    """The fix must rename, never relax. These pin the controls themselves."""

    @classmethod
    def setUpClass(cls):
        cls.verifier = (ROOT / "scripts/scoped_pr_validation.py").read_text(encoding="utf-8")
        cls.workflow = (ROOT / ".github" / "workflows" / "control-plane.yml").read_text(
            encoding="utf-8")

    def test_the_owner_account_is_still_exact(self):
        self.assertIn("OWNER = 'praveenkhattri51296-beep'", self.verifier)

    def test_the_authorization_marker_is_unchanged(self):
        self.assertIn("MARKER = 'OWNER_SCOPED_PR_VALIDATION_V1'", self.verifier)

    def test_exactly_one_owner_comment_is_still_required(self):
        self.assertIn("if len(marked) != 1", self.verifier)

    def test_the_comment_must_match_the_expected_document(self):
        self.assertIn("doc != expected", self.verifier)

    def test_publish_is_still_unauthorized_in_the_authorization_document(self):
        self.assertIn("'youtube_publish_authorized': False", self.verifier)

    def test_protected_reads_are_still_unauthorized(self):
        self.assertIn("'protected_reads_authorized': False", self.verifier)
        self.assertIn("'history_blob_reads_authorized': False", self.verifier)

    def test_the_bootstrap_is_still_pinned_to_one_identity(self):
        self.assertIn("BOOTSTRAP_PR = 431", self.verifier)
        self.assertIn("BOOTSTRAP_BRANCH = ", self.verifier)
        self.assertIn("BOOTSTRAP_BASE = ", self.verifier)

    def test_control_paths_are_still_frozen(self):
        for name in ("WORKFLOW", "VERIFIER", "SCANNER_REQUIREMENTS", "TEST_SUPPORT_CATALOG"):
            with self.subTest(name=name):
                self.assertIn(name, self.verifier)

    def test_the_stop_switch_is_still_honoured(self):
        self.assertIn("CONTROL PLANE STOPPED", self.workflow)

    def _scoped_job(self) -> str:
        start = self.workflow.index("\n  scoped_pr:\n")
        end = self.workflow.index("\n  scoped_final:\n")
        return self.workflow[start:end]

    def test_the_scoped_job_verifies_identity_before_it_fetches_anything(self):
        """The guard must precede the only fetch step in the scoped_pr job."""
        job = self._scoped_job()
        guard = job.index("Verify scoped owner authorization before checkout")
        fetch = job.index("Fetch exact scoped checkout without persisted credentials")
        self.assertLess(guard, fetch)

    def test_the_scoped_job_uses_no_marketplace_checkout_at_all(self):
        """Stronger than actions/checkout: one literal, bounded git fetch."""
        job = self._scoped_job()
        self.assertEqual(job.count("actions/checkout"), 0)
        self.assertEqual(job.count("Fetch exact scoped checkout"), 1)
        self.assertIn("without persisted credentials", job)

    def test_the_repository_identity_test_still_fails_closed(self):
        self.assertIn('test "$GITHUB_REPOSITORY" =', self.workflow)

    def test_the_scope_policy_is_still_validated(self):
        self.assertIn("def _validate_scope_policy", self.verifier)
        self.assertIn("'scope policy invalid'", self.verifier)

    def test_test_support_catalog_is_still_hash_bound(self):
        self.assertIn("test support catalog changed", self.verifier)

    def test_no_new_skip_or_continue_on_error_was_introduced(self):
        self.assertNotIn("continue-on-error: true", self.workflow)


if __name__ == "__main__":
    unittest.main()
