import copy
import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import ci_artifact_secret_gate as gate


class ArtifactSecretGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'repo'; self.root.mkdir()
        self.temp = self.base / 'runner'; self.temp.mkdir()
        for path in (*gate.FIXED, *gate.CONTINUITY, 'reports/example.json'):
            self.put(self.root, path, b'{}\n')
        self.put(self.root, gate.POLICY_PATH, (gate.ROOT / gate.POLICY_PATH).read_bytes())
        self.put(self.temp, 'unit-tests.log', b'tests passed\n')
        self.manifest()

    def put(self, root, path, data):
        p = root / path; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(data)

    def manifest(self):
        def row(path):
            data = (self.root / path).read_bytes()
            return {'path': path, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        report_paths = sorted('reports/' + p.name for p in (self.root / 'reports').glob('*.json'))
        m = {'ok': True, 'files': [row(p) for p in sorted((*gate.FIXED, *report_paths))],
             'continuity_input_digests': [row(p) for p in gate.CONTINUITY]}
        self.put(self.temp, 'status-proof-manifest.json', json.dumps(m, indent=2).encode())

    @staticmethod
    def clean_detector(lines, name):
        if name == 'control.txt':
            control = 'AK' + 'IA' + '0123456789ABCDEF'
            return [SimpleNamespace(type='AWS Access Key', line_number=1, secret_value=control)]
        return []

    def test_clean_exact_inputs_are_attested_without_staging_or_upload(self):
        expected = gate.inputs(self.root, self.temp)
        result = gate.run(self.root, self.temp, self.clean_detector)
        self.assertTrue(result['pass']); self.assertEqual(result['candidate_count'], 0)
        self.assertEqual(result['automatic_logs'], 'NOT_VERIFIED_PLATFORM_MANAGED')
        self.assertEqual(result['artifact_status'], 'ARTIFACT_NOT_UPLOADED_QUOTA_EXHAUSTED')
        self.assertEqual(result['quota_resolution'], 'NOT_VERIFIED')
        self.assertEqual(len(result['files']), len(gate.FIXED) + 3)
        self.assertNotIn('reports/example.json', json.dumps(result))
        self.assertFalse((self.temp / 'scanned-status').exists())
        expected_rows = [{
            'path_commitment_sha256': hashlib.sha256(b'ci-scan/path/v1\0' + path.encode()).hexdigest(),
            'content_commitment_sha256': hashlib.sha256(b'ci-scan/content/v1\0' + data).hexdigest(),
            'bytes': len(data),
        } for path, data in sorted(expected.items())]
        self.assertEqual(result['files'], expected_rows)
        self.assertNotIn(hashlib.sha256(expected['reports/example.json']).hexdigest(), json.dumps(result))

    def test_unknown_candidate_blocks_staging_without_leaking_value(self):
        candidate = 'private-candidate-not-a-real-secret'
        self.put(self.temp, 'unit-tests.log', (candidate + '\n').encode())
        def detector(lines, name):
            if name == 'control.txt':
                return self.clean_detector(lines, name)
            return [SimpleNamespace(type='Keyword', line_number=1, secret_value=candidate)] if name != 'status-proof-manifest.json' else []
        result = gate.run(self.root, self.temp, detector)
        self.assertFalse(result['pass']); self.assertGreater(result['unclassified_count'], 0)
        self.assertNotIn(candidate, json.dumps(result)); self.assertFalse((self.temp / 'scanned-status').exists())

    def test_positive_control_is_mandatory_and_must_ignore_inline_allowlist(self):
        result = gate.run(self.root, self.temp, lambda lines, name: [])
        self.assertFalse(result['pass']); self.assertFalse((self.temp / 'scanned-status').exists())
        def wrong_control(lines, name):
            self.assertIn('pragma: allowlist secret', lines[0][1])
            return [SimpleNamespace(type='other', line_number=1, secret_value='wrong')]
        result = gate.run(self.root, self.temp, wrong_control)
        self.assertFalse(result['pass']); self.assertFalse((self.temp / 'scanned-status').exists())

    def test_manifest_mismatch_and_duplicate_keys_block(self):
        self.put(self.root, 'reports/example.json', b'{"changed": true}')
        self.assertFalse(gate.run(self.root, self.temp, self.clean_detector)['pass'])
        self.manifest()
        self.put(self.temp, 'status-proof-manifest.json', b'{"ok":true,"ok":true}')
        self.assertFalse(gate.run(self.root, self.temp, self.clean_detector)['pass'])

    def test_symlink_hardlink_and_missing_files_block(self):
        p = self.root / 'reports/example.json'; p.unlink(); p.symlink_to(self.root / gate.FIXED[0])
        self.assertFalse(gate.run(self.root, self.temp, self.clean_detector)['pass'])
        p.unlink(); os.link(self.root / gate.FIXED[0], p)
        self.assertFalse(gate.run(self.root, self.temp, self.clean_detector)['pass'])
        p.unlink(); (self.temp / 'unit-tests.log').unlink()
        self.assertFalse(gate.run(self.root, self.temp, self.clean_detector)['pass'])

    @staticmethod
    def candidate_lines(report, value, occurrence=0):
        lines = json.dumps(report, indent=2).splitlines()
        indices = [i for i, line in enumerate(lines, 1) if value in line]
        candidate = SimpleNamespace(type='Hex High Entropy String', line_number=indices[occurrence], secret_value=value)
        return lines, candidate

    def test_non_utf8_and_resource_limits_block_without_staging(self):
        self.put(self.temp, 'unit-tests.log', b'\xff')
        self.assertFalse(gate.run(self.root, self.temp, self.clean_detector)['pass'])
        self.put(self.temp, 'unit-tests.log', b'tests passed\n')
        for field, limit in (('MAX_FILE', 10), ('MAX_TOTAL', 10), ('MAX_FILES', 1)):
            with self.subTest(field=field), patch.object(gate, field, limit):
                self.assertFalse(gate.run(self.root, self.temp, self.clean_detector)['pass'])
                self.assertFalse((self.temp / 'scanned-status').exists())

    def test_evidence_read_and_byte_budgets_fail_closed(self):
        evidence_path = 'toonbaazi/production/episodes/tb-s01e01/p0-asset-design-briefs-v1.json'
        data = b'evidence source'
        self.put(self.root, evidence_path, data)
        value = hashlib.sha256(data).hexdigest()
        self.put(self.root, 'reports/design-brief-preflight.json', json.dumps({'source_sha256': value}, indent=2).encode())
        self.manifest()
        def detector(lines, name):
            if name == 'control.txt':
                return self.clean_detector(lines, name)
            if name == 'reports/design-brief-preflight.json':
                index = next(number for number, line in lines if value in line)
                return [SimpleNamespace(type='Hex High Entropy String', line_number=index, secret_value=value)]
            return []
        for field in ('MAX_EVIDENCE_BYTES', 'MAX_EVIDENCE_READS'):
            with self.subTest(field=field), patch.object(gate, field, 0):
                result = gate.run(self.root, self.temp, detector)
                self.assertFalse(result['pass'])
                self.assertFalse((self.temp / 'scanned-status').exists())
                self.assertNotIn(value, json.dumps(result))

    def test_narrow_digest_classification_requires_matching_exact_evidence_and_location(self):
        path = 'toonbaazi/production/episodes/tb-s01e01/p0-asset-design-briefs-v1.json'
        self.put(self.root, path, b'approved evidence')
        value = hashlib.sha256(b'approved evidence').hexdigest()
        lines, c = self.candidate_lines({'source_sha256': value}, value)
        self.assertTrue(gate.classify(self.root, 'reports/design-brief-preflight.json', lines, c, set()))
        self.assertFalse(gate.classify(self.root, 'reports/other.json', lines, c, set()))
        nested, c_nested = self.candidate_lines({'other': {'source_sha256': value}}, value)
        self.assertFalse(gate.classify(self.root, 'reports/design-brief-preflight.json', nested, c_nested, set()))
        self.put(self.root, path, b'changed evidence')
        self.assertFalse(gate.classify(self.root, 'reports/design-brief-preflight.json', lines, c, set()))

    def install_reviewed_inventory(self, paths):
        paths = sorted({*paths, gate.BACKUP_EVIDENCE_LIST})
        payload = json.dumps({'version': 1, 'scope': 'exact-job-controlled-sources-for-digest-rehash-only',
                              'paths': paths}, indent=2).encode()
        self.put(self.root, gate.BACKUP_EVIDENCE_LIST, payload)
        return hashlib.sha256(b'ci-backup-evidence-paths/v1\0' + payload).hexdigest()

    def test_reviewed_inventory_is_exact_committed_and_never_authorizes_restricted_names(self):
        actual = gate.reviewed_backup_evidence(gate.ROOT)
        self.assertIn('autopilot/operations.py', actual)
        self.assertIn(gate.EXACT_OWNER_AUTHORIZED_CODE_REHASH, actual)
        self.assertTrue(all(not gate.restricted_evidence(path) for path in actual))
        self.assertEqual([p for p in actual if gate.RESTRICTED_EVIDENCE.search(p)],
                         [gate.EXACT_OWNER_AUTHORIZED_CODE_REHASH])
        fingerprint = self.install_reviewed_inventory(['autopilot/example.py'])
        with patch.object(gate, 'BACKUP_EVIDENCE_LIST_COMMITMENT', fingerprint):
            self.assertIn('autopilot/example.py', gate.reviewed_backup_evidence(self.root))
            with (self.root / gate.BACKUP_EVIDENCE_LIST).open('ab') as out:
                out.write(b' ')
            with self.assertRaises(ValueError):
                gate.reviewed_backup_evidence(self.root)
        fingerprint = self.install_reviewed_inventory(['autopilot/another_vault.py'])
        with patch.object(gate, 'BACKUP_EVIDENCE_LIST_COMMITMENT', fingerprint), self.assertRaises(ValueError):
            gate.reviewed_backup_evidence(self.root)

    def test_historical_control_document_digests_are_exactly_rehashed(self):
        # These owner-approved control documents are historical inputs, not a
        # general permission to classify arbitrary paths or declare them bound.
        paths = ('config/owner-control-binding.json', 'config/reviewed-source-allowlist.json',
                 'config/unattested-control-binding-proposals.json')
        inventory = gate.reviewed_backup_evidence(gate.ROOT)
        for path in paths:
            with self.subTest(path=path):
                self.assertIn(path, inventory)
                data = (gate.ROOT / path).read_bytes()
                value = hashlib.sha256(data).hexdigest()
                row = {'path': path, 'bytes': len(data), 'sha256': value}
                lines, candidate = self.candidate_lines({'files': [row]}, value)
                self.assertTrue(gate.classify(gate.ROOT, 'reports/backup-manifest.json', lines, candidate, set()))
                row['path'] = path + '.unexpected'
                lines, candidate = self.candidate_lines({'files': [row]}, value)
                self.assertFalse(gate.classify(gate.ROOT, 'reports/backup-manifest.json', lines, candidate, set()))

    def test_backup_digest_binds_a_reviewed_inventory_entry_and_exact_bytes(self):
        path = 'autopilot/example.py'
        data = b'reviewed non-secret source'
        self.put(self.root, path, data)
        fingerprint = self.install_reviewed_inventory([path])
        value = hashlib.sha256(data).hexdigest()
        row = {'path': path, 'bytes': len(data), 'sha256': value}
        lines, candidate = self.candidate_lines({'files': [row]}, value)
        with patch.object(gate, 'BACKUP_EVIDENCE_LIST_COMMITMENT', fingerprint):
            self.assertTrue(gate.classify(self.root, 'reports/backup-manifest.json', lines, candidate, set()))
            self.put(self.root, path, b'modified source')
            self.assertFalse(gate.classify(self.root, 'reports/backup-manifest.json', lines, candidate, set()))

    def test_backup_digest_only_accepts_previously_authorized_exact_sources(self):
        path = gate.FIXED[0]
        data = (self.root / path).read_bytes()
        value = hashlib.sha256(data).hexdigest()
        report = {'files': [{'path': path, 'bytes': len(data), 'sha256': value}]}
        lines, candidate = self.candidate_lines(report, value)
        self.assertTrue(gate.classify(self.root, 'reports/backup-manifest.json', lines, candidate, set()))
        for changed in ({'path': 'config/not-reviewed.json', 'bytes': len(data), 'sha256': value},
                        {'path': path, 'bytes': len(data) + 1, 'sha256': value},
                        {'path': path, 'bytes': len(data), 'sha256': value, 'extra': True}):
            bad_lines, bad = self.candidate_lines({'files': [changed]}, value)
            self.assertFalse(gate.classify(self.root, 'reports/backup-manifest.json', bad_lines, bad, set()))
        nested, bad = self.candidate_lines({'other': {'sha256': value}}, value)
        self.assertFalse(gate.classify(self.root, 'reports/backup-manifest.json', nested, bad, set()))
        self.put(self.root, path, b'changed')
        self.assertFalse(gate.classify(self.root, 'reports/backup-manifest.json', lines, candidate, set()))

    def test_unreviewed_backup_source_blocks_without_reading_that_source(self):
        value = hashlib.sha256(b'not an authorized source').hexdigest()
        row = {'path': 'autopilot/unreviewed.py', 'bytes': 24, 'sha256': value}
        self.put(self.root, 'reports/backup-manifest.json', json.dumps({'files': [row]}, indent=2).encode())
        self.manifest()
        def detector(lines, name):
            if name == 'control.txt':
                return self.clean_detector(lines, name)
            if name == 'reports/backup-manifest.json':
                index = next(number for number, line in lines if value in line)
                return [SimpleNamespace(type='Hex High Entropy String', line_number=index, secret_value=value)]
            return []
        with patch.object(gate, 'read_regular', wraps=gate.read_regular) as read:
            result = gate.run(self.root, self.temp, detector)
        self.assertFalse(result['pass'])
        self.assertEqual(result['unclassified_count'], 1)
        self.assertFalse((self.temp / 'scanned-status').exists())
        self.assertNotIn(value, json.dumps(result))
        self.assertNotIn('autopilot/unreviewed.py', [call.args[1] for call in read.call_args_list])

    def test_exact_authorized_code_rehash_does_not_authorize_other_vault_paths(self):
        path = gate.EXACT_OWNER_AUTHORIZED_CODE_REHASH
        data = b'synthetic code source only'
        self.put(self.root, path, data)
        value = hashlib.sha256(data).hexdigest()
        row = {'path': path, 'bytes': len(data), 'sha256': value}
        lines, candidate = self.candidate_lines({'files': [row]}, value)
        fingerprint = self.install_reviewed_inventory([path])
        with patch.object(gate, 'BACKUP_EVIDENCE_LIST_COMMITMENT', fingerprint), \
             patch.object(gate, 'read_regular', wraps=gate.read_regular) as read:
            self.assertTrue(gate.classify(self.root, 'reports/backup-manifest.json', lines, candidate, set()))
            self.assertIn(path, [call.args[1] for call in read.call_args_list])
            for other in ('autopilot/another_vault.py', 'personal-vault/private.json',
                          'autopilot/secret_vault.py/other'):
                row['path'] = other
                bad_lines, bad = self.candidate_lines({'files': [row]}, value)
                self.assertFalse(gate.classify(self.root, 'reports/backup-manifest.json', bad_lines, bad, set()))
                self.assertNotIn(other, [call.args[1] for call in read.call_args_list])
        self.put(self.root, path, b'changed code')
        with patch.object(gate, 'BACKUP_EVIDENCE_LIST_COMMITMENT', fingerprint):
            self.assertFalse(gate.classify(self.root, 'reports/backup-manifest.json', lines, candidate, set()))

    def test_lineage_digest_requires_exact_index_path_and_independent_source_bytes(self):
        rows = []
        for index, path in gate.LINEAGE_EVIDENCE.items():
            data = ('lineage evidence ' + str(index)).encode()
            self.put(self.root, path, data)
            rows.append({'path': path, 'sha256': hashlib.sha256(data).hexdigest()})
        for index, row in enumerate(rows):
            lines, candidate = self.candidate_lines({'internal_lineage_comparisons': rows}, row['sha256'])
            self.assertTrue(gate.classify(self.root, 'reports/ep01-stage3-preflight.json', lines, candidate, set()))
            wrong = [dict(item) for item in rows]
            wrong[index]['path'] = 'other-source.md'
            bad_lines, bad = self.candidate_lines({'internal_lineage_comparisons': wrong}, row['sha256'])
            self.assertFalse(gate.classify(self.root, 'reports/ep01-stage3-preflight.json', bad_lines, bad, set()))
            self.put(self.root, gate.LINEAGE_EVIDENCE[index], b'changed source')
            self.assertFalse(gate.classify(self.root, 'reports/ep01-stage3-preflight.json', lines, candidate, set()))

    def test_commit_classification_requires_exact_field_and_existing_commit(self):
        value = 'a' * 40
        lines, c = self.candidate_lines({'source_commit': value}, value)
        nested, c_nested = self.candidate_lines({'arbitrary': {'source_commit': value}}, value)
        with patch.object(gate, 'is_commit', return_value=True):
            self.assertTrue(gate.classify(self.root, 'reports/disaster-recovery-gate.json', lines, c, set()))
            self.assertFalse(gate.classify(self.root, 'reports/disaster-recovery-gate.json', nested, c_nested, set()))
            self.assertFalse(gate.classify(self.root, 'reports/other.json', lines, c, set()))
        with patch.object(gate, 'is_commit', return_value=False):
            self.assertFalse(gate.classify(self.root, 'reports/disaster-recovery-gate.json', lines, c, set()))

    def test_action_pin_classification_requires_report_workflow_and_reviewed_fingerprint(self):
        value = 'a' * 40
        report = {'evidence': {'github_action_pins': {'actions/checkout': {'commit': value}}}}
        lines = json.dumps(report, indent=2).splitlines()
        index = next(i for i, line in enumerate(lines, 1) if '"commit"' in line)
        c = SimpleNamespace(type='Hex High Entropy String', line_number=index, secret_value=value)
        self.put(self.root, '.github/workflows/control-plane.yml', ('  - uses: actions/checkout@' + value + '\n').encode())
        with patch.object(gate, 'is_commit', return_value=False), patch.dict(gate.ACTION_PIN_FINGERPRINTS, {'actions/checkout': hashlib.sha256(value.encode()).hexdigest()}, clear=True):
            self.assertTrue(gate.classify(self.root, 'reports/hygiene-gate.json', lines, c, set()))
            self.put(self.root, '.github/workflows/control-plane.yml', b'  - uses: actions/checkout@different\n')
            self.assertFalse(gate.classify(self.root, 'reports/hygiene-gate.json', lines, c, set()))

    def test_action_pin_classification_rejects_structure_fingerprint_action_and_other_commit_fields(self):
        value, other = 'a' * 40, 'b' * 40
        fingerprints = {'actions/checkout': hashlib.sha256(value.encode()).hexdigest(),
                        'actions/setup-python': hashlib.sha256(other.encode()).hexdigest()}
        good = {'evidence': {'github_action_pins': {'actions/checkout': {'commit': value}}}}
        self.put(self.root, '.github/workflows/control-plane.yml', ('    uses: actions/checkout@' + value + '\n').encode())
        with patch.dict(gate.ACTION_PIN_FINGERPRINTS, fingerprints, clear=True), patch.object(gate, 'is_commit', return_value=True):
            lines, c = self.candidate_lines(good, value)
            self.assertTrue(gate.classify(self.root, 'reports/hygiene-gate.json', lines, c, set()))
            self.assertFalse(gate.classify(self.root, 'reports/other.json', lines, c, set()))

            for bad in ({'not_evidence': good['evidence']},
                        {'evidence': {'github_action_pins': {'actions/setup-python': {'commit': value}}}},
                        {'evidence': {'github_action_pins': {'actions/unknown': {'commit': value}}}},
                        {'commit': value}):
                bad_lines, bad_candidate = self.candidate_lines(bad, value)
                self.assertFalse(gate.classify(self.root, 'reports/hygiene-gate.json', bad_lines, bad_candidate, set()))
            with patch.dict(gate.ACTION_PIN_FINGERPRINTS, {'actions/checkout': hashlib.sha256(other.encode()).hexdigest()}):
                self.assertFalse(gate.classify(self.root, 'reports/hygiene-gate.json', lines, c, set()))

            # Repeating the reviewed identifier in an arbitrary field does not classify that field.
            for report in ({'other': {'commit': value}, **good}, {**good, 'other': {'commit': value}}):
                duplicate_lines, first = self.candidate_lines(report, value, 0)
                _, second = self.candidate_lines(report, value, 1)
                verdicts = [gate.classify(self.root, 'reports/hygiene-gate.json', duplicate_lines, item, set())
                            for item in (first, second)]
                self.assertEqual(verdicts, [False, True] if 'other' == next(iter(report)) else [True, False])

            # A noncanonical inline duplicate must not skew the line-to-path association.
            inline = ('{\n  "evidence": {"github_action_pins": {"actions/checkout": {"commit": "' + value
                      + '"}}},\n  "other": {\n    "commit": "' + value + '"\n  }\n}').splitlines()
            c_inline = SimpleNamespace(type='Hex High Entropy String', line_number=4, secret_value=value)
            self.assertFalse(gate.classify(self.root, 'reports/hygiene-gate.json', inline, c_inline, set()))
            duplicate_keys = ('{\n  "evidence": {},\n  "evidence": {\n    "github_action_pins": {\n'
                              '      "actions/checkout": {\n        "commit": "' + value + '"\n'
                              '      }\n    }\n  }\n}').splitlines()
            c_dup = SimpleNamespace(type='Hex High Entropy String', line_number=6, secret_value=value)
            self.assertFalse(gate.classify(self.root, 'reports/hygiene-gate.json', duplicate_keys, c_dup, set()))

    def test_manifest_digest_requires_verified_list_field_and_summary_does_not_echo_value(self):
        value = hashlib.sha256(b'{}\n').hexdigest()
        report = {'arbitrary': {'sha256': value}, 'files': [{'sha256': value}]}
        lines, first = self.candidate_lines(report, value, 0)
        _, second = self.candidate_lines(report, value, 1)
        self.assertFalse(gate.classify(self.root, 'status-proof-manifest.json', lines, first, {value}))
        self.assertTrue(gate.classify(self.root, 'status-proof-manifest.json', lines, second, {value}))
        self.assertFalse(gate.classify(self.root, 'status-proof-manifest.json', lines, second, set()))

        def detector(lines, name):
            if name == 'control.txt':
                return self.clean_detector(lines, name)
            if name == 'status-proof-manifest.json':
                index = next(number for number, line in lines if value in line)
                return [SimpleNamespace(type='Hex High Entropy String', line_number=index, secret_value=value)]
            return []
        result = gate.run(self.root, self.temp, detector)
        self.assertTrue(result['pass'])
        self.assertEqual((result['candidate_count'], result['classified_count']), (1, 1))
        self.assertNotIn(value, json.dumps(result))

    def test_prerequisite_step_failures_block_main_even_with_a_stale_manifest(self):
        for install, manifest in (('failure', 'success'), ('success', 'failure'), ('skipped', 'skipped')):
            with self.subTest(install=install, manifest=manifest):
                summary = self.temp / ('summary-' + install + '-' + manifest + '.md')
                summary.touch()
                with patch.dict(os.environ, {'RUNNER_TEMP': str(self.temp), 'GITHUB_STEP_SUMMARY': str(summary),
                                             'SCANNER_INSTALL_STEP_OUTCOME': install, 'MANIFEST_STEP_OUTCOME': manifest}):
                    self.assertEqual(gate.main(), 1)
                self.assertFalse((self.temp / 'scanned-status').exists())
                self.assertIn('NOT_VERIFIED_PLATFORM_MANAGED', summary.read_text())
                self.assertIn('ARTIFACT_NOT_UPLOADED_QUOTA_EXHAUSTED', summary.read_text())
                self.assertIn('SAME_STEP_READBACK_REQUIRED_FOR_SUCCESS', summary.read_text())

    @unittest.skipUnless(importlib.util.find_spec('detect_secrets'), 'optional CI scanner dependency not installed')
    def test_real_detector_blocks_inline_allowlists_and_global_id_suppression(self):
        synthetic = 'AK' + 'IA' + '0123456789ABCDEF'
        synthetic_id = hashlib.sha256(b'synthetic id regression fixture').hexdigest()
        contents = ('access = "' + synthetic + '"  # pragma: allowlist secret\n'
                    + '  "customer_id": "' + synthetic_id + '"\n')
        self.put(self.temp, 'unit-tests.log', contents.encode())
        summary = self.temp / 'summary.md'; summary.touch()
        env = {'RUNNER_TEMP': str(self.temp), 'GITHUB_STEP_SUMMARY': str(summary),
               'SCANNER_INSTALL_STEP_OUTCOME': 'success', 'MANIFEST_STEP_OUTCOME': 'success'}
        with patch.object(gate, 'ROOT', self.root), patch.dict(os.environ, env):
            self.assertEqual(gate.main(), 1)
        text = summary.read_text()
        self.assertNotIn(synthetic, text)
        self.assertNotIn(synthetic_id, text)
        self.assertIn('POSITIVE_CONTROL_NO_INLINE_ALLOWLIST', text)
        self.assertIn('REVIEWED_PLUGIN_SET', text)
        self.assertFalse((self.temp / 'scanned-status').exists())
        report = json.loads(text.split('```json\n', 1)[1].split('\n```', 1)[0])
        self.assertGreaterEqual(report['unclassified_count'], 2)
        self.assertEqual(report['automatic_logs'], 'NOT_VERIFIED_PLATFORM_MANAGED')

    @unittest.skipUnless(importlib.util.find_spec('detect_secrets'), 'optional CI scanner dependency not installed')
    def test_incomplete_detector_plugin_set_fails_closed(self):
        summary = self.temp / 'summary.md'; summary.touch()
        env = {'RUNNER_TEMP': str(self.temp), 'GITHUB_STEP_SUMMARY': str(summary),
               'SCANNER_INSTALL_STEP_OUTCOME': 'success', 'MANIFEST_STEP_OUTCOME': 'success'}
        with patch.object(gate, 'ROOT', self.root), patch.dict(os.environ, env), \
             patch('detect_secrets.core.scan.get_plugins', return_value=[]):
            self.assertEqual(gate.main(), 1)
        self.assertIn('SCANNER_UNAVAILABLE_OR_ERROR', summary.read_text())
        self.assertFalse((self.temp / 'scanned-status').exists())

    def test_workflow_requires_the_scan_and_does_not_upload(self):
        workflow = (gate.ROOT / '.github/workflows/control-plane.yml').read_text()
        self.assertIn('id: artifact_scanner_install', workflow)
        self.assertIn('id: status_manifest', workflow)
        self.assertIn('id: scoped_artifact_scan', workflow)
        self.assertIn('SCANNER_INSTALL_STEP_OUTCOME: ${{ steps.artifact_scanner_install.outcome }}', workflow)
        self.assertIn('MANIFEST_STEP_OUTCOME: ${{ steps.status_manifest.outcome }}', workflow)
        self.assertIn('--only-binary=:all: --require-hashes --target', workflow)
        self.assertIn('run: python scripts/ci_artifact_secret_gate.py > /dev/null 2>&1', workflow)
        self.assertNotIn('upload-artifact', workflow)
        self.assertNotIn('scanned-status/', workflow)
        self.assertNotIn('cat "$test_log"', workflow)

    def test_scanner_exception_and_stale_stage_fail_closed(self):
        def broken(lines, name):
            raise RuntimeError('private candidate')
        result = gate.run(self.root, self.temp, broken)
        self.assertFalse(result['pass']); self.assertNotIn('private candidate', json.dumps(result))
        (self.temp / 'scanned-status').mkdir()
        self.assertFalse(gate.run(self.root, self.temp, self.clean_detector)['pass'])

    def successful_result(self):
        result = gate.run(self.root, self.temp, self.clean_detector)
        self.assertTrue(result['pass'])
        result['checks'].insert(0, 'REVIEWED_PLUGIN_SET')
        gate.validate_attestation(result)
        return result

    def test_summary_is_published_and_verified_as_exact_redacted_bytes(self):
        result = self.successful_result()
        summary = self.temp / 'summary.md'; summary.touch()
        gate.publish_verified_attestation(result, self.temp, summary, gate.CandidateGuard())
        expected = (gate.SUMMARY_HEADER + json.dumps(result, sort_keys=True, separators=(',', ':')).encode()
                    + gate.SUMMARY_FOOTER)
        self.assertEqual(summary.read_bytes(), expected)
        self.assertNotIn(b'reports/example.json', expected)
        self.assertIn(b'ARTIFACT_NOT_UPLOADED_QUOTA_EXHAUSTED', expected)
        self.assertIn(b'NOT_VERIFIED_PLATFORM_MANAGED', expected)
        self.assertIn(b'"quota_resolution":"NOT_VERIFIED"', expected)
        decoded = json.loads(expected[len(gate.SUMMARY_HEADER):-len(gate.SUMMARY_FOOTER)])
        gate.validate_attestation(decoded)
        self.assertEqual(decoded, result)

    def test_attestation_rejects_raw_fields_unknown_checks_and_inconsistent_results(self):
        valid = self.successful_result()
        variants = []
        bad = copy.deepcopy(valid); bad['files'][0]['raw_path'] = 'private-example'; variants.append(bad)
        bad = copy.deepcopy(valid); bad['checks'].append('private-candidate'); variants.append(bad)
        bad = copy.deepcopy(valid); bad['unclassified_count'] = 1; variants.append(bad)
        bad = copy.deepcopy(valid); bad['checks'].remove('MANIFEST_BINDING'); variants.append(bad)
        bad = copy.deepcopy(valid); bad['quota_resolution'] = 'RESOLVED'; variants.append(bad)
        bad = copy.deepcopy(valid); bad['files'][0]['bytes'] = True; variants.append(bad)
        bad = copy.deepcopy(valid); bad['files'][1]['path_commitment_sha256'] = bad['files'][0]['path_commitment_sha256']; variants.append(bad)
        for index, result in enumerate(variants):
            with self.subTest(index=index):
                summary = self.temp / ('invalid-' + str(index)); summary.touch()
                with self.assertRaises(ValueError):
                    gate.publish_verified_attestation(result, self.temp, summary, gate.CandidateGuard())
                self.assertEqual(summary.read_bytes(), b'')

    def test_summary_requires_empty_bounded_regular_file_beneath_runner_temp(self):
        result = self.successful_result()
        nonempty = self.temp / 'nonempty'; nonempty.write_bytes(b'untouched')
        outside = self.base / 'outside'; outside.touch()
        target = self.temp / 'target'; target.touch()
        symlink = self.temp / 'symlink'; symlink.symlink_to(target)
        hardlink = self.temp / 'hardlink'; os.link(target, hardlink)
        parent = self.temp / 'parent-link'; parent.symlink_to(self.base, target_is_directory=True)
        for path in (nonempty, outside, symlink, hardlink, self.temp / 'missing', parent / 'outside'):
            with self.subTest(path=path.name), self.assertRaises((OSError, ValueError)):
                gate.publish_verified_attestation(result, self.temp, path, gate.CandidateGuard())
        self.assertEqual(nonempty.read_bytes(), b'untouched')
        self.assertEqual(outside.read_bytes(), b'')
        self.assertEqual(target.read_bytes(), b'')

    def test_candidate_collision_or_incomplete_redaction_never_reaches_summary(self):
        synthetic = gate.ARTIFACT_STATUS
        self.put(self.temp, 'unit-tests.log', synthetic.encode())
        def detector(lines, name):
            if name == 'control.txt': return self.clean_detector(lines, name)
            if name == 'unit-tests.log': return [SimpleNamespace(type='Keyword', line_number=1, secret_value=synthetic)]
            return []
        candidates = gate.CandidateGuard()
        result = gate.run(self.root, self.temp, detector, candidates)
        self.assertFalse(result['pass']); self.assertEqual(result['unclassified_count'], 1)
        result['checks'].insert(0, 'REVIEWED_PLUGIN_SET')
        summary = self.temp / 'collision'; summary.touch()
        with self.assertRaises(ValueError):
            gate.publish_verified_attestation(result, self.temp, summary, candidates)
        self.assertEqual(summary.read_bytes(), b'')
        incomplete = gate.CandidateGuard()
        with patch.object(gate, 'MAX_CANDIDATE_MEMORY', 3), self.assertRaises(ValueError):
            incomplete.observe('synthetic-too-long')
        with self.assertRaises(ValueError):
            gate.publish_verified_attestation(result, self.temp, summary, incomplete)
        self.assertEqual(summary.read_bytes(), b'')

    def test_summary_readback_mismatch_and_write_errors_fail_closed(self):
        result = self.successful_result()
        for index, replacement in enumerate((b'tampered', b'')):
            summary = self.temp / ('mismatch-' + str(index)); summary.touch()
            with patch.object(gate, 'read_regular', return_value=replacement), self.assertRaises(ValueError):
                gate.publish_verified_attestation(result, self.temp, summary, gate.CandidateGuard())
        summary = self.temp / 'write-error'; summary.touch()
        with patch.object(gate.os, 'write', side_effect=OSError('private output')), self.assertRaises(OSError):
            gate.publish_verified_attestation(result, self.temp, summary, gate.CandidateGuard())
        self.assertEqual(summary.read_bytes(), b'')

    @unittest.skipUnless(importlib.util.find_spec('detect_secrets'), 'optional CI scanner dependency not installed')
    def test_main_success_requires_same_step_summary_readback(self):
        result = gate.run(self.root, self.temp, self.clean_detector)
        self.assertTrue(result['pass'])
        for label, tamper in (('ok', False), ('tampered', True)):
            summary = self.temp / ('main-' + label); summary.touch()
            env = {'RUNNER_TEMP': str(self.temp), 'GITHUB_STEP_SUMMARY': str(summary),
                   'SCANNER_INSTALL_STEP_OUTCOME': 'success', 'MANIFEST_STEP_OUTCOME': 'success'}
            with patch.dict(os.environ, env), patch.object(gate, 'run', return_value=copy.deepcopy(result)) as run:
                if tamper:
                    with patch.object(gate, 'read_regular', return_value=b'tampered'):
                        self.assertEqual(gate.main(), 1)
                else:
                    self.assertEqual(gate.main(), 0)
                run.assert_called_once()
            self.assertIn('SAME_STEP_READBACK_REQUIRED_FOR_SUCCESS', summary.read_text())

    def test_policy_drift_and_candidate_budget_block_without_upload(self):
        original = json.loads((gate.ROOT / gate.POLICY_PATH).read_text())
        changes = (
            ('artifact_upload_enabled', True), ('existing_artifact_deletion_authorized', True),
            ('future_maximum_artifact_retention_days', 8), ('future_maximum_artifact_total_bytes', 12000001),
            ('future_maximum_artifact_file_bytes', True), ('future_upload_requires_scanned_staging', False),
        )
        for key, value in changes:
            with self.subTest(key=key):
                policy = copy.deepcopy(original); policy['required'][key] = value
                self.put(self.root, gate.POLICY_PATH, json.dumps(policy).encode())
                result = gate.run(self.root, self.temp, self.clean_detector)
                self.assertFalse(result['pass']); self.assertIn('SCAN_BLOCKED', result['checks'])
                self.assertFalse((self.temp / 'scanned-status').exists())
        self.put(self.root, gate.POLICY_PATH, (gate.ROOT / gate.POLICY_PATH).read_bytes())
        def excessive(lines, name):
            if name == 'control.txt':
                return self.clean_detector(lines, name)
            return [SimpleNamespace(type='Keyword', line_number=1, secret_value='synthetic')] * 3
        with patch.object(gate, 'MAX_CANDIDATES', 2):
            result = gate.run(self.root, self.temp, excessive)
        self.assertFalse(result['pass']); self.assertEqual(result['candidate_count'], 2)
        self.assertIn('SCAN_BLOCKED', result['checks'])
        self.assertNotIn('synthetic', json.dumps(result))


if __name__ == '__main__':
    unittest.main()
