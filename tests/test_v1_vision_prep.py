import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import v1_vision_prep as prep


class VisionPrepTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for relative in prep.SOURCES.values():
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((prep.ROOT / relative).read_bytes())
        for label, relative in prep.MIRRORS.items():
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((self.root / prep.SOURCES[label]).read_bytes())
        self.env = patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""})
        self.env.start()
        self.addCleanup(self.env.stop)

    def modify(self, label, change):
        path = self.root / prep.SOURCES[label]
        document = json.loads(path.read_text())
        change(document)
        path.write_text(json.dumps(document))
        if label in prep.MIRRORS:
            (self.root / prep.MIRRORS[label]).write_bytes(path.read_bytes())

    def test_uninspectable_stop_holds_before_reading_sources(self):
        with patch.object(Path, 'lstat', side_effect=PermissionError('synthetic-private-path')), \
             patch.object(prep, '_read_source') as read:
            self.assertTrue(prep.stopped(self.root))
            with self.assertRaisesRegex(prep.PrepHeld, '^STOP active$'):
                prep.build_snapshot(self.root)
        read.assert_not_called()

    def test_special_file_refused_without_open(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("FIFO unavailable")
        fifo = self.root / "fixture.fifo"
        os.mkfifo(fifo)
        with patch.object(Path, "open", side_effect=AssertionError("must not open FIFO")):
            with self.assertRaisesRegex(prep.PrepHeld, "non-regular"):
                prep._read_source(fifo)

    def test_source_replaced_at_open_is_refused_without_blocking(self):
        for replacement in ('symlink', 'fifo'):
            if replacement == 'fifo' and not hasattr(os, 'mkfifo'):
                continue
            with self.subTest(replacement=replacement):
                source = self.root / ('open-race-' + replacement + '.json')
                source.write_bytes(b'{}')
                outside = self.root / ('other-' + replacement + '.json')
                outside.write_bytes(b'{"private":"do-not-read"}')
                real_open = os.open
                def replace_before_open(path, flags, *args, **kwargs):
                    if replacement == 'fifo':
                        self.assertTrue(flags & os.O_NONBLOCK, 'FIFO open must never block')
                    if hasattr(os, 'O_NOFOLLOW'):
                        self.assertTrue(flags & os.O_NOFOLLOW)
                    source.unlink()
                    if replacement == 'symlink':
                        source.symlink_to(outside)
                    else:
                        os.mkfifo(source)
                    return real_open(path, flags, *args, **kwargs)
                with patch.object(prep.os, 'open', side_effect=replace_before_open) as opened:
                    with self.assertRaises(prep.PrepHeld):
                        prep._read_source(source)
                    opened.assert_called_once()
                self.assertEqual(outside.read_bytes(), b'{"private":"do-not-read"}')

    def test_hardlinked_source_refused(self):
        source = self.root / prep.SOURCES["mesh"]
        try:
            os.link(source, self.root / "fixture-hardlink.json")
        except (OSError, NotImplementedError):
            self.skipTest("hardlink unavailable")
        with self.assertRaisesRegex(prep.PrepHeld, "linked source"):
            prep.build_snapshot(self.root)

    def test_replaced_path_after_descriptor_read_holds(self):
        source = self.root / prep.SOURCES['mesh']
        replacement = self.root / 'replacement-fixture.json'
        replacement.write_bytes(source.read_bytes())
        real_fstat = os.fstat
        calls = []
        def replaced_after_read(fd):
            info = real_fstat(fd)
            calls.append(True)
            if len(calls) == 2:
                replacement.replace(source)
            return info
        with patch.object(prep.os, 'fstat', side_effect=replaced_after_read):
            with self.assertRaisesRegex(prep.PrepHeld, 'source changed'):
                prep._read_source(source)
        self.assertEqual(len(calls), 2)
        self.assertTrue(source.is_file())

    def test_changed_open_identity_holds(self):
        source = self.root / prep.SOURCES["mesh"]
        other = self.root / prep.SOURCES["episodes"]
        with patch.object(prep.os, "fstat", return_value=other.stat()):
            with self.assertRaisesRegex(prep.PrepHeld, "changed during open"):
                prep._read_source(source)

    def test_source_mutation_during_read_holds(self):
        source = self.root / prep.SOURCES["mesh"]
        before = source.stat()
        changed = self.root / "changed-fixture.json"
        changed.write_bytes(b"changed")
        with patch.object(prep.os, "fstat", side_effect=[before, changed.stat()]):
            with self.assertRaisesRegex(prep.PrepHeld, "changed during read"):
                prep._read_source(source)

    def test_source_io_failure_is_sanitized(self):
        source = self.root / prep.SOURCES["mesh"]
        with patch.object(prep.os, "open", side_effect=PermissionError("private-path-detail")):
            with self.assertRaises(prep.PrepHeld) as caught:
                prep._read_source(source)
        self.assertEqual(str(caught.exception), "source unavailable or invalid")
        self.assertNotIn("private-path-detail", str(caught.exception))

    def test_overflowing_json_numbers_hold(self):
        source = self.root / prep.SOURCES["episodes"]
        original = source.read_bytes()
        for token in ("1e9999", "-1e9999"):
            with self.subTest(token=token):
                raw = original.decode().rstrip()
                source.write_text(raw[:-1] + ', "unprojected": ' + token + '}')
                with self.assertRaisesRegex(prep.PrepHeld, "non-finite JSON number"):
                    prep.build_snapshot(self.root)

    def test_oversized_json_integer_yields_sanitized_hold_without_traceback(self):
        import contextlib
        import io
        import sys
        if not hasattr(sys, 'set_int_max_str_digits'):
            self.skipTest('interpreter has no JSON integer conversion limit')
        previous_limit = sys.get_int_max_str_digits()
        try:
            sys.set_int_max_str_digits(4300)
            source = self.root / prep.SOURCES['episodes']
            original = source.read_bytes().rstrip()
            for sign in ('', '-'):
                with self.subTest(sign=sign):
                    raw = original[:-1] + b', "unprojected_integer": ' + sign.encode() + b'9' * 5000 + b'}'
                    source.write_bytes(raw)
                    with self.assertRaisesRegex(prep.PrepHeld, '^source unavailable or invalid$'):
                        prep.build_snapshot(self.root)
                    build = prep.build_snapshot
                    with patch.object(prep, 'build_snapshot', side_effect=lambda: build(self.root)), \
                         contextlib.redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(prep.main(), 2)
                    report = json.loads(output.getvalue())
                    self.assertEqual(report['state'], 'HOLD')
                    self.assertEqual(report['reason'], 'source unavailable or invalid')
                    self.assertIs(report['execution_authorized'], False)
                    self.assertNotIn('999999', output.getvalue())
                    self.assertEqual(source.read_bytes(), raw)
        finally:
            sys.set_int_max_str_digits(previous_limit)

    def test_finite_json_numbers_remain_supported(self):
        self.modify("episodes", lambda d: d.update(unprojected=1.25, finite_integer=10 ** 100))
        result = prep.build_snapshot(self.root)
        self.assertEqual(result["state"], "PREP_ONLY_HOLD")
        self.assertEqual(result['source_contracts_not_execution'][prep.SOURCES['episodes']]['finite_integer'],
                         10 ** 100)

    def test_non_finite_constants_hold_even_in_unprojected_fields(self):
        path = self.root / prep.SOURCES["episodes"]
        original = path.read_bytes()
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(token=token):
                document = json.loads(original)
                raw = json.dumps(document)
                path.write_text(raw[:-1] + ', "unprojected": ' + token + '}')
                with self.assertRaisesRegex(prep.PrepHeld, "non-finite"):
                    prep.build_snapshot(self.root)
        path.write_bytes(original)

    def test_current_projection_is_non_authoritative(self):
        result = prep.build_snapshot(self.root)
        self.assertEqual(result["state"], "PREP_ONLY_HOLD")
        self.assertEqual(len(result["source_pins"]), 11)
        self.assertIsNone(result["vision_completion_percent"])
        self.assertEqual(result["release_credit"], 0)
        for field in ("execution_authorized", "external_mutation_authorized",
                      "manual_owner_task_assigned", "all_historical_sources_reviewed"):
            self.assertIs(result[field], False)
        for stage in result["episode_sequence_not_execution_queue"]:
            self.assertFalse(stage["advance_authorized"])
            self.assertFalse(stage["evidence_verified"])

    def test_empty_episode_sequence_is_held_without_rewriting_contract(self):
        self.modify('episodes', lambda doc: doc.update(stages=[]))
        path = self.root / prep.SOURCES['episodes']; before = path.read_bytes()
        with self.assertRaisesRegex(prep.PrepHeld, '^missing or malformed source section$'):
            prep.build_snapshot(self.root)
        self.assertEqual(path.read_bytes(), before)

    def test_episode_projection_preserves_complete_source_stage_contract_without_authorizing_it(self):
        extra = {'timezone': 'Asia/Kolkata', 'slot': '2026-11-25T19:30:00+05:30',
                 'voice': {'speaker': 'fixture-only', 'rate': 0.95},
                 'media': {'fps': '24000/1001', 'audio_hz': 44100},
                 'script': 'Exact punctuation: …!? नमस्ते',
                 'idempotency': {'key': 'fixture', 'retry': 0}, 'optional': None}
        self.modify('episodes', lambda doc: doc['stages'][0].update(
            {'extension': extra, 'advance_authorized': True, 'evidence_verified': True}))
        path = self.root / prep.SOURCES['episodes']; before = path.read_bytes()
        source = json.loads(before)
        result = prep.build_snapshot(self.root)
        for row, stage in zip(result['episode_sequence_not_execution_queue'], source['stages']):
            self.assertEqual(row['source_stage_contract'], stage)
            self.assertEqual(row['required_evidence_labels'], stage['required_evidence'])
            self.assertIs(row['advance_authorized'], False)
            self.assertIs(row['evidence_verified'], False)
        self.assertEqual(path.read_bytes(), before)
        self.assertIs(result['execution_authorized'], False)
        self.assertIs(result['external_mutation_authorized'], False)
        self.assertIsNone(result['vision_completion_percent'])

    def test_projection_preserves_all_source_contract_details_without_granting_authority(self):
        extra = {'schedule': {'timezone': 'Asia/Kolkata', 'window': ['19:30', '22:00']},
                 'idempotency': {'retry': 0, 'key': 'preserve:exact'},
                 'voice': {'rate': 0.90, 'pitch_ratio': 0.98},
                 'media': {'fps': '24000/1001', 'audio_hz': 44100},
                 'script': 'Do not trim: …!? नमस्ते\n  exact spacing  ',
                 'execution_authorized': True, 'nested': [None, False, {'unknown': 'keep'}]}
        for label in prep.SOURCES:
            self.modify(label, lambda doc: doc.update(unprojected_extension=copy.deepcopy(extra)))
        before = {relative: (self.root / relative).read_bytes()
                  for relative in (*prep.SOURCES.values(), *prep.MIRRORS.values())}
        result = prep.build_snapshot(self.root)
        expected = {relative: json.loads(before[relative]) for relative in prep.SOURCES.values()}
        self.assertEqual(result['source_contracts_not_execution'], expected)
        self.assertEqual(json.loads(json.dumps(result))['source_contracts_not_execution'], expected)
        self.assertIs(result['execution_authorized'], False)
        self.assertIs(result['external_mutation_authorized'], False)
        self.assertIsNone(result['vision_completion_percent'])
        self.assertEqual(result['release_credit'], 0)
        self.assertEqual(before, {relative: (self.root / relative).read_bytes() for relative in before})

    def test_kit_policy_mirrors_match_exact_bytes(self):
        result = prep.build_snapshot(self.root)
        self.assertTrue(result["root_kit_policy_bytes_match"])
        self.assertEqual(len(result["kit_mirror_pins"]), 9)
        for label, relative in prep.MIRRORS.items():
            self.assertEqual(result["kit_mirror_pins"][relative],
                             result["source_pins"][prep.SOURCES[label]])

    def test_kit_mirror_drift_or_absence_holds(self):
        for relative in prep.MIRRORS.values():
            path = self.root / relative
            original = path.read_bytes()
            for content in (b'{}', None):
                if content is None:
                    path.unlink()
                else:
                    path.write_bytes(content)
                with self.subTest(relative=relative, content=content):
                    with self.assertRaises(prep.PrepHeld):
                        prep.build_snapshot(self.root)
                path.write_bytes(original)

    def test_mirror_symlink_refused_even_if_bytes_match(self):
        path = self.root / prep.MIRRORS["mesh"]
        path.unlink()
        try:
            path.symlink_to(self.root / prep.SOURCES["mesh"])
        except (OSError, NotImplementedError):
            self.skipTest("symlink unavailable")
        with self.assertRaises(prep.PrepHeld):
            prep.build_snapshot(self.root)

    def test_existing_ch1_asset_identity_contract_is_preserved_not_approved(self):
        from scripts.ch1_launch_schedule_gate import ASSETS_REL
        result = prep.build_snapshot(self.root)
        relative = ASSETS_REL.as_posix()
        self.assertIn(relative, result['source_pins'])
        original = json.loads((prep.ROOT / relative).read_bytes())
        self.assertEqual(result['source_contracts_not_execution'][relative], original)
        self.assertIn('kit-source-v11.23/app/' + relative, result['kit_mirror_pins'])
        self.assertIs(result['execution_authorized'], False)
        self.assertIs(result['external_mutation_authorized'], False)
        self.assertEqual(result['release_credit'], 0)
        for invalid in (True, 1.0, 2, None):
            with self.subTest(schema=invalid):
                self.modify('ch1_assets', lambda d: d.update(schema=invalid))
                with self.assertRaisesRegex(prep.PrepHeld, 'unsupported source schema'):
                    prep.build_snapshot(self.root)

    def test_all_builder_policies_are_covered_without_changing_release_list(self):
        from tools.build_laptop_kit import MIRRORED_POLICY_RELS
        self.assertTrue(set(MIRRORED_POLICY_RELS).issubset(set(prep.SOURCES.values())))
        mirrored = {prep.SOURCES[label] for label in prep.MIRRORS}
        self.assertTrue(set(MIRRORED_POLICY_RELS).issubset(mirrored))

    def test_cli_from_unrelated_directory(self):
        import subprocess
        import sys
        result = subprocess.run([sys.executable, str(prep.ROOT / "scripts/v1_vision_prep.py")],
                                cwd=self.root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["state"], "PREP_ONLY_HOLD")
        self.assertFalse(report["execution_authorized"])

    def test_naming_summary_keeps_aliases_without_authorizing_cleanup(self):
        naming = prep.build_snapshot(self.root)["naming_contract_not_observed_cloud_layout"]
        self.assertEqual(naming["display_name"], "KHATTRI SUPREME V1")
        self.assertEqual(naming["legacy_kit_wrapper"], "Khattri-Sovereign-Core-v11")
        self.assertFalse(naming["rename_delete_or_trash_authorized"])
        self.assertTrue(naming["protected_folder_labels"])

    def test_naming_conflicts_hold(self):
        source = self.root / prep.SOURCES["naming"]
        original = source.read_bytes()
        for key in ("name", "order", "folder_id"):
            source.write_bytes(original)
            self.modify("naming", lambda d: d["drive"]["layout"][1].update(
                {key: d["drive"]["layout"][0][key]}))
            with self.subTest(key=key), self.assertRaises(prep.PrepHeld):
                prep.build_snapshot(self.root)

    def test_naming_safety_or_identity_changes_hold(self):
        source = self.root / prep.SOURCES["naming"]
        original = source.read_bytes()
        changes = [lambda d: d.update(canonical_display_name="another system"),
                   lambda d: d["kit"].update(legacy_wrapper="discard old kit"),
                   lambda d: d["retention"].update(protected=[])]
        changes += [lambda d, key=key: d["boundaries"].update({key: True})
                    for key in json.loads(original)["boundaries"]]
        for change in changes:
            source.write_bytes(original)
            self.modify("naming", change)
            with self.assertRaises(prep.PrepHeld):
                prep.build_snapshot(self.root)

    def test_deterministic_snapshot(self):
        self.assertEqual(prep.build_snapshot(self.root), prep.build_snapshot(self.root))

    def test_source_change_changes_hash(self):
        before = prep.build_snapshot(self.root)
        self.modify("autonomy", lambda d: d.update(name="updated label"))
        after = prep.build_snapshot(self.root)
        self.assertNotEqual(before["source_pins"], after["source_pins"])

    def test_stop_before_source_read(self):
        (self.root / "STOP").touch()
        with patch.object(Path, "open", side_effect=AssertionError("read")):
            with self.assertRaises(prep.PrepHeld):
                prep.build_snapshot(self.root)

    def test_environment_stop(self):
        with patch.dict(os.environ, {"CONTROL_PLANE_STOP": " true "}):
            with self.assertRaises(prep.PrepHeld):
                prep.build_snapshot(self.root)

    def test_stop_between_sources_prevents_next_read(self):
        with patch.object(prep, "stopped", side_effect=[False, False, True]), \
                patch.object(prep, "_read_source", wraps=prep._read_source) as read:
            with self.assertRaisesRegex(prep.PrepHeld, "STOP active"):
                prep.build_snapshot(self.root)
        self.assertEqual(read.call_count, 1)

    def test_stop_before_mirrors_prevents_mirror_reads(self):
        states = [False] * (1 + len(prep.SOURCES)) + [True]
        with patch.object(prep, "stopped", side_effect=states), \
                patch.object(prep, "_read_source", wraps=prep._read_source) as read:
            with self.assertRaisesRegex(prep.PrepHeld, "STOP active"):
                prep.build_snapshot(self.root)
        self.assertEqual(read.call_count, len(prep.SOURCES))

    def test_late_contract_or_mirror_drift_withdraws_snapshot(self):
        read = prep._read_source
        trigger = self.root / list(prep.MIRRORS.values())[-1]
        for relative in (prep.SOURCES['autonomy'], prep.MIRRORS['autonomy']):
            target = self.root / relative
            original = target.read_bytes()
            fired = False

            def read_then_change(path):
                nonlocal fired
                raw = read(path)
                if path == trigger and not fired:
                    fired = True
                    target.write_bytes(original + b'\n')
                return raw

            with self.subTest(source=relative), patch.object(prep, '_read_source', side_effect=read_then_change):
                with self.assertRaisesRegex(prep.PrepHeld, 'source changed before snapshot'):
                    prep.build_snapshot(self.root)
            target.write_bytes(original)

    def test_stop_during_final_readback_withdraws_snapshot(self):
        read = prep._read_source
        calls = 0
        initial_reads = len(prep.SOURCES) + len(prep.MIRRORS)

        def read_then_stop(path):
            nonlocal calls
            raw = read(path)
            calls += 1
            if calls == initial_reads + 1:
                os.environ['CONTROL_PLANE_STOP'] = 'stop'
            return raw

        with patch.object(prep, '_read_source', side_effect=read_then_stop):
            with self.assertRaisesRegex(prep.PrepHeld, 'STOP active'):
                prep.build_snapshot(self.root)
        self.assertEqual(calls, initial_reads + 1)

    def test_stop_rechecked(self):
        with patch.object(prep, "stopped", side_effect=[False, True]):
            with self.assertRaises(prep.PrepHeld):
                prep.build_snapshot(self.root)

    def test_missing_source(self):
        (self.root / prep.SOURCES["mesh"]).unlink()
        with self.assertRaises(prep.PrepHeld):
            prep.build_snapshot(self.root)

    def test_linked_source(self):
        source = self.root / prep.SOURCES["mesh"]
        destination = self.root / "other.json"
        source.rename(destination)
        try:
            source.symlink_to(destination)
        except (OSError, NotImplementedError):
            self.skipTest("symlink unavailable")
        with self.assertRaises(prep.PrepHeld):
            prep.build_snapshot(self.root)

    def test_duplicate_or_invalid_json(self):
        source = self.root / prep.SOURCES["mesh"]
        for content in ('{"version":1,"version":1}', '{bad', '[]'):
            source.write_text(content)
            with self.subTest(content=content), self.assertRaises(prep.PrepHeld):
                prep.build_snapshot(self.root)

    def test_deeply_nested_json_holds_without_uncaught_recursion(self):
        source = self.root / prep.SOURCES["episodes"]
        source.write_text('{"unprojected":' + '[' * 5000 + '0' + ']' * 5000 + '}')
        with self.assertRaisesRegex(prep.PrepHeld, "source unavailable or invalid"):
            prep.build_snapshot(self.root)

    def test_oversized_source(self):
        (self.root / prep.SOURCES["mesh"]).write_bytes(b" " * (prep.LIMIT + 1))
        with self.assertRaises(prep.PrepHeld):
            prep.build_snapshot(self.root)

    def test_manual_prompt_or_secret_drift(self):
        for key in ("repeated_prompting", "manual_routine_work_allowed", "secret_collection_allowed"):
            self.modify("intervention", lambda d: d.update({key: True}))
            with self.subTest(key=key), self.assertRaises(prep.PrepHeld):
                prep.build_snapshot(self.root)
            self.modify("intervention", lambda d: d.update({key: False}))

    def test_episode_order_or_evidence_drift(self):
        source = self.root / prep.SOURCES["episodes"]
        original = source.read_bytes()
        for change in (lambda d: d["stages"][0].update(order=2),
                       lambda d: d["stages"][0].update(required_evidence=[]),
                       lambda d: d["stages"].append(copy.deepcopy(d["stages"][0]))):
            source.write_bytes(original)
            self.modify("episodes", change)
            with self.assertRaises(prep.PrepHeld):
                prep.build_snapshot(self.root)

    def test_adopted_deferred_overlap(self):
        self.modify("autonomy", lambda d: d["deferred_until_measured_need"].update(
            {next(iter(d["adopted"])): "not safe to classify"}))
        with self.assertRaises(prep.PrepHeld):
            prep.build_snapshot(self.root)

    def test_deployment_claim_requires_review(self):
        self.modify("mesh", lambda d: d.update(state="DEPLOYED"))
        with self.assertRaises(prep.PrepHeld):
            prep.build_snapshot(self.root)


if __name__ == "__main__":
    unittest.main()
