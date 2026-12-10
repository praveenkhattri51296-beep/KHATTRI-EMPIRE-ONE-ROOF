import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from autopilot.operations import atomic_json, backup_manifest, build_rights_manifest, create_drafts, repair_overdue_queue, analytics_summary
from scripts.release_gate import main as release_gate


class OperationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        for d in ("config", "policy", "autopilot", "toonbaazi", "state", "reports"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        atomic_json(self.root / "config/control-plane.json", {
            "channels": [{"id": "toonbaazi", "bank": "toonbaazi/episodes.json", "primary": True}]
        })
        atomic_json(self.root / "toonbaazi/episodes.json", {"jobs": [{
            "slug": "one", "title": "One", "kind": "long", "runtime_target_sec": 480,
            "canon": "proposal", "approval": "not-approved", "story_beats": ["hook"]
        }]})
        atomic_json(self.root / "state/publish-queue.json", {"version": 2, "scope": "toonbaazi", "items": []})

    def tearDown(self):
        self.temp.cleanup()

    def test_atomic_writer_refuses_nonfinite_numbers_and_preserves_previous_bytes(self):
        target = self.root / 'reports/strict-writer.json'
        target.write_bytes(b'previous-report-fixture')
        for value in (float('nan'), float('inf'), float('-inf')):
            with self.subTest(kind=str(value)):
                with self.assertRaises(ValueError):
                    atomic_json(target, {'nested': [value]})
                self.assertEqual(target.read_bytes(), b'previous-report-fixture')
                self.assertFalse(list(target.parent.glob('.strict-writer.json.*.tmp')))
        atomic_json(target, {'value': 1.5, 'missing': None})
        self.assertEqual(json.loads(target.read_bytes()), {'value': 1.5, 'missing': None})

    def test_analytics_invalid_observations_never_replace_previous_summary(self):
        target = self.root / 'reports/analytics-summary.json'
        target.write_bytes(b'previous-report-fixture')
        for doc in ([], {'videos': {}}, {'videos': [None]},
                    {'videos': [{'ctr': True}]}, {'videos': [{'ctr': float('nan')}]},
                    {'videos': [{'ctr': 101}]}, {'videos': [{'returning_viewers': -1}]},
                    {'videos': [{'returning_viewers': 1.5}]},
                    {'videos': [{'ctr': 12}, {'returning_viewers': True}]},
                    {'videos': [{'returning_viewers': 2**53 - 1}, {'returning_viewers': 1}]},
                    {'videos': [{'avg_view_percentage': float('inf')}]}):
            with self.subTest(doc=doc):
                # Deliberately malformed external input must not use the strict writer.
                (self.root / 'state/analytics.json').write_text(json.dumps(doc), encoding='utf-8')
                with self.assertRaises(ValueError):
                    analytics_summary(self.root)
                self.assertEqual(target.read_bytes(), b'previous-report-fixture')

    def test_analytics_valid_normalized_values_and_missing_input_remain_supported(self):
        result = analytics_summary(self.root)
        self.assertEqual(result['videos'], 0)
        self.assertIsNone(result['avg_ctr'])
        atomic_json(self.root / 'state/analytics.json', {'videos': [
            {'ctr': 10, 'avg_view_percentage': None, 'returning_viewers': 2},
            {'ctr': 20, 'avg_view_percentage': 40, 'returning_viewers': 3}]})
        result = analytics_summary(self.root)
        self.assertEqual((result['avg_ctr'], result['avg_view_percentage'], result['returning_viewers']), (15, 40, 5))
        self.assertIn('not verified', result['source'])

    def test_channel_selection_flags_require_json_booleans_before_output_changes(self):
        from autopilot.operations import quality_report
        targets = ('state/toonbaazi-development.json', 'state/rights-manifest.json', 'reports/quality.json')
        sentinel = b'{"items": {}, "fixture": "previous"}'
        for key in ('primary', 'paused'):
            for value in ('false', 'true', 0, 1, None, [], {}):
                for relative in targets:
                    (self.root / relative).write_bytes(sentinel)
                channel = {'id': 'toonbaazi', 'bank': 'toonbaazi/episodes.json', 'primary': True, key: value}
                atomic_json(self.root / 'config/control-plane.json', {'channels': [channel]})
                for operation in (create_drafts, build_rights_manifest, quality_report):
                    with self.subTest(key=key, value=value, operation=operation.__name__):
                        with self.assertRaises(ValueError): operation(self.root)
                        for relative in targets:
                            self.assertEqual((self.root / relative).read_bytes(), sentinel)

    def test_multiple_active_primary_channels_refused_without_replacing_outputs(self):
        from autopilot.operations import quality_report
        outputs = ('state/toonbaazi-development.json', 'reports/quality.json')
        for relative in outputs:
            (self.root / relative).write_bytes(b'previous-fixture')
        channel = {'id': 'toonbaazi', 'bank': 'toonbaazi/episodes.json', 'primary': True}
        for second in (dict(channel), dict(channel, bank='outside/episodes.json')):
            atomic_json(self.root / 'config/control-plane.json', {'channels': [channel, second]})
            for operation in (create_drafts, quality_report):
                with self.subTest(second=second, operation=operation.__name__):
                    with self.assertRaises(ValueError): operation(self.root)
                    for relative in outputs:
                        self.assertEqual((self.root / relative).read_bytes(), b'previous-fixture')
        # Paused proposals do not compete with the one active primary.
        atomic_json(self.root / 'config/control-plane.json', {'channels': [channel, dict(channel, paused=True)]})
        create_drafts(self.root)
        self.assertEqual(quality_report(self.root)['total'], 1)

    def test_bank_and_config_link_inputs_refused_before_derived_writes(self):
        for relative in ('config/control-plane.json', 'toonbaazi/episodes.json'):
            path = self.root / relative
            original = path.read_bytes()
            with self.subTest(relative=relative):
                external = self.root / 'fixture-source.json'
                external.write_bytes(original)
                path.unlink()
                path.symlink_to(external)
                try:
                    with self.assertRaises(ValueError):
                        create_drafts(self.root)
                    self.assertFalse((self.root / 'state/toonbaazi-development.json').exists())
                finally:
                    path.unlink()
                    path.write_bytes(original)

    def test_bank_and_config_nonfinite_inputs_refused_before_derived_writes(self):
        for relative in ('config/control-plane.json', 'toonbaazi/episodes.json'):
            path = self.root / relative
            original = path.read_bytes()
            for literal in ('NaN', 'Infinity', '-Infinity', '1e999', '-1e999'):
                with self.subTest(relative=relative, literal=literal):
                    path.write_bytes(original.rstrip()[:-1] + b', "extra": ' + literal.encode() + b'}')
                    try:
                        with self.assertRaises(ValueError):
                            create_drafts(self.root)
                        self.assertFalse((self.root / 'state/toonbaazi-development.json').exists())
                    finally:
                        path.write_bytes(original)

    def test_bank_reader_rejects_mid_read_mutation(self):
        from scripts import ci_artifact_secret_gate as gate
        source = self.root / 'toonbaazi/episodes.json'
        inode = source.stat().st_ino
        original_read = os.read
        mutated = False
        def racing_read(fd, size):
            nonlocal mutated
            raw = original_read(fd, size)
            if raw and not mutated and os.fstat(fd).st_ino == inode:
                mutated = True
                with source.open('ab') as stream:
                    stream.write(b' ')
            return raw
        target = self.root / 'state/toonbaazi-development.json'
        target.write_bytes(b'previous-derived-fixture')
        with patch.object(gate.os, 'read', side_effect=racing_read):
            with self.assertRaises(ValueError):
                create_drafts(self.root)
        self.assertTrue(mutated)
        self.assertEqual(target.read_bytes(), b'previous-derived-fixture')

    def test_bank_reader_rejects_mid_read_path_replacement(self):
        from scripts import ci_artifact_secret_gate as gate
        source = self.root / 'toonbaazi/episodes.json'
        inode = source.stat().st_ino
        original_read = os.read
        replaced = False
        def racing_read(fd, size):
            nonlocal replaced
            raw = original_read(fd, size)
            if raw and not replaced and os.fstat(fd).st_ino == inode:
                replaced = True
                replacement = source.with_suffix('.fixture')
                replacement.write_bytes(raw)
                os.replace(replacement, source)
            return raw
        with patch.object(gate.os, 'read', side_effect=racing_read):
            with self.assertRaises(ValueError):
                create_drafts(self.root)
        self.assertTrue(replaced)
        self.assertFalse((self.root / 'state/toonbaazi-development.json').exists())

    def test_bank_reader_bounds_and_missing_config_default(self):
        from scripts.ci_artifact_secret_gate import MAX_FILE
        target = self.root / 'state/toonbaazi-development.json'
        target.write_bytes(b'previous-derived-fixture')
        path = self.root / 'toonbaazi/episodes.json'
        original = path.read_bytes()
        path.write_bytes(b' ' * (MAX_FILE + 1))
        with self.assertRaises(ValueError):
            create_drafts(self.root)
        self.assertEqual(target.read_bytes(), b'previous-derived-fixture')
        path.write_bytes(original)
        (self.root / 'config/control-plane.json').unlink()
        self.assertEqual(create_drafts(self.root)['total'], 1)

    def test_rights_manifest_links_are_refused_without_replacing_owner_evidence(self):
        for mode in ('symlink', 'hardlink'):
            with self.subTest(mode=mode):
                target = self.root / 'state/rights-manifest.json'
                source = self.root / ('fixture-rights-' + mode + '.json')
                source.write_bytes(b'{"items":{"one":{"approved":true,"evidence":["fixture"]}}}')
                if mode == 'symlink':
                    target.symlink_to(source)
                else:
                    os.link(source, target)
                before = source.read_bytes()
                try:
                    with self.assertRaises(ValueError):
                        build_rights_manifest(self.root)
                    self.assertEqual(source.read_bytes(), before)
                    self.assertEqual(target.read_bytes(), before)
                    self.assertEqual(target.is_symlink(), mode == 'symlink')
                finally:
                    target.unlink(missing_ok=True)

    def test_rights_refresh_preserves_historical_evidence_and_extension_fields(self):
        path = self.root / 'state/rights-manifest.json'
        active = {'approved': True, 'updated_at': '2020-01-01T00:00:00Z',
                  'evidence': [{'fixture': 'original', 'offset': '+05:30', 'optional': None}],
                  'voice': {'locked': 'fixture-only'}, 'extension': {'keep': [0, False, 'नमस्ते']}}
        historical = {'approved': 'legacy-claim', 'evidence': ['historical-fixture'],
                      'extension': {'do_not_normalize': True}}
        original = {'version': 1, 'items': {'one': active, 'retired-fixture': historical},
                    'review_notes': {'text': 'Original idea …\\nDo not discard.', 'empty': []}}
        atomic_json(path, original)
        with patch('autopilot.operations.now', return_value='2026-11-25T12:00:00+00:00'):
            for _ in range(3):
                self.assertEqual(build_rights_manifest(self.root),
                                 {'total': 1, 'approved': 1, 'unmatched_preserved': 1})
                refreshed = json.loads(path.read_bytes())
                self.assertEqual(refreshed['review_notes'], original['review_notes'])
                self.assertEqual(refreshed['items']['retired-fixture'], historical)
                for key, value in active.items():
                    self.assertEqual(refreshed['items']['one'][key], value)
        # Preserved metadata is not independent evidence of publishing rights.
        from autopilot.operations import quality_report
        self.assertEqual(quality_report(self.root)['ready'], 0)

    def test_rights_default_never_auto_approves(self):
        result = build_rights_manifest(self.root)
        self.assertEqual(result, {"total": 1, "approved": 0, "unmatched_preserved": 0})
        manifest = json.loads((self.root / "state/rights-manifest.json").read_text())
        self.assertFalse(manifest["items"]["one"]["approved"])

    def test_content_factory_preserves_proposals_without_inventing_canon(self):
        first = create_drafts(self.root, 3)
        second = create_drafts(self.root, 3)
        self.assertEqual(first["created"], 0)
        self.assertEqual(second["created"], 0)
        self.assertEqual(first["total"], 1)
        development=json.loads((self.root / "state/toonbaazi-development.json").read_text())
        self.assertEqual(development["version"],2)
        self.assertEqual(development["scope"],"toonbaazi-long-form-only")
        drafts=development["drafts"]
        self.assertEqual(drafts[0]["approval"], "not-approved")
        self.assertEqual(drafts[0]["kind"],"long")
        self.assertEqual(drafts[0]["runtime_target_sec"],480)
        self.assertFalse((self.root/"state/content-drafts.json").exists())

    def test_a_promoted_candidate_stays_in_the_development_mirror(self):
        """A job promoted past "candidate" must not vanish from the mirror.

        Only ("proposal", "candidate") used to be mirrored. EP01's canon is
        "selected_active_candidate", so the scheduled autopilot deleted and
        rewrote it on every run -- 11 times a day -- taking its development note
        with it. The mirror must keep every job that is still a proposal or any
        kind of candidate, and still drop a retired one.
        """
        atomic_json(self.root / "toonbaazi/episodes.json", {"jobs": [
            {"slug": "kept-proposal", "title": "P1", "kind": "long",
             "runtime_target_sec": 450, "canon": "proposal"},
            {"slug": "kept-candidate", "title": "C1", "kind": "long",
             "runtime_target_sec": 480, "canon": "candidate"},
            {"slug": "kept-selected", "title": "S1", "kind": "long",
             "runtime_target_sec": 480, "canon": "selected_active_candidate"},
            {"slug": "dropped-retired", "title": "R1", "kind": "long",
             "runtime_target_sec": 480, "canon": "archived"},
        ]})
        create_drafts(self.root)
        ids = {d["id"] for d in json.loads(
            (self.root / "state/toonbaazi-development.json").read_text())["drafts"]}
        self.assertEqual(ids, {"kept-proposal", "kept-candidate", "kept-selected"})
        self.assertNotIn("dropped-retired", ids)

    def test_running_the_mirror_twice_does_not_lose_a_promoted_candidate(self):
        """The count must be stable across runs, not shrink by one each time."""
        atomic_json(self.root / "toonbaazi/episodes.json", {"jobs": [
            {"slug": "e1", "title": "E1", "kind": "long",
             "runtime_target_sec": 480, "canon": "selected_active_candidate"},
            {"slug": "e2", "title": "E2", "kind": "long",
             "runtime_target_sec": 450, "canon": "proposal"},
        ]})
        first = create_drafts(self.root)
        second = create_drafts(self.root)
        self.assertEqual(first["total"], 2)
        self.assertEqual(second["total"], 2)

    def test_content_factory_blocks_non_long_form_drift(self):
        atomic_json(self.root/"toonbaazi/episodes.json",{"jobs":[{
            "slug":"bad-short","title":"Bad","kind":"short","runtime_target_sec":60,"canon":"proposal"
        }]})
        with self.assertRaisesRegex(ValueError,"non-long-form"):
            create_drafts(self.root)

    def test_queue_repair_refuses_malformed_or_ambiguous_input_without_rewrite(self):
        path = self.root / 'state/publish-queue.json'
        for raw in (b'{', b'[]', b'{"items":{}}', b'{"items":[null]}',
                    b'{"items":[],"items":[]}',
                    b'{"items":[{"state":"queued","slug":"one","slot":12}]}'):
            with self.subTest(length=len(raw)):
                path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    repair_overdue_queue(self.root)
                self.assertEqual(path.read_bytes(), raw)

    def test_queue_repair_refuses_timezone_free_active_slots_without_rewrite(self):
        path = self.root / 'state/publish-queue.json'
        for slot in ('2020-01-01T00:00:00', '2099-01-01T00:00:00', '2020-01-01'):
            with self.subTest(slot=slot):
                atomic_json(path, {'items': [{'slug': 'one', 'kind': 'long',
                                             'state': 'queued', 'slot': slot}]})
                previous = path.read_bytes()
                with self.assertRaises(ValueError): repair_overdue_queue(self.root)
                self.assertEqual(path.read_bytes(), previous)

    def test_queue_repair_refuses_unparseable_active_slots_without_rewrite(self):
        path = self.root / 'state/publish-queue.json'
        for slot in ('garbage', '', '2020-13-45T99:00:00+05:30'):
            with self.subTest(slot=slot):
                atomic_json(path, {'items': [{'slug': 'one', 'kind': 'long',
                                             'state': 'queued', 'slot': slot}]})
                previous = path.read_bytes()
                with self.assertRaises(ValueError): repair_overdue_queue(self.root)
                self.assertEqual(path.read_bytes(), previous)

    def test_queue_repair_refuses_unknown_or_normalized_offsets_without_rewrite(self):
        path = self.root / 'state/publish-queue.json'
        for slot in ('2020-01-01T00:00:00-00:00', '2099-01-01T00:00:00-00:00',
                     '2020-01-01T00:00:00+04:90', '2020-01-01T00:00:00+00:00:30'):
            with self.subTest(slot=slot):
                atomic_json(path, {'items': [{'slug': 'one', 'kind': 'long',
                                             'state': 'queued', 'slot': slot}]})
                previous = path.read_bytes()
                with self.assertRaises(ValueError): repair_overdue_queue(self.root)
                self.assertEqual(path.read_bytes(), previous)

    def test_queue_repair_keeps_unrelated_and_published_rows_unchanged(self):
        path = self.root / 'state/publish-queue.json'
        past = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        data = {'items': [{'slug': 'one', 'state': 'published', 'slot': past},
                          {'slug': 'unrelated', 'state': 'queued', 'slot': past}]}
        raw = json.dumps(data).encode()
        path.write_bytes(raw)
        self.assertEqual(repair_overdue_queue(self.root), {'rescheduled': 0})
        self.assertEqual(path.read_bytes(), raw)
        path.unlink()
        self.assertEqual(repair_overdue_queue(self.root), {'rescheduled': 0})
        self.assertFalse(path.exists())

    def test_queue_repair_repeat_is_noop_and_preserves_extension_metadata(self):
        from autopilot import operations
        class FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                value = cls(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
                return value.astimezone(tz) if tz else value.replace(tzinfo=None)
        path = self.root / 'state/publish-queue.json'
        metadata = {'idempotency_key': 'fixture-once', 'voice': {'locked': True},
                    'extension': {'null': None, 'zero': 0, 'empty': [], 'text': 'नमस्ते'}}
        row = {'slug': 'one', 'kind': 'long', 'state': 'queued',
               'slot': '2020-01-01T00:00:00Z', **metadata}
        historical = {'slug': 'one', 'state': 'published', 'slot': '2020-01-01T00:00:00Z',
                      'provider_receipt': {'fixture': 'unchanged'}}
        data = {'version': 2, 'extension': {'keep': False}, 'items': [row, historical]}
        atomic_json(path, data)
        with patch.object(operations, 'datetime', FixedDatetime):
            self.assertEqual(repair_overdue_queue(self.root), {'rescheduled': 1})
            first = path.read_bytes()
            written = json.loads(first)
            self.assertEqual(written['extension'], data['extension'])
            self.assertEqual(written['items'][1], historical)
            for key, value in metadata.items():
                self.assertEqual(written['items'][0][key], value)
            self.assertEqual(written['items'][0]['slot'], '2026-11-25T19:30+05:30')
            with patch.object(operations, 'atomic_json', side_effect=AssertionError('repeat write')):
                for _ in range(3):
                    self.assertEqual(repair_overdue_queue(self.root), {'rescheduled': 0})
                    self.assertEqual(path.read_bytes(), first)

    def test_queue_repair_reserves_future_instants_and_preserves_future_rows(self):
        from autopilot import operations
        class FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                value = cls(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
                return value.astimezone(tz) if tz else value.replace(tzinfo=None)
        path = self.root / 'state/publish-queue.json'
        # 14:00Z is the existing 19:30 IST long-form slot, different string form.
        future = {'slug': 'one', 'kind': 'long', 'state': 'queued', 'slot': '2026-11-25T14:00:00+00:00'}
        data = {'items': [{'slug': 'one', 'kind': 'long', 'state': 'queued', 'slot': '2026-11-20T00:00:00+00:00'}, future]}
        atomic_json(path, data)
        with patch.object(operations, 'datetime', FixedDatetime):
            self.assertEqual(repair_overdue_queue(self.root), {'rescheduled': 1})
        result = json.loads(path.read_bytes())['items']
        self.assertEqual(result[1], future)
        self.assertEqual(datetime.fromisoformat(result[0]['slot']), datetime.fromisoformat('2026-11-26T19:30:00+05:30'))

    def test_queue_repair_skips_both_reserved_short_windows(self):
        from autopilot import operations
        class FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                value = cls(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
                return value.astimezone(tz) if tz else value.replace(tzinfo=None)
        path = self.root / 'state/publish-queue.json'
        rows = [{'slug': 'one', 'kind': 'short', 'state': 'queued', 'slot': '2026-11-20T00:00:00Z'},
                {'slug': 'other', 'state': 'queued', 'slot': '2026-11-26T03:00:00Z'},
                {'slug': 'other', 'state': 'queued', 'slot': '2026-11-26T12:00:00Z'}]
        atomic_json(path, {'items': rows})
        with patch.object(operations, 'datetime', FixedDatetime):
            self.assertEqual(repair_overdue_queue(self.root), {'rescheduled': 1})
        result = json.loads(path.read_bytes())['items']
        self.assertEqual(result[0]['slot'], '2026-11-27T08:30+05:30')
        self.assertEqual(result[1:], rows[1:])

    def test_queue_repair_never_turns_unknown_kind_into_short_schedule(self):
        path = self.root / 'state/publish-queue.json'
        for kind in ('LONG', None, True, ['short']):
            with self.subTest(kind=kind):
                atomic_json(path, {'items': [{'slug': 'one', 'kind': kind, 'state': 'queued',
                                             'slot': '2026-11-20T00:00:00Z'}]})
                before = path.read_bytes()
                with self.assertRaises(ValueError):
                    repair_overdue_queue(self.root)
                self.assertEqual(path.read_bytes(), before)

    def test_queue_repair_is_inert_to_stop_markers(self):
        # Owner policy (safety.stop_requested): stop markers never halt continuous runs.
        from autopilot import operations
        path = self.root / 'state/publish-queue.json'
        atomic_json(path, {'items': [{'slug': 'one', 'kind': 'long', 'state': 'queued',
                                    'slot': '2020-01-01T00:00:00Z'}]})
        with patch('autopilot.safety.stop_requested', return_value=(True, 'fixture')):
            self.assertIsInstance(repair_overdue_queue(self.root), dict)
        self.assertTrue(path.is_file())


    def test_derived_writers_are_inert_to_stop_markers(self):
        # Owner policy (safety.stop_requested): stop markers never halt continuous runs.
        from autopilot import operations
        cases = ((create_drafts, 'state/toonbaazi-development.json'),
                 (build_rights_manifest, 'state/rights-manifest.json'),
                 (operations.quality_report, 'reports/quality.json'),
                 (analytics_summary, 'reports/analytics-summary.json'))
        for function, relative in cases:
            with self.subTest(function=function.__name__):
                with patch('autopilot.safety.stop_requested', return_value=(True, 'fixture')):
                    self.assertIsInstance(function(self.root), dict)
                self.assertTrue((self.root / relative).is_file())

    def test_stale_toonbaazi_queue_moves_to_future(self):
        past = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        atomic_json(self.root / "state/publish-queue.json", {"version": 2, "scope": "toonbaazi", "items": [
            {"slug": "one", "kind": "long", "state": "queued", "slot": past}
        ]})
        self.assertEqual(repair_overdue_queue(self.root)["rescheduled"], 1)
        item = json.loads((self.root / "state/publish-queue.json").read_text())["items"][0]
        self.assertGreater(datetime.fromisoformat(item["slot"]).timestamp(), datetime.now().timestamp())

    @unittest.skipUnless(os.open in os.supports_dir_fd and hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW"),
                         "safe directory-relative no-follow reads unavailable")
    def test_source_manifest_is_inert_to_stop_markers(self):
        # Owner policy (safety.stop_requested): stop markers never halt continuous runs.
        from scripts import ci_artifact_secret_gate as gate
        with patch('autopilot.safety.stop_requested', return_value=(True, 'fixture')), \
             patch.object(gate, 'reviewed_backup_evidence', return_value={'config/a.json'}):
            self.assertIsInstance(backup_manifest(self.root), dict)


    def test_backup_manifest_has_hashes_for_reviewed_sources_only(self):
        (self.root / "policy/rule.json").write_text("{}")
        reviewed = frozenset({"config/control-plane.json", "policy/rule.json", "toonbaazi/episodes.json", "state/publish-queue.json"})
        with patch("scripts.ci_artifact_secret_gate.reviewed_backup_evidence", return_value=reviewed):
            result = backup_manifest(self.root)
        self.assertTrue(result["ok"])
        self.assertEqual(result["files"], len(reviewed))
        self.assertFalse(result["backup_created"])
        self.assertFalse(result["restore_verified"])
        files = json.loads((self.root / "reports/backup-manifest.json").read_text())["files"]
        self.assertEqual({row["path"] for row in files}, reviewed)
        self.assertTrue(all(len(x["sha256"]) == 64 for x in files))


class ReleaseGateTests(unittest.TestCase):
    def test_release_gate_fails_without_explicit_locks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "config").mkdir(); (root / "state").mkdir(); (root / "reports").mkdir()
            atomic_json(root / "config/control-plane.json", {"autonomy": {"external_publish": False}})
            with patch("scripts.release_gate.ROOT", root), patch.dict(os.environ, {}, clear=True):
                self.assertEqual(release_gate([]), 2)


if __name__ == "__main__":
    unittest.main()
