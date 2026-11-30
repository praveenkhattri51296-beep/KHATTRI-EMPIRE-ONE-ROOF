"""A staged dispatch copy is evidence to preserve, never permission to send."""
from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import ch1_dispatch_continuity_gate as gate

SLOT = "S04_NEW"
ROOT_INTENT = f"ch1-dispatch-{SLOT}.intent.json"
ROOT_RESULT = f"ch1-dispatch-{SLOT}.result.json"
KIT_INTENT = f"legal-upload-{SLOT}.intent.json"
KIT_RESULT = f"legal-upload-{SLOT}.result.json"


class DispatchContinuityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="staged-ch1-evidence-")
        self.addCleanup(tmp.cleanup)
        self.stage = Path(tmp.name).resolve()
        for side in ("before", "candidate"):
            for surface in ("root", "kit"):
                (self.stage / side / surface).mkdir(parents=True)

    def both(self, surface, name, raw):
        for side in ("before", "candidate"):
            (self.stage / side / surface / name).write_bytes(raw)

    def audit(self):
        result = gate.audit_staged_copies(self.stage)
        for field in ("cutover_authorized", "publish_authorized", "single_writer_verified",
                      "provider_outcome_verified", "complete_live_history_verified"):
            self.assertIs(result[field], False)
        return result

    def test_exact_empty_copies_are_not_proof_of_unused_slots(self):
        outcome = self.audit()
        self.assertEqual(outcome["state"], "DISPATCH_EMPTY_COPIES_REVIEW_ONLY")
        self.assertIs(outcome["copies_match"], True)
        self.assertEqual(outcome["observed_scheduled_slots"], [])

    def test_observed_root_and_kit_history_for_the_same_slot_never_green(self):
        for surface, name in (("root", ROOT_INTENT), ("root", ROOT_RESULT),
                              ("kit", KIT_INTENT), ("kit", KIT_RESULT)):
            self.both(surface, name, b'{"fixture":"never returned by the audit"}\n')
        result = self.audit()
        self.assertEqual(result["state"], "DISPATCH_CROSS_ROUTE_REVIEW_REQUIRED")
        self.assertEqual(result["overlapping_scheduled_slots"], [SLOT])
        self.assertIs(result["copies_match"], True)
        self.assertNotIn("never returned", json.dumps(result))

    def test_a_matching_intent_and_result_filename_does_not_prove_completion(self):
        self.both("root", ROOT_INTENT, b"opaque claim bytes")
        self.both("root", ROOT_RESULT, b"unbound result bytes")
        result = self.audit()
        self.assertEqual(result["state"], "DISPATCH_COPIES_MATCH_REVIEW_ONLY")
        self.assertIs(result["copies_match"], True)
        self.assertEqual(result["unpaired_scheduled_slots"], [])
        self.assertEqual(result["observed_scheduled_slots"], [SLOT])

    def test_torn_intent_remains_evidence_and_dropping_it_is_detected(self):
        # A claimant can crash after O_EXCL, even before its first byte is written.
        self.both("kit", KIT_INTENT, b"")
        result = self.audit()
        self.assertEqual(result["state"], "DISPATCH_UNPAIRED_REVIEW_REQUIRED")
        self.assertEqual(result["unpaired_scheduled_slots"], [SLOT])
        (self.stage / "candidate" / "kit" / KIT_INTENT).unlink()
        result = self.audit()
        self.assertEqual(result["state"], "DISPATCH_COPY_DIVERGENCE")
        self.assertEqual(result["surfaces"]["kit"]["missing_from_candidate"], 1)
        self.assertEqual(result["observed_scheduled_slots"], [SLOT])
        self.assertEqual((self.stage / "before" / "kit" / KIT_INTENT).read_bytes(), b"")

    def test_changed_bytes_and_candidate_only_history_are_not_continuity(self):
        self.both("root", ROOT_INTENT, b"{}\n")
        (self.stage / "candidate" / "root" / ROOT_INTENT).write_bytes(b"{ }\n")
        (self.stage / "candidate" / "root" / ROOT_RESULT).write_bytes(b"{}\n")
        result = self.audit()
        self.assertEqual(result["state"], "DISPATCH_COPY_DIVERGENCE")
        self.assertIs(result["copies_match"], False)
        self.assertEqual(result["surfaces"]["root"]["changed_in_candidate"], 1)
        self.assertEqual(result["surfaces"]["root"]["candidate_only"], 1)

    def test_legacy_touch_is_compared_without_returning_ids_or_grant_names(self):
        root = {"schema": "khattri-ch1-stock-ledger-v1", "uploads": {SLOT: {
            "video_id": "fixtureRT01", "recorded_at_utc": "2020-01-02T15:00:00Z",
        }}}
        kit = {"authorization_id": "TestGrantDoNotDisclose", "slot_id": SLOT,
               "video_id": "fixtureKT01", "privacy": "private", "uploaded_utc": "2020-01-02T15:00:00+00:00"}
        self.both("root", "ch1-stock-ledger.json", json.dumps(root).encode())
        self.both("kit", "legal-uploads-ledger.jsonl", json.dumps(kit).encode() + b"\r\n")
        outcome = self.audit()
        self.assertEqual(outcome["state"], "DISPATCH_CROSS_ROUTE_REVIEW_REQUIRED")
        self.assertEqual(outcome["overlapping_scheduled_slots"], [SLOT])
        self.assertEqual(outcome["unpaired_scheduled_slots"], [])
        for secret in ("TestGrantDoNotDisclose", "fixtureRT01", "fixtureKT01", str(self.stage)):
            self.assertNotIn(secret, json.dumps(outcome))

    def test_root_legacy_duplicate_provider_identity_requires_review_and_keeps_bytes(self):
        row = {'video_id': 'fixtureRT01', 'recorded_at_utc': '2020-01-02T15:00:00Z'}
        raw = json.dumps({'schema': 'khattri-ch1-stock-ledger-v1',
                          'uploads': {SLOT: row, 'S05_NEW': dict(row)}}).encode()
        self.both('root', 'ch1-stock-ledger.json', raw)
        result = self.audit()
        self.assertEqual(result['state'], 'DISPATCH_LEGACY_REVIEW_REQUIRED')
        self.assertEqual(result['legacy_unverified_surfaces'], ['root'])
        self.assertEqual(result['observed_scheduled_slots'], [])
        self.assertIs(result['copies_match'], True)
        self.assertNotIn('fixtureRT01', json.dumps(result))
        for side in ('before', 'candidate'):
            self.assertEqual((self.stage / side / 'root' / 'ch1-stock-ledger.json').read_bytes(), raw)

    def test_legacy_damage_is_kept_and_does_not_count_as_empty_history(self):
        raw = b'{"schema":"khattri-ch1-stock-ledger-v1","uploads":{},"upl\\u006fads":{}}'
        self.both("root", "ch1-stock-ledger.json", raw)
        self.both("kit", "legal-uploads-ledger.jsonl", b'{"slot_id":"S04_NEW"')
        result = self.audit()
        self.assertEqual(result["state"], "DISPATCH_LEGACY_REVIEW_REQUIRED")
        self.assertIs(result["copies_match"], True)
        self.assertEqual(result["legacy_unverified_surfaces"], ["kit", "root"])
        self.assertEqual((self.stage / "candidate" / "root" / "ch1-stock-ledger.json").read_bytes(), raw)

    def test_future_legacy_row_cannot_be_used_as_observed_slot_evidence(self):
        row = {"authorization_id": "SYNTHETIC", "slot_id": SLOT, "video_id": "fixtureKT01",
               "privacy": "private", "uploaded_utc": "2099-01-02T15:00:00+00:00"}
        self.both("kit", "legal-uploads-ledger.jsonl", json.dumps(row).encode() + b"\n")
        result = self.audit()
        self.assertEqual(result["state"], "DISPATCH_LEGACY_REVIEW_REQUIRED")
        self.assertEqual(result["observed_scheduled_slots"], [])

    def test_ambiguous_or_invalid_legacy_times_preserve_history_without_slot_credit(self):
        for timestamp in ('2020-01-01T00:00:00-00:00', '2020-01-01T00:00:00',
                          '2020-01-01T00:00:00+05:30', '2020-02-30T00:00:00Z'):
            for surface in ('root', 'kit'):
                if surface == 'root':
                    raw = json.dumps({'schema': 'khattri-ch1-stock-ledger-v1', 'uploads': {
                        SLOT: {'video_id': 'abcdefghijk', 'recorded_at_utc': timestamp}}}).encode()
                else:
                    raw = (json.dumps({'slot_id': SLOT, 'video_id': 'abcdefghijk',
                                       'authorization_id': 'synthetic-only', 'privacy': 'private',
                                       'uploaded_utc': timestamp}) + '\n').encode()
                name = gate.LEGACY_NAMES[surface]
                self.both(surface, name, raw)
                with self.subTest(timestamp=timestamp, surface=surface):
                    result = self.audit()
                    self.assertIs(result['copies_match'], True)
                    self.assertEqual(result['state'], 'DISPATCH_LEGACY_REVIEW_REQUIRED')
                    self.assertEqual(result['observed_scheduled_slots'], [])
                    for side in ('before', 'candidate'):
                        self.assertEqual((self.stage / side / surface / name).read_bytes(), raw)
                # Only disposable synthetic fixture paths, never real ledgers.
                for side in ('before', 'candidate'):
                    (self.stage / side / surface / name).unlink()

    def test_staged_history_with_too_many_records_is_refused_before_file_reads(self):
        folder = self.stage / "before" / "root"
        for n in range(gate.MAX_RECORDS_PER_COPY + 1):
            (folder / f"ch1-dispatch-S{n}.intent.json").touch()
        with patch.object(gate, "_read_copy", side_effect=AssertionError("record limit must precede reads")):
            self.assertEqual(self.audit()["state"], "DISPATCH_EVIDENCE_UNVERIFIED")

    def test_unknown_slot_is_counted_and_redacted(self):
        self.both("kit", "legal-upload-NOT_IN_THE_PLAN.intent.json", b"{}")
        outcome = self.audit()
        self.assertEqual(outcome["outside_schedule_slot_count"], 1)
        self.assertEqual(outcome["observed_scheduled_slots"], [])
        self.assertNotIn("NOT_IN_THE_PLAN", json.dumps(outcome))

    def test_non_evidence_files_are_not_opened_or_loaded_as_authority(self):
        summary = self.stage / "before" / "kit" / "legal-uploader-result.json"
        summary.write_bytes(b'{"ok":true,"video_id":"do not read"}')
        with patch.object(gate, "_read_copy", side_effect=AssertionError("opened an unapproved file")):
            result = self.audit()
        self.assertEqual(result["state"], "DISPATCH_EVIDENCE_UNVERIFIED")
        self.assertIsNone(result["copies_match"])
        self.assertEqual(summary.read_bytes(), b'{"ok":true,"video_id":"do not read"}')

    def test_file_links_are_refused_and_preserved(self):
        outside = self.stage / "outside"
        outside.write_bytes(b"never read through receipt link")
        target = self.stage / "before" / "root" / ROOT_INTENT
        try:
            os.link(outside, target)
        except (NotImplementedError, OSError):
            self.skipTest("hard link fixture unavailable here")
        self.assertEqual(self.audit()["state"], "DISPATCH_EVIDENCE_UNVERIFIED")
        self.assertEqual(outside.read_bytes(), b"never read through receipt link")
        self.assertTrue(target.samefile(outside))

    def test_runtime_directory_alias_is_not_a_staged_copy(self):
        target = self.stage / "candidate" / "root"
        target.rmdir()
        try:
            target.symlink_to(self.stage / "before" / "root", target_is_directory=True)
        except (NotImplementedError, OSError):
            self.skipTest("symlink fixture unavailable here")
        self.assertEqual(self.audit()["state"], "DISPATCH_EVIDENCE_UNVERIFIED")
        self.assertTrue(target.is_symlink())

    def test_if_earlier_snapshot_changes_while_later_is_read_hold(self):
        self.both("root", ROOT_INTENT, b"old bytes\n")
        original = gate._read_copy

        def change_baseline(path, *args):
            if path == self.stage / "candidate" / "root" / ROOT_INTENT:
                (self.stage / "before" / "root" / ROOT_INTENT).write_bytes(b"replaced bytes\n")
            return original(path, *args)

        with patch.object(gate, "_read_copy", side_effect=change_baseline):
            self.assertEqual(self.audit()["state"], "DISPATCH_EVIDENCE_UNVERIFIED")

    def test_schedule_drift_after_slot_read_withdraws_copy_observation(self):
        source = self.stage / 'fixture-source'
        schedule = source / gate.SCHEDULE_REL
        schedule.parent.mkdir(parents=True)
        schedule.write_text(json.dumps({'slots':[{'slot_id':SLOT}]}))
        original = gate._known_slots
        def drift():
            observed = original()
            schedule.write_text(json.dumps({'slots':[{'slot_id':'DIFFERENT_SLOT'}]}))
            return observed
        with patch.object(gate, 'ROOT', source), patch.object(gate, '_known_slots', side_effect=drift):
            result = self.audit()
        self.assertEqual(result['state'], 'DISPATCH_EVIDENCE_UNVERIFIED')
        self.assertIsNone(result['copies_match'])
        self.assertNotIn('DIFFERENT_SLOT', json.dumps(result))

    def test_schedule_parent_alias_is_refused_before_schedule_read(self):
        source = self.stage / 'fixture-source';source.mkdir()
        actual = self.stage / 'actual-config';actual.mkdir()
        try:
            (source/'config').symlink_to(actual, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('symlink fixture unavailable here')
        with patch.object(gate, 'ROOT', source), patch.object(gate, '_known_slots', side_effect=AssertionError('must not read aliased schedule')):
            self.assertEqual(self.audit()['state'], 'DISPATCH_EVIDENCE_UNVERIFIED')
        self.assertTrue((source/'config').is_symlink())

    def test_malformed_schedule_is_redacted_and_never_authorizes(self):
        source = self.stage / 'fixture-source'
        schedule = source / gate.SCHEDULE_REL;schedule.parent.mkdir(parents=True)
        variants = [b'{', b'{"slots":[],"slots":[]}', b'{"slots":null}',
                    b'{"slots":[{"slot_id":"S04_NEW"},{"slot_id":"S04_NEW"}]}',
                    b'{"x":'+b'['*5000+b'0'+b']'*5000+b'}']
        with patch.object(gate, 'ROOT', source):
            for raw in variants:
                with self.subTest(size=len(raw)):
                    schedule.write_bytes(raw);result=self.audit()
                    self.assertEqual(result['state'], 'DISPATCH_EVIDENCE_UNVERIFIED')
                    self.assertNotIn(str(schedule), json.dumps(result))

    def test_cli_remains_hold_for_matched_copies_and_redacts_bad_paths(self):
        for folder, expected in ((self.stage, 2), (self.stage / "not-a-copy", 1)):
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(gate.main(["--staging", str(folder)]), expected)
            result = json.loads(stdout.getvalue())
            self.assertFalse(result["cutover_authorized"])
            self.assertNotIn(str(folder), stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
