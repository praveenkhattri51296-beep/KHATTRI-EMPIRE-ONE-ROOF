import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import recovery_delta_gate as gate

ROOT = Path(__file__).resolve().parents[1]


class RecoveryDeltaGateTests(unittest.TestCase):
    def test_actual_committed_delta_is_counted_without_drive_access_or_disclosure(self):
        report, failures = gate.evaluate(ROOT)
        self.assertFalse(failures)
        self.assertTrue(report["ok"])
        self.assertTrue(report["source_is_ancestor"])
        self.assertTrue(report["protected_local_receipt_read"])
        self.assertTrue(report["historical_areas_inspected"])
        self.assertGreater(report["commits_after_backup"], 0)
        self.assertGreater(report["changed_tracked_paths"], 0)
        self.assertRegex(report["delta_manifest_sha256"], r"^[a-f0-9]{64}$")
        self.assertFalse(report["paths_or_contents_disclosed"])
        self.assertFalse(report["protected_drive_read"])
        self.assertFalse(report["cloud_mutation"])
        self.assertFalse(report["backup_refresh_performed"])
        self.assertFalse(report["full_disaster_recovery_proven"])

    def test_stale_backup_requests_only_owner_attention(self):
        report, failures = gate.evaluate(ROOT)
        self.assertFalse(failures)
        self.assertEqual(report["state"], "ATTENTION_BACKUP_REFRESH_OWNER_GATED")
        self.assertTrue(report["owner_attention_required"])
        self.assertFalse(report["backup_commit_is_current"])


class SyntheticRecoveryDeltaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.git("init", "-q")
        (self.root / "fixture-private-name.txt").write_text("synthetic private fixture\n")
        self.git("add", "fixture-private-name.txt")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture base")
        source = self.git("rev-parse", "HEAD")
        (self.root / "fixture-private-name.txt").write_text("synthetic replacement fixture\n")
        self.git("add", "fixture-private-name.txt")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture successor")
        self.contract = {
            "version": 1, "backup_receipt": gate.RECEIPT_PATH, "expected_source_commit": source,
            "report_policy": dict(gate.POLICY), "required_statuses": sorted(gate.STATUSES),
            "owner_attention_threshold_commits": 1,
            "boundaries": {"cloud_mutation": False, "automatic_upload": False},
        }
        self.contract_path = self.root / "config/recovery-delta-contract.json"
        self.receipt_path = self.root / gate.RECEIPT_PATH
        self.contract_path.parent.mkdir(parents=True)
        self.receipt_path.parent.mkdir(parents=True)
        self.contract_path.write_text(json.dumps(self.contract))
        self.receipt_path.write_text(json.dumps({"source_commit": source, "private_fixture": "fixture-secret-value"}))

    def git(self, *args):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.temp.name,
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
               "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": ""}
        return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=self.root,
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              check=True).stdout.decode().strip()

    def test_synthetic_delta_proves_ancestry_without_disclosing_path_or_receipt(self):
        report, failures = gate.evaluate(self.root)
        self.assertFalse(failures)
        self.assertTrue(report["source_is_ancestor"])
        self.assertEqual(report["commits_after_backup"], 1)
        self.assertEqual(report["changed_tracked_paths"], 1)
        self.assertEqual(report["state"], "ATTENTION_BACKUP_REFRESH_OWNER_GATED")
        encoded = json.dumps(report)
        for private in ("fixture-private-name.txt", "fixture-secret-value", "synthetic replacement fixture"):
            self.assertNotIn(private, encoded)
        output = io.StringIO()
        with patch.object(gate, "ROOT", self.root), patch.object(gate, "evaluate", return_value=(report, failures)), \
             contextlib.redirect_stdout(output):
            self.assertEqual(gate.main(), 0)
        self.assertNotIn("fixture-secret-value", output.getvalue())

    def test_tampered_receipt_source_and_boundaries_fail_closed(self):
        self.receipt_path.write_text(json.dumps({"source_commit": "0" * 40}))
        report, failures = gate.evaluate(self.root)
        self.assertTrue(failures)
        self.assertFalse(report["ok"])
        self.assertEqual(report["state"], "BLOCKED")
        self.contract["boundaries"]["cloud_mutation"] = True
        self.contract_path.write_text(json.dumps(self.contract))
        report, failures = gate.evaluate(self.root)
        self.assertTrue(failures)
        self.assertFalse(report["protected_local_receipt_read"])

    def test_symlinked_or_duplicate_receipt_is_rejected(self):
        self.receipt_path.write_text('{"source_commit":"x","source_commit":"y"}')
        self.assertFalse(gate.evaluate(self.root)[0]["ok"])
        self.receipt_path.unlink()
        target = self.root / "fixture-receipt.json"; target.write_text('{}')
        self.receipt_path.symlink_to(target)
        self.assertFalse(gate.evaluate(self.root)[0]["ok"])

    def test_rename_with_arbitrary_path_bytes_and_mode_is_accounted_for_privately(self):
        source = self.contract["expected_source_commit"]
        self.git("checkout", source, "--", "fixture-private-name.txt")
        name = "fixture\nprivate\tname.txt"
        self.git("mv", "fixture-private-name.txt", name)
        (self.root / name).chmod(0o755)
        self.git("add", "--", name)
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture rename and mode")
        report, failures = gate.evaluate(self.root)
        self.assertFalse(failures)
        self.assertEqual(report["status_counts"], {"R": 1})
        before = gate._tree(self.root, source)[b"fixture-private-name.txt"]
        after = gate._tree(self.root, self.git("rev-parse", "HEAD"))[os.fsencode(name)]
        self.assertEqual(before[2], after[2])
        self.assertEqual((before[0], after[0]), (b"100644", b"100755"))
        self.assertNotIn(name, json.dumps(report))
        self.assertNotEqual(gate._frame(b"a\nb") + gate._frame(b"c"),
                            gate._frame(b"a") + gate._frame(b"b\nc"))

    def test_symlinked_parent_directory_is_rejected(self):
        state = self.root / "state"; moved = self.root / "fixture-state"
        state.rename(moved); state.symlink_to(moved, target_is_directory=True)
        report, failures = gate.evaluate(self.root)
        self.assertTrue(failures)
        self.assertFalse(report["protected_local_receipt_read"])

    def test_head_change_during_history_check_fails_closed(self):
        original = gate._git
        seen = []
        def changing_head(root, *args):
            result = original(root, *args)
            if args[:1] == ("rev-parse",):
                seen.append(None)
                if len(seen) == 2:
                    return subprocess.CompletedProcess(args, 0, stdout=b"b" * 40 + b"\n")
            return result
        with patch.object(gate, "_git", side_effect=changing_head):
            report, failures = gate.evaluate(self.root)
        self.assertTrue(failures)
        self.assertFalse(report["ok"])

    def test_history_unavailable_fails_without_private_diagnostics(self):
        with patch.object(gate, "_git", side_effect=OSError("fixture-secret-value")):
            report, failures = gate.evaluate(self.root)
        self.assertTrue(failures)
        self.assertFalse(report["ok"])
        self.assertNotIn("fixture-secret-value", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
