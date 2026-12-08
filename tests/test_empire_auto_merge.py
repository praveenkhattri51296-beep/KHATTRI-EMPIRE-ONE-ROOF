"""The auto-merger must refuse far more often than it agrees.

Every test here represents a way an auto-merge could destroy the repo.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_auto_merge as am  # noqa: E402


def pr(branch="arena/x", state="open", base="main", draft=False, repo=am.REPOSITORY):
    return {"number": 1, "state": state, "draft": draft,
            "head": {"ref": branch, "sha": "a" * 40, "repo": {"full_name": repo}},
            "base": {"ref": base}}


def check(name="scoped-pr", conclusion="success"):
    return {"name": name, "conclusion": conclusion}


class AutoMergeRefusalTests(unittest.TestCase):
    def decide(self, **kw):
        return am.decide(kw.get("pr", pr()), kw.get("checks", [check()]),
                         kw.get("files", [{"filename": "docs/x.md"}]))

    def test_a_clean_pr_is_allowed(self):
        ok, reasons = self.decide()
        self.assertTrue(ok, reasons)

    def test_fork_is_refused(self):
        ok, reasons = self.decide(pr=pr(repo="attacker/fork"))
        self.assertFalse(ok)

    def test_closed_pr_is_refused(self):
        self.assertFalse(self.decide(pr=pr(state="closed"))[0])

    def test_draft_is_refused(self):
        self.assertFalse(self.decide(pr=pr(draft=True))[0])

    def test_wrong_base_is_refused(self):
        self.assertFalse(self.decide(pr=pr(base="dev"))[0])

    def test_unknown_branch_prefix_is_refused(self):
        for branch in ("random/thing", "main", "hotfix/x"):
            with self.subTest(branch=branch):
                self.assertFalse(self.decide(pr=pr(branch=branch))[0])

    def test_failing_check_is_refused(self):
        self.assertFalse(self.decide(checks=[check(conclusion="failure")])[0])

    def test_pending_check_is_refused(self):
        self.assertFalse(self.decide(checks=[check(conclusion="in_progress")])[0])

    def test_no_checks_is_refused(self):
        self.assertFalse(self.decide(checks=[])[0])

    def test_workflow_file_is_refused(self):
        ok, reasons = self.decide(files=[{"filename": ".github/workflows/x.yml"}])
        self.assertFalse(ok)
        self.assertTrue(any("workflow" in r for r in reasons))

    def test_owner_publish_flag_is_refused(self):
        ok, reasons = self.decide(files=[{"filename": "config/toonbaazi-channel-lock.json"}])
        self.assertFalse(ok)
        self.assertTrue(any("publish" in r for r in reasons))

    def test_no_files_is_refused(self):
        self.assertFalse(self.decide(files=[])[0])

    def test_unsupported_check_state_is_not_treated_as_green(self):
        self.assertFalse(self.decide(checks=[check(conclusion="neutral")])[0])

    def test_every_refusal_returns_a_reason(self):
        ok, reasons = self.decide(checks=[check(conclusion="failure")])
        self.assertFalse(ok)
        self.assertTrue(reasons)
        self.assertTrue(all(isinstance(r, str) for r in reasons))


if __name__ == "__main__":
    unittest.main()
