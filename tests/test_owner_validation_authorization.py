import copy
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import owner_validation_authorization as auth


class LiveOwnerAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.head = "a" * 40
        self.pr = {
            "number": auth.PR_NUMBER, "state": "open",
            "head": {"sha": self.head, "ref": auth.BRANCH,
                     "repo": {"full_name": auth.REPOSITORY}},
            "base": {"ref": "main", "repo": {"full_name": auth.REPOSITORY}},
        }
        self.comment = {
            "id": auth.COMMENT_ID, "user": {"login": auth.OWNER},
            "issue_url": f"https://api.github.com/repos/{auth.REPOSITORY}/issues/{auth.PR_NUMBER}",
            "body": ("Owner-delegated validation authorization and trusted-reviewer attestation, recorded by the agent "
                     "on the owner’s behalf from the owner’s explicit Arena instruction. This records the owner’s "
                     "attestation and authorizes checks; it does not assert that they passed or claim a separate "
                     "independent human review.\n\n" + auth.MARKER + "\n"
                     + json.dumps(auth.EXPECTED_DOCUMENT, sort_keys=True, separators=(",", ":")) + "\n"),
        }

    def fetcher(self, values):
        values = iter(values)
        calls = []
        def fetch(path, token):
            calls.append((path, token))
            return next(values)
        return fetch, calls

    def test_exact_owner_comment_and_two_live_head_snapshots_are_required(self):
        fetch, calls = self.fetcher([self.pr, self.comment, self.pr])
        auth.verify_live_pr(self.head, "fixture-token", fetch)
        self.assertEqual(len(calls), 3)
        self.assertTrue(calls[0][0].endswith("/pulls/64"))
        self.assertTrue(calls[1][0].endswith("/issues/comments/" + str(auth.COMMENT_ID)))
        self.assertTrue(calls[2][0].endswith("/pulls/64"))
        self.assertTrue(auth.EXPECTED_DOCUMENT["owner_attested_as_trusted_reviewer"])
        self.assertFalse(auth.EXPECTED_DOCUMENT["independent_third_party_review_claimed"])
        self.assertFalse(auth.EXPECTED_DOCUMENT["publish_private_contents"])

    def test_comment_must_match_owner_scope_and_not_be_ambiguous(self):
        variants = []
        for key, value in (("id", 1), ("user", {"login": "not-the-owner"}),
                           ("issue_url", "https://example.invalid/")):
            changed = copy.deepcopy(self.comment); changed[key] = value; variants.append(changed)
        changed = copy.deepcopy(self.comment)
        document = dict(auth.EXPECTED_DOCUMENT, publish_private_contents=True)
        changed["body"] = auth.MARKER + "\n" + json.dumps(document)
        variants.append(changed)
        changed = copy.deepcopy(self.comment)
        changed["body"] += '\n' + auth.MARKER + '\n{}'
        variants.append(changed)
        changed = copy.deepcopy(self.comment)
        changed["body"] = 'prefix\n' + auth.MARKER + '\n{"schema":"x","schema":"y"}'
        variants.append(changed)
        for comment in variants:
            with self.subTest():
                fetch, _ = self.fetcher([self.pr, comment, self.pr])
                with self.assertRaises(auth.AuthorizationError):
                    auth.verify_live_pr(self.head, "fixture-token", fetch)

    def test_stale_pr_closed_pr_and_foreign_head_block(self):
        variants = []
        for change in ("closed", "head", "branch", "repository", "base"):
            pr = copy.deepcopy(self.pr)
            if change == "closed": pr["state"] = "closed"
            elif change == "head": pr["head"]["sha"] = "b" * 40
            elif change == "branch": pr["head"]["ref"] = "other"
            elif change == "repository": pr["head"]["repo"]["full_name"] = "other/repo"
            else: pr["base"]["ref"] = "other"
            variants.append(pr)
        for pr in variants:
            with self.subTest():
                fetch, _ = self.fetcher([self.pr, self.comment, pr])
                with self.assertRaises(auth.AuthorizationError):
                    auth.verify_live_pr(self.head, "fixture-token", fetch)

    def test_main_ref_must_be_identical_in_two_live_snapshots(self):
        ref = {"ref": "refs/heads/main", "object": {"type": "commit", "sha": self.head}}
        fetch, _ = self.fetcher([ref, ref])
        auth.verify_live_main(self.head, "fixture-token", fetch)
        changed = copy.deepcopy(ref); changed["object"]["sha"] = "b" * 40
        fetch, _ = self.fetcher([ref, changed])
        with self.assertRaises(auth.AuthorizationError):
            auth.verify_live_main(self.head, "fixture-token", fetch)

    def test_bootstrap_pr_event_requires_the_expected_event_identity(self):
        event = {"number": auth.PR_NUMBER, "repository": {"full_name": auth.REPOSITORY},
                 "pull_request": self.pr}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "event.json"; path.write_text(json.dumps(event))
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(path)}, clear=True):
                auth._verify_pr_event(self.head)
                event["number"] += 1; path.write_text(json.dumps(event))
                with self.assertRaises(auth.AuthorizationError):
                    auth._verify_pr_event(self.head)


class CheckoutAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.git("init", "-q")
        (self.root / "tracked.txt").write_text("synthetic base\n")
        self.git("add", "tracked.txt")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture base")
        self.base = self.git("rev-parse", "HEAD")
        (self.root / "tracked.txt").write_text("synthetic successor\n")
        self.git("add", "tracked.txt")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture successor")
        self.head = self.git("rev-parse", "HEAD")
        self.marker = {"OWNER_VALIDATION_CONTEXT": "owner-delegated-pr",
                       "OWNER_VALIDATION_HEAD": self.head,
                       "OWNER_VALIDATION_REPOSITORY": auth.REPOSITORY,
                       "OWNER_VALIDATION_PR": str(auth.PR_NUMBER), "GH_TOKEN": "fixture-token"}

    def git(self, *args):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.tmp.name,
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
               "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": ""}
        return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=self.root,
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              check=True).stdout.decode().strip()

    def test_exact_clean_descendant_and_trusted_marker_are_required(self):
        with patch.object(auth, "INITIAL_HEAD", self.base), patch.object(auth, "verify_live_pr") as live, \
             patch.dict(os.environ, self.marker, clear=True):
            self.assertTrue(auth.runtime_authorized(self.root, require_clean=True))
            live.assert_called_once_with(self.head, "fixture-token")
            self.assertFalse(auth.verify_checkout(self.root, "b" * 40, pr_scope=True, require_clean=True))
            (self.root / "tracked.txt").write_text("uncommitted\n")
            self.assertFalse(auth.runtime_authorized(self.root, require_clean=True))
            self.git("checkout", "--", "tracked.txt")
            (self.root / "untracked.txt").write_text("untracked\n")
            self.assertFalse(auth.runtime_authorized(self.root, require_clean=True))
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(auth.runtime_authorized(self.root))

    def test_changed_program_files_or_wrong_ancestor_block_queue(self):
        scripts = self.root / "scripts"; scripts.mkdir()
        script = scripts / "fixture.py"; script.write_text("before\n")
        self.git("add", "scripts/fixture.py")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture script")
        self.marker["OWNER_VALIDATION_HEAD"] = self.git("rev-parse", "HEAD")
        with patch.object(auth, "INITIAL_HEAD", self.base), patch.object(auth, "verify_live_pr"), \
             patch.dict(os.environ, self.marker, clear=True):
            self.assertTrue(auth.runtime_authorized(self.root))
            script.write_text("modified\n")
            self.assertFalse(auth.runtime_authorized(self.root))
        with patch.object(auth, "INITIAL_HEAD", "0" * 40), patch.dict(os.environ, self.marker, clear=True):
            self.assertFalse(auth.runtime_authorized(self.root))

    def test_marker_without_live_owner_confirmation_never_authorizes(self):
        with patch.object(auth, "INITIAL_HEAD", self.base), patch.dict(os.environ, self.marker, clear=True):
            with patch.object(auth, "verify_live_pr", side_effect=auth.AuthorizationError("revoked")):
                self.assertFalse(auth.runtime_authorized(self.root))
            with patch.dict(os.environ, {"GH_TOKEN": ""}):
                self.assertFalse(auth.runtime_authorized(self.root))

    def test_stop_requests_block_before_live_lookup_or_bootstrap(self):
        with patch.object(auth, "INITIAL_HEAD", self.base), patch.object(auth, "verify_live_pr") as live, \
             patch.dict(os.environ, {**self.marker, "CONTROL_PLANE_STOP": "  YeS  "}, clear=True):
            self.assertFalse(auth.runtime_authorized(self.root))
            with self.assertRaises(auth.AuthorizationError):
                auth.bootstrap(self.root, self.head, "local-pr", "fixture-token")
            live.assert_not_called()
        (self.root / "STOP").symlink_to(self.root / "missing-target")
        with patch.object(auth, "verify_live_pr") as live, patch.dict(os.environ, self.marker, clear=True):
            self.assertFalse(auth.runtime_authorized(self.root))
            live.assert_not_called()

    def test_untracked_program_and_changed_configuration_block_queue(self):
        (self.root / "config").mkdir()
        config = self.root / "config" / "fixture.json"; config.write_text('{}')
        self.git("add", "config/fixture.json")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture configuration")
        self.marker["OWNER_VALIDATION_HEAD"] = self.git("rev-parse", "HEAD")
        with patch.object(auth, "INITIAL_HEAD", self.base), patch.object(auth, "verify_live_pr"), \
             patch.dict(os.environ, self.marker, clear=True):
            self.assertTrue(auth.runtime_authorized(self.root))
            config.write_text('{"altered":true}')
            self.assertFalse(auth.runtime_authorized(self.root))
            self.git("checkout", "--", "config/fixture.json")
            (self.root / "untracked-module.py").write_text('pass\n')
            self.assertFalse(auth.runtime_authorized(self.root))

    def test_live_main_ref_alone_never_grants_protected_full_audit(self):
        marker = {"OWNER_VALIDATION_CONTEXT": "trusted-main", "OWNER_VALIDATION_HEAD": self.head,
                  "OWNER_VALIDATION_REPOSITORY": auth.REPOSITORY, "OWNER_VALIDATION_PR": "", "GH_TOKEN": "fixture-token",
                  "GITHUB_REF": "refs/heads/main"}
        with patch.object(auth, "verify_live_main") as live, patch.dict(os.environ, marker, clear=True):
            self.assertFalse(auth.runtime_authorized(self.root, require_clean=True))
            for event in ("push", "schedule", "workflow_dispatch"):
                with self.subTest(event=event), self.assertRaises(auth.AuthorizationError):
                    auth.bootstrap(self.root, self.head, event, "fixture-token")
            live.assert_not_called()


if __name__ == "__main__":
    unittest.main()
