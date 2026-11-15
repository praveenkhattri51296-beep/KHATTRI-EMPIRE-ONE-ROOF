import ast
import hashlib
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts import owner_validation_authorization as auth
from scripts import pr_change_metadata as metadata
from scripts import protected_checkout_scope as scope

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/control-plane.yml"


def workflow_step_blocks():
    # The legacy full audit remains separate from the new scoped PR lane.
    lines = WORKFLOW.read_text().split('\n  scoped_pr:\n', 1)[0].splitlines()
    starts = [i for i, line in enumerate(lines) if re.match(r"^      -\s+", line)]
    return ["\n".join(lines[start:end]) for start, end in zip(starts, starts[1:] + [len(lines)])]


class CICheckoutScopeTests(unittest.TestCase):
    def setUp(self):
        self.workflow = WORKFLOW.read_text()
        self.blocks = workflow_step_blocks()
        self.checkout_blocks = [block for block in self.blocks if re.search(r"uses\s*:\s*actions/checkout@", block)]
        self.assertEqual(len(self.checkout_blocks), 1)
        self.checkout = self.checkout_blocks[0]

    def test_owner_authorized_checkout_has_full_history_and_exact_event_head(self):
        self.assertRegex(self.checkout, r"(?m)^\s*fetch-depth:\s*0\s*$")
        self.assertIn("github.event.pull_request.head.sha || github.sha", self.checkout)
        self.assertNotRegex(self.checkout, r"(?m)^\s*(filter|sparse-checkout):")
        for option in ("persist-credentials", "lfs", "submodules"):
            self.assertRegex(self.checkout, rf"(?m)^\s*{option}:\s*false\s*$")

    def test_precheckout_guard_and_postcheckout_live_binding_are_both_required(self):
        guard = self.blocks[0]
        self.assertIn("Verify checkout scope before fetching", guard)
        self.assertNotRegex(guard, r"(?m)^\s*(if|continue-on-error)\s*:")
        self.assertIn("OWNER", self.blocks[2].upper())
        self.assertIn("owner_validation_authorization.py", self.blocks[2])
        self.assertIn("$GITHUB_ENV", self.blocks[2])
        self.assertEqual(self.blocks[1], self.checkout_blocks[0])
        self.assertIn(str(auth.COMMENT_ID), guard)
        self.assertIn(auth.COMMENT_BODY_SHA256, guard)
        self.assertIn("before == after == expected", guard)
        self.assertIn("merge_sha", guard)
        self.assertIn("head_workflow == running_workflow", guard)
        self.assertIn("GITHUB_WORKFLOW_SHA", guard)
        self.assertIn("CONTROL_PLANE_STOP", guard)
        for name in ("Build tamper-evident status proof manifest", "Verify job-controlled artifact inputs"):
            block = next(block for block in self.blocks if block.startswith("      - name: " + name + "\n"))
            self.assertIn("always() && steps.checkout_authorization.outcome == 'success' && steps.pre_scan_authorization.outcome == 'success'", block)
        self.assertNotRegex(self.workflow, r"(?m)^\s*continue-on-error\s*:")

    def test_precheckout_guard_accepts_only_exact_owner_delegation(self):
        guard = self.blocks[0]
        lines = guard.splitlines()
        start = lines.index("        run: |") + 1
        shell = "\n".join(line[10:] for line in lines[start:])
        repo = auth.REPOSITORY
        head = "a" * 40
        pr = {"number": 64, "state": "open", "head_sha": head, "head_ref": auth.BRANCH,
              "head_repo": repo, "base_ref": "main", "base_repo": repo}
        body = ("Owner-delegated validation authorization and trusted-reviewer attestation, recorded by the agent "
                "on the owner’s behalf from the owner’s explicit Arena instruction. This records the owner’s "
                "attestation and authorizes checks; it does not assert that they passed or claim a separate "
                "independent human review.\n\n" + auth.MARKER + "\n"
                + json.dumps(auth.EXPECTED_DOCUMENT, sort_keys=True, separators=(",", ":")) + "\n")
        comment = {"id": auth.COMMENT_ID, "author": auth.OWNER,
                   "issue_url": f"https://api.github.com/repos/{repo}/issues/64", "body": body}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pr.json").write_text(json.dumps(pr))
            (root / "comment.json").write_text(json.dumps(comment))
            ancestry = {"status": "ahead", "base_sha": auth.INITIAL_HEAD, "merge_sha": auth.INITIAL_HEAD}
            (root / "ancestry.json").write_text(json.dumps(ancestry))
            tree = {"truncated": False, "entries": [{"mode": "100644", "type": "blob", "sha": "c" * 40}]}
            (root / "head-workflow.json").write_text(json.dumps(tree))
            (root / "running-workflow.json").write_text(json.dumps(tree))
            gh = root / "gh"
            gh.write_text("#!/usr/bin/python3\nimport os,sys\nfrom pathlib import Path\n"
                          "p=Path(os.environ['FIXTURE_ROOT']); u=sys.argv[2]\n"
                          "n=('comment.json' if '/issues/comments/' in u else "
                          "'ancestry.json' if '/compare/' in u else "
                          "('head-workflow.json' if os.environ['PR_HEAD'] in u else 'running-workflow.json') "
                          "if '/git/trees/' in u else 'pr.json')\n"
                          "sys.stdout.write((p/n).read_text())\n")
            gh.chmod(0o755)
            env = {"PATH": tmp + ":/usr/bin:/bin", "HOME": tmp, "RUNNER_TEMP": tmp,
                   "FIXTURE_ROOT": tmp, "GITHUB_REPOSITORY": repo, "GITHUB_EVENT_NAME": "pull_request",
                   "GITHUB_REF": "refs/pull/64/merge", "GITHUB_WORKFLOW_SHA": "b" * 40,
                   "PR_NUMBER": "64", "PR_HEAD": head, "PR_HEAD_REF": auth.BRANCH,
                   "PR_HEAD_REPOSITORY": repo, "CONTROL_PLANE_STOP": ""}
            def run(overrides=None):
                return subprocess.run(["bash", "-c", shell], cwd=root, env={**env, **(overrides or {})},
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
            self.assertEqual(run().returncode, 0)
            self.assertNotEqual(run({"PR_NUMBER": "65"}).returncode, 0)
            self.assertNotEqual(run({"PR_HEAD_REF": "other"}).returncode, 0)
            self.assertNotEqual(run({"CONTROL_PLANE_STOP": "yes"}).returncode, 0)
            self.assertNotEqual(run({"CONTROL_PLANE_STOP": "  YeS  "}).returncode, 0)
            ancestry["merge_sha"] = "b" * 40
            (root / "ancestry.json").write_text(json.dumps(ancestry))
            self.assertNotEqual(run().returncode, 0)
            ancestry["merge_sha"] = auth.INITIAL_HEAD
            (root / "ancestry.json").write_text(json.dumps(ancestry))
            tree["entries"][0]["sha"] = "d" * 40
            (root / "running-workflow.json").write_text(json.dumps(tree))
            self.assertNotEqual(run().returncode, 0)
            tree["entries"][0]["sha"] = "c" * 40
            (root / "running-workflow.json").write_text(json.dumps(tree))
            comment["author"] = "not-owner"
            (root / "comment.json").write_text(json.dumps(comment))
            self.assertNotEqual(run().returncode, 0)

    def test_main_full_audit_fails_before_any_checkout_or_api_call(self):
        lines = self.blocks[0].splitlines()
        start = lines.index('        run: |') + 1
        shell = '\n'.join(line[10:] for line in lines[start:])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # A stand-in would leave a marker if a GitHub lookup were made.
            gh = root / 'gh'
            gh.write_text('#!/bin/sh\ntouch "$HOME/unexpected-api-call"\nexit 99\n')
            gh.chmod(0o755)
            for event in ('push', 'schedule', 'workflow_dispatch'):
                env = {'PATH': tmp + ':/usr/bin:/bin', 'HOME': tmp, 'RUNNER_TEMP': tmp,
                       'GITHUB_REPOSITORY': auth.REPOSITORY, 'GITHUB_EVENT_NAME': event,
                       'GITHUB_REF': 'refs/heads/main', 'CONTROL_PLANE_STOP': ''}
                result = subprocess.run(['bash', '-c', shell], cwd=root, env=env,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
                with self.subTest(event=event):
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b'paused before checkout', result.stdout)
                    self.assertFalse((root / 'unexpected-api-call').exists())
                    self.assertFalse((root / '.git').exists())

    def test_historical_source_pins_do_not_claim_checkout_authority(self):
        policy = json.loads((ROOT / "config/reviewed-source-allowlist.json").read_text())
        self.assertEqual(policy["schema_version"], 1)
        for field in ("complete_for_full_validation", "checkout_authorized", "historical_aliases_checked",
                      "separate_binding_verified"):
            self.assertIs(policy[field], False)
        pins = policy["sources"]
        self.assertEqual(len(pins), 20)
        paths = [item["path"] for item in pins]
        self.assertEqual(len(paths), len(set(paths)))
        self.assertTrue({path.casefold() for path in paths}.isdisjoint(
            {path.casefold() for path in scope.EXCLUDED_PATHS}))
        # These are historical candidate pins, not current authorization. Keep
        # them anchored to the owner-approved initial head even as later heads
        # evolve under the separately recorded delegation.
        for item in pins:
            self.assertTrue(metadata._valid_path(item["path"]))
            tree = auth._git(ROOT, "ls-tree", auth.INITIAL_HEAD, "--", item["path"])
            expected = f'{item["mode"]} blob {item["git_oid"]}\t{item["path"]}\n'.encode()
            self.assertEqual(tree.returncode, 0)
            self.assertEqual(tree.stdout, expected)
            blob = auth._git(ROOT, "cat-file", "blob", item["git_oid"])
            self.assertEqual(blob.returncode, 0)
            self.assertEqual(hashlib.sha256(blob.stdout).hexdigest(), item["sha256"])

    def test_no_artifact_upload_and_no_post_checkout_git_transport(self):
        self.assertNotRegex(self.workflow, r"(?i)(?:upload|download)-artifact")
        self.assertRegex(self.workflow, r"(?m)^\s*GIT_ALLOW_PROTOCOL:\s*''\s*$")
        self.assertRegex(self.workflow, r"(?m)^\s*GIT_NO_LAZY_FETCH:\s*'1'\s*$")
        self.assertRegex(self.checkout, r"(?m)^\s*GIT_ALLOW_PROTOCOL:\s*https\s*$")

    def test_validator_main_does_not_perform_uncontrolled_clone_or_history_sweep(self):
        tree = ast.parse((ROOT / "scripts/validate_project.py").read_text())
        main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main")
        literals = {node.value for node in ast.walk(main) if isinstance(node, ast.Constant) and isinstance(node.value, str)}
        self.assertTrue({"clone", "fetch", "checkout", "log", "show", "rev-list", "diff"}.isdisjoint(literals))
        calls = [node for node in ast.walk(main) if isinstance(node, ast.Call)]
        self.assertFalse(any(isinstance(node.func, ast.Attribute) and node.func.attr in ("run", "Popen") for node in calls))


if __name__ == "__main__":
    unittest.main()
