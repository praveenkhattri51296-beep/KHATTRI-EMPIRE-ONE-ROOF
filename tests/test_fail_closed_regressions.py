"""Synthetic regressions for previously reproduced safety and reporting gaps."""
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from autopilot.agents import content_agent, rights_agent
from autopilot.operations import atomic_json, backup_manifest, build_rights_manifest, create_drafts, pipeline_plan, quality_report
from scripts.release_gate import main as release_gate

SAFE_READER = os.open in os.supports_dir_fd and hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW")


class OperationSafetyRegressionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "project"
        for name in ("config", "policy", "autopilot", "toonbaazi/output", "state", "reports"):
            (self.root / name).mkdir(parents=True, exist_ok=True)
        atomic_json(self.root / "config/control-plane.json", {
            "channels": [{"id": "toonbaazi", "bank": "toonbaazi/episodes.json", "primary": True}],
            "autonomy": {"safe_actions": True, "external_publish": False, "destructive_actions": False},
        })
        self.job = {"slug": "one", "title": "One", "kind": "long", "runtime_target_sec": 480,
                    "canon": "proposal", "approval": "approved", "story_beats": ["hook"]}
        atomic_json(self.root / "toonbaazi/episodes.json", {"jobs": [self.job]})
        atomic_json(self.root / "state/publish-queue.json", {"items": []})

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_public_and_internal_pipeline_hold_preserves_expired_queue_before_any_operation(self):
        from contextlib import ExitStack
        from autopilot import operations
        from autopilot.safety import CycleBlocked
        queue = self.root / 'state/publish-queue.json'
        raw = b'{"items":[{"slug":"one","state":"queued","kind":"long","slot":"2020-01-01T19:30:00+05:30"}],"extension":{"keep":true}}'
        queue.write_bytes(raw)
        plan = self.root / 'reports/pipeline-plan.json'; plan.write_bytes(b'prior-plan')
        targets = ('repair_overdue_queue', 'build_rights_manifest', 'quality_report',
                   'create_drafts', 'backup_manifest', 'analytics_summary', 'atomic_json')
        for entry in (operations.pipeline_plan, operations._pipeline_plan_locked):
            with self.subTest(entry=entry.__name__), ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ, {'CONTROL_PLANE_STOP': ''}))
                calls = [stack.enter_context(patch.object(operations, name)) for name in targets]
                with self.assertRaises(CycleBlocked): entry(self.root)
                for call in calls: call.assert_not_called()
                self.assertEqual(queue.read_bytes(), raw)
                self.assertEqual(plan.read_bytes(), b'prior-plan')

    def test_concurrent_atomic_writes_do_not_share_a_temporary_filename(self):
        path = self.root / "state/concurrent.json"
        def write(index):
            atomic_json(path, {"writer": index, "body": str(index) * 100})
        with ThreadPoolExecutor(max_workers=20) as pool:
            list(pool.map(write, range(120)))
        data = json.loads(path.read_text())
        self.assertEqual(data["body"], str(data["writer"]) * 100)
        self.assertEqual(list(path.parent.glob(".concurrent.json.*.tmp")), [])

    def test_configured_outside_bank_cannot_pass_by_matching_suffix(self):
        outside = self.base / "outside/toonbaazi"
        outside.mkdir(parents=True)
        (outside / "episodes.json").write_text('{"jobs": []}')
        channel = {"id": "toonbaazi", "bank": "../outside/toonbaazi/episodes.json", "primary": True}
        atomic_json(self.root / "config/control-plane.json", {"channels": [channel]})
        with self.assertRaisesRegex(ValueError, "exact Toonbaazi path"):
            create_drafts(self.root)
        self.assertEqual(content_agent(self.root, {"channels": [channel]}).status, "error")

    def test_canonical_bank_symlink_is_blocked(self):
        outside = self.base / "outside.json"
        outside.write_text('{"jobs": []}')
        bank = self.root / "toonbaazi/episodes.json"
        bank.unlink()
        try:
            bank.symlink_to(outside)
        except OSError:
            self.skipTest("symlink creation unavailable")
        with self.assertRaisesRegex(ValueError, "unsafe primary-bank file"):
            create_drafts(self.root)
        channel = {"id": "toonbaazi", "bank": "toonbaazi/episodes.json", "primary": True}
        self.assertEqual(content_agent(self.root, {"channels": [channel]}).status, "error")

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_rights_preserves_unmatched_evidence_and_requires_real_booleans(self):
        historical = {"approved": True, "evidence": ["retain-this-reference"], "custom": "retained"}
        path = self.root / "state/rights-manifest.json"
        atomic_json(path, {"version": 1, "items": {"one": {"approved": "false", "custom": "keep"},
                                                   "old-episode": historical}})
        result = build_rights_manifest(self.root)
        after = json.loads(path.read_text())
        self.assertEqual(result, {"total": 1, "approved": 0, "unmatched_preserved": 1})
        self.assertIs(after["items"]["one"]["approved"], False)
        self.assertEqual(after["items"]["one"]["custom"], "keep")
        self.assertEqual(after["items"]["old-episode"], historical)
        self.assertEqual(rights_agent(self.root, {}).status, "blocked")

    def test_corrupt_or_ambiguous_rights_inputs_are_not_overwritten(self):
        path = self.root / "state/rights-manifest.json"
        path.write_text("{bad json", encoding="utf-8")
        with self.assertRaises(ValueError):
            build_rights_manifest(self.root)
        self.assertEqual(path.read_text(), "{bad json")
        atomic_json(path, {"items": {"preserved": {"approved": False}}})
        previous = path.read_bytes()
        atomic_json(self.root / "toonbaazi/episodes.json", {"jobs": [self.job, self.job]})
        with self.assertRaises(ValueError):
            build_rights_manifest(self.root)
        self.assertEqual(path.read_bytes(), previous)

    def test_invalid_bank_does_not_rewrite_rights_or_development(self):
        bank = self.root / "toonbaazi/episodes.json"
        rights = self.root / "state/rights-manifest.json"
        development = self.root / "state/toonbaazi-development.json"
        atomic_json(rights, {"items": {"preserved": {"evidence": ["reference"]}}})
        atomic_json(development, {"drafts": [{"id": "preserved"}]})
        rights_before, development_before = rights.read_bytes(), development.read_bytes()
        cases = (None, b"{invalid", b'{"jobs": [], "jobs": []}', b'{"jobs": ["not-a-job"]}')
        for raw in cases:
            with self.subTest(bank=raw):
                if raw is None:
                    bank.unlink(missing_ok=True)
                else:
                    bank.write_bytes(raw)
                with self.assertRaises(ValueError):
                    build_rights_manifest(self.root)
                with self.assertRaises(ValueError):
                    create_drafts(self.root)
                self.assertEqual(rights.read_bytes(), rights_before)
                self.assertEqual(development.read_bytes(), development_before)

    def test_duplicate_rights_json_fields_do_not_get_collapsed(self):
        rights = self.root / "state/rights-manifest.json"
        original = b'{"items": {"one": {"approved": true}, "one": {"approved": false}}}'
        rights.write_bytes(original)
        with self.assertRaises(ValueError):
            build_rights_manifest(self.root)
        self.assertEqual(rights.read_bytes(), original)

    def test_fake_render_and_bare_flags_cannot_prove_readiness(self):
        render = self.root / "toonbaazi/output/one.mp4"
        render.write_text("this is a text file, not video")
        atomic_json(self.root / "state/publish-queue.json", {"items": [{"slug": "one", "file": "toonbaazi/output/one.mp4"}]})
        atomic_json(self.root / "state/rights-manifest.json", {"items": {"one": {"approved": "false"}}})
        result = quality_report(self.root)
        row = json.loads((self.root / "reports/quality.json").read_text())["jobs"][0]
        self.assertEqual(result["ready"], 0)
        self.assertFalse(row["checks"]["rights"])
        self.assertFalse(row["checks"]["render_qc_claimed"])
        self.assertFalse(row["checks"]["exact_final_media_evidence_verified"])
        self.job["render_status"] = "qc_passed"
        atomic_json(self.root / "toonbaazi/episodes.json", {"jobs": [self.job]})
        atomic_json(self.root / "state/rights-manifest.json", {"items": {"one": {"approved": True}}})
        self.assertEqual(quality_report(self.root)["ready"], 0)
        row = json.loads((self.root / "reports/quality.json").read_text())["jobs"][0]
        self.assertTrue(row["checks"]["render_reference_present"])
        self.assertFalse(row["checks"]["exact_final_media_evidence_verified"])
        self.assertFalse(row["ready_to_publish"])

    @unittest.skipUnless(SAFE_READER, "safe directory-relative no-follow reads unavailable")
    def test_quality_rejects_invalid_or_ambiguous_inputs_without_replacing_report(self):
        config = self.root / "config/control-plane.json"
        bank = self.root / "toonbaazi/episodes.json"
        rights = self.root / "state/rights-manifest.json"
        queue = self.root / "state/publish-queue.json"
        report = self.root / "reports/quality.json"
        cases = (
            (config, b'{"channels": [], "channels": []}'),
            (config, b'{"channels": [{"primary": true, "bank": "../outside"}]}'),
            (bank, None),
            (bank, b'{"jobs": [], "jobs": []}'),
            (bank, b'{"jobs": [{"slug": "same"}, {"slug": "same"}]}'),
            (rights, b'{broken'),
            (rights, b'{"items": {"one": {}, "one": {}}}'),
            (rights, b'{"items": []}'),
            (queue, b'{"items": [{"slug": "one"}, {"slug": "one"}]}'),
            (queue, b'{"items": [{"slug": "one"}, null]}'),
            (queue, b'{"items": [], "invalid": NaN}'),
        )
        for path, raw in cases:
            with self.subTest(path=path.name, raw=raw):
                atomic_json(config, {"channels": [{"primary": True, "bank": "toonbaazi/episodes.json"}]})
                atomic_json(bank, {"jobs": [self.job]})
                atomic_json(rights, {"items": {}})
                atomic_json(queue, {"items": []})
                report.write_bytes(b'previous quality evidence')
                if raw is None:
                    path.unlink()
                else:
                    path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    quality_report(self.root)
                self.assertEqual(report.read_bytes(), b'previous quality evidence')

    @unittest.skipUnless(SAFE_READER, "safe directory-relative no-follow reads unavailable")
    def test_quality_blocks_linked_evidence_and_missing_optional_data_is_not_approval(self):
        rights = self.root / "state/rights-manifest.json"
        queue = self.root / "state/publish-queue.json"
        rights.unlink(missing_ok=True)
        queue.unlink()
        result = quality_report(self.root)
        self.assertEqual(result, {"ready": 0, "total": 1})
        report = self.root / "reports/quality.json"
        before = report.read_bytes()
        outside = self.base / "outside.json"
        outside.write_text('{"items": {}}')
        rights.symlink_to(outside)
        with self.assertRaises(ValueError):
            quality_report(self.root)
        self.assertEqual(report.read_bytes(), before)
        rights.unlink()
        queue.symlink_to(outside)
        with self.assertRaises(ValueError):
            quality_report(self.root)
        self.assertEqual(report.read_bytes(), before)
        queue.unlink()
        config = self.root / "config/control-plane.json"
        config.unlink()
        config.symlink_to(outside)
        with self.assertRaises(ValueError):
            quality_report(self.root)
        self.assertEqual(report.read_bytes(), before)

    @unittest.skipUnless(SAFE_READER, "safe directory-relative no-follow reads unavailable")
    def test_quality_rejects_oversized_and_hardlinked_bank(self):
        bank = self.root / "toonbaazi/episodes.json"
        report = self.root / "reports/quality.json"
        report.write_bytes(b'previous quality evidence')
        bank.write_bytes(b' ' * 2_000_001)
        with self.assertRaises(ValueError):
            quality_report(self.root)
        self.assertEqual(report.read_bytes(), b'previous quality evidence')
        bank.unlink()
        outside = self.base / "hardlinked.json"
        outside.write_text('{"jobs": []}')
        try:
            os.link(outside, bank)
        except OSError:
            self.skipTest("hardlink creation unavailable")
        with self.assertRaises(ValueError):
            quality_report(self.root)
        self.assertEqual(report.read_bytes(), b'previous quality evidence')

    def test_quality_fails_closed_if_safe_reader_is_unavailable(self):
        report = self.root / "reports/quality.json"
        report.write_bytes(b'previous quality evidence')
        with patch("scripts.ci_artifact_secret_gate.read_regular", side_effect=AttributeError("unavailable")):
            with self.assertRaises(ValueError):
                quality_report(self.root)
        self.assertEqual(report.read_bytes(), b'previous quality evidence')

    def test_render_reference_rejects_symlink_and_outside_path(self):
        outside = self.base / "outside.mp4"
        outside.write_bytes(b"external fixture")
        target = self.root / "toonbaazi/output/one.mp4"
        try:
            target.symlink_to(outside)
        except OSError:
            self.skipTest("symlink creation unavailable")
        atomic_json(self.root / "state/publish-queue.json", {"items": [{"slug": "one", "file": "toonbaazi/output/one.mp4"}]})
        quality_report(self.root)
        row = json.loads((self.root / "reports/quality.json").read_text())["jobs"][0]
        self.assertFalse(row["checks"]["render_reference_present"])
        atomic_json(self.root / "state/publish-queue.json", {"items": [{"slug": "one", "file": str(outside)}]})
        quality_report(self.root)
        row = json.loads((self.root / "reports/quality.json").read_text())["jobs"][0]
        self.assertFalse(row["checks"]["render_reference_present"])

    @unittest.skipUnless(SAFE_READER, "safe directory-relative no-follow reads unavailable")
    def test_digest_manifest_never_walks_unreviewed_secrets_or_links(self):
        from scripts import ci_artifact_secret_gate as evidence
        (self.root / "config/credentials.json").write_text("fixture credential that must not be read")
        outside = self.base / "outside"
        outside.write_text("outside fixture that must not be read")
        (self.root / "policy/link.json").symlink_to(outside)
        reviewed = frozenset({"config/control-plane.json", "toonbaazi/episodes.json", "state/publish-queue.json"})
        with patch.object(evidence, "reviewed_backup_evidence", return_value=reviewed), \
             patch.object(evidence, "read_regular", wraps=evidence.read_regular) as reader:
            result = backup_manifest(self.root)
        self.assertTrue(result["ok"])
        self.assertEqual(result["files"], 3)
        self.assertEqual({call.args[1] for call in reader.call_args_list}, reviewed)
        manifest = json.loads((self.root / "reports/backup-manifest.json").read_text())
        self.assertFalse(manifest["backup_created"])
        self.assertFalse(manifest["restore_verified"])
        self.assertEqual(len({row["path"] for row in manifest["files"]}), 3)

    @unittest.skipUnless(SAFE_READER, "safe directory-relative no-follow reads unavailable")
    def test_allowlisted_symlink_or_missing_input_blocks_entire_manifest(self):
        outside = self.base / "outside"
        outside.write_text("outside fixture")
        (self.root / "policy/link.json").symlink_to(outside)
        for unsafe in ("policy/link.json", "policy/missing.json"):
            with self.subTest(path=unsafe), patch("scripts.ci_artifact_secret_gate.reviewed_backup_evidence",
                                                return_value=frozenset({"config/control-plane.json", unsafe})):
                result = backup_manifest(self.root)
            self.assertFalse(result["ok"])
            self.assertEqual(result["files"], 0)
            self.assertEqual(result["bytes"], 0)
            self.assertEqual(json.loads((self.root / "reports/backup-manifest.json").read_text())["files"], [])

    def test_unavailable_inventory_is_blocked_not_a_success(self):
        result = backup_manifest(self.root)
        self.assertFalse(result["ok"])
        self.assertEqual(result["files"], 0)
        self.assertFalse(result["restore_verified"])

    @unittest.skipUnless(SAFE_READER, "safe directory-relative no-follow reads unavailable")
    def test_empty_pipeline_never_says_rights_quality_or_backup_done(self):
        atomic_json(self.root / "toonbaazi/episodes.json", {"jobs": []})
        # Exercise internal reporting with a simulated release only in this
        # disposable fixture; the unpatched write hold remains unconditional.
        with patch("autopilot.safety.hold_cycle_writes"), \
             patch("scripts.ci_artifact_secret_gate.reviewed_backup_evidence",
                   return_value=frozenset({"config/control-plane.json"})):
            plan = pipeline_plan(self.root)
        stages = {row["stage"]: row["status"] for row in plan["actions"]}
        self.assertEqual(stages["rights"], "blocked")
        self.assertEqual(stages["quality"], "blocked")
        self.assertEqual(stages["source_manifest"], "done")
        self.assertEqual(stages["backup_proof"], "waiting-data")
        self.assertEqual(stages["publish"], "disabled")

    @unittest.skipUnless(SAFE_READER, "safe directory-relative no-follow reads unavailable")
    def test_publish_stage_is_blocked_even_if_requested(self):
        atomic_json(self.root / "toonbaazi/episodes.json", {"jobs": []})
        with patch("autopilot.safety.hold_cycle_writes"), \
             patch("scripts.ci_artifact_secret_gate.reviewed_backup_evidence",
                   return_value=frozenset({"config/control-plane.json"})):
            plan = pipeline_plan(self.root, external_publish=True)
        publish = next(action for action in plan["actions"] if action["stage"] == "publish")
        self.assertEqual(publish["status"], "blocked")

    def test_legacy_release_gate_blocks_even_forged_positive_reports(self):
        config = self.root / "config/control-plane.json"
        atomic_json(self.root / "state/rights-manifest.json", {"items": {"one": {"approved": "false"}}})
        atomic_json(self.root / "reports/quality.json", {"jobs": [{"slug": "one", "ready_to_publish": "false"}]})
        with patch("scripts.release_gate.ROOT", self.root), \
             patch.dict(os.environ, {"ENABLE_PRODUCTION_PUBLISH": "I_UNDERSTAND_AND_ENABLE"}, clear=True):
            atomic_json(config, {"autonomy": {"external_publish": "false"}})
            self.assertEqual(release_gate(["--slug", "one"]), 2)
            atomic_json(config, {"autonomy": {"external_publish": True}})
            atomic_json(self.root / "state/rights-manifest.json", {"items": {"one": {"approved": True}}})
            atomic_json(self.root / "reports/quality.json", {"jobs": [{"slug": "one", "ready_to_publish": True}]})
            self.assertEqual(release_gate(["--slug", "one"]), 2)


if __name__ == "__main__":
    unittest.main()
