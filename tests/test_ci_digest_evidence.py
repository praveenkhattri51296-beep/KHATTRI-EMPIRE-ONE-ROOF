import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from autopilot.creative_engine import generate_battle
from scripts import ci_artifact_secret_gate as gate
from scripts import ci_digest_evidence as evidence


class CIDigestEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / 'repo'
        self.root.mkdir()

    def put(self, path, data):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)

    def tree_fixture(self):
        first = evidence.EPISODE_PREFIX + 'a.json'
        second = evidence.EPISODE_PREFIX + 'nested/b.txt'
        values = {first: b'first', second: b'second'}
        for path, data in values.items():
            self.put(path, data)
        digest = hashlib.sha256()
        for path in sorted(values):
            digest.update(path[len(evidence.EPISODE_PREFIX):].encode())
            digest.update(b'\0' + values[path] + b'\0')
        return values, digest.hexdigest()

    def test_json_evidence_rejects_nonfinite_constants_and_exponent_overflow(self):
        path = 'config/synthetic-digest.json'
        allowed = frozenset({path})
        for literal in ('NaN', 'Infinity', '-Infinity', '1e999', '-1e999'):
            self.put(path, ('{"nested":[{"value":' + literal + '}]}').encode())
            with self.subTest(literal=literal), self.assertRaises(ValueError):
                evidence.load_json(self.root, path, allowed, gate.read_regular)
        self.put(path, b'{"nested":[{"value":1.25}],"missing":null}')
        self.assertEqual(evidence.load_json(self.root, path, allowed, gate.read_regular),
                         {'nested': [{'value': 1.25}], 'missing': None})

    def test_episode_tree_requires_exact_reviewed_files_and_rehashes_bytes(self):
        values, expected = self.tree_fixture()
        allowed = frozenset(values)
        self.assertEqual(evidence.episode_tree_digest(self.root, allowed, gate.read_regular), expected)
        extra = evidence.EPISODE_PREFIX + 'unexpected.txt'
        self.put(extra, b'unreviewed')
        with patch.object(gate, 'read_regular', wraps=gate.read_regular) as read, self.assertRaises(ValueError):
            evidence.episode_tree_digest(self.root, allowed, read)
        read.assert_not_called()
        (self.root / extra).unlink()
        self.put(next(iter(values)), b'changed')
        self.assertNotEqual(evidence.episode_tree_digest(self.root, allowed, gate.read_regular), expected)

    def test_episode_tree_blocks_symlink_hardlink_missing_and_budget_excess(self):
        values, _ = self.tree_fixture()
        paths = sorted(values)
        allowed = frozenset(paths)
        target = self.root / paths[1]
        target.unlink()
        with self.assertRaises(ValueError):
            evidence.episode_tree_digest(self.root, allowed, gate.read_regular)
        target.symlink_to(self.root / paths[0])
        with self.assertRaises(ValueError):
            evidence.episode_tree_digest(self.root, allowed, gate.read_regular)
        target.unlink()
        os.link(self.root / paths[0], target)
        with self.assertRaises(ValueError):
            evidence.episode_tree_digest(self.root, allowed, gate.read_regular)
        target.unlink()
        self.put(paths[1], values[paths[1]])
        with patch.object(evidence, 'MAX_TREE_BYTES', 1), self.assertRaises(ValueError):
            evidence.episode_tree_digest(self.root, allowed, gate.read_regular)

    def test_canon_digest_recomputes_exact_json_sources_and_tree(self):
        values, tree_digest = self.tree_fixture()
        canonical = {}
        for key, path in evidence.CANON_INPUTS.items():
            obj = {'name': key, 'number': 7}
            self.put(path, json.dumps(obj).encode())
            canonical[key] = obj
        canonical['ep01_package_digest'] = tree_digest
        allowed = frozenset((*values, *evidence.CANON_INPUTS.values()))
        expected = hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()
        self.assertEqual(evidence.canon_digest(self.root, allowed, gate.read_regular), expected)
        missing = allowed - {evidence.CANON_INPUTS['dna']}
        with self.assertRaises(ValueError):
            evidence.canon_digest(self.root, missing, gate.read_regular)
        self.put(evidence.CANON_INPUTS['dna'], b'{"name":"a","name":"b"}')
        with self.assertRaises(ValueError):
            evidence.canon_digest(self.root, allowed, gate.read_regular)

    def test_creative_digest_matches_job_algorithm_using_only_its_two_sources(self):
        allowed = gate.reviewed_backup_evidence(gate.ROOT)
        reads = []
        def bounded_read(root, path):
            reads.append(path)
            return gate.read_regular(root, path)
        derived = evidence.creative_digest(gate.ROOT, allowed, bounded_read)
        reference = generate_battle(gate.ROOT, 'tb-s01e01', 200)['candidate_digest']
        self.assertEqual(derived, reference)
        self.assertEqual(set(reads), {evidence.CREATIVE_LAB, evidence.EPISODES})
        with self.assertRaises(ValueError):
            evidence.creative_digest(gate.ROOT, allowed - {evidence.EPISODES}, gate.read_regular)

    def test_creative_options_require_unambiguous_ids_and_nonnegative_integer_complexity(self):
        import copy
        valid = {'count': {'minimum': 1, 'maximum': 200}, 'hard_gates': [],
                 'dimensions': {name: [{'id': name, 'complexity': 1}] for name in evidence.CREATIVE_DIMENSIONS}}
        bank = {'jobs': [{'slug': 'tb-s01e01'}]}
        first = evidence.CREATIVE_DIMENSIONS[0]
        for complexity in (True, 1.5, '2', -1, None):
            lab = copy.deepcopy(valid); lab['dimensions'][first][0]['complexity'] = complexity
            with self.subTest(complexity=complexity), patch.object(evidence, 'load_json', side_effect=[lab, bank]):
                with self.assertRaises(ValueError):
                    evidence.creative_digest(self.root, frozenset(), gate.read_regular)
        lab = copy.deepcopy(valid); lab['dimensions'][first].append(dict(lab['dimensions'][first][0]))
        with patch.object(evidence, 'load_json', side_effect=[lab, bank]), self.assertRaises(ValueError):
            evidence.creative_digest(self.root, frozenset(), gate.read_regular)

    def test_creative_identity_delimiter_rejected_before_product_in_both_paths(self):
        from autopilot import creative_engine as producer
        # Different recipes otherwise have exactly the same joined identity.
        first = {name: {'id': name} for name in producer.DIMENSION_ORDER}
        second = {name: dict(item) for name, item in first.items()}
        a, b = producer.DIMENSION_ORDER[:2]
        first[a]['id'], first[b]['id'] = 'a|b', 'c'
        second[a]['id'], second[b]['id'] = 'a', 'b|c'
        self.assertEqual(producer._signature(first), producer._signature(second))
        lab = json.loads((gate.ROOT / evidence.CREATIVE_LAB).read_text())
        bank = json.loads((gate.ROOT / evidence.EPISODES).read_text())
        lab['dimensions'][a][0]['id'] = 'ambiguous|option'
        for mode in ('producer', 'verifier'):
            with self.subTest(mode=mode), patch.object(producer.itertools, 'product',
                    side_effect=AssertionError('ambiguous identity enumerated')):
                with self.assertRaises(ValueError):
                    if mode == 'producer':
                        with patch.object(producer, '_load', side_effect=[lab, bank]):
                            producer.generate_battle(self.root, 'tb-s01e01', 200)
                    else:
                        with patch.object(evidence, 'load_json', side_effect=[lab, bank]):
                            evidence.creative_digest(self.root, frozenset(), gate.read_regular)

    def test_negative_agent_index_cannot_bind_last_row_digest(self):
        value = 'a' * 64
        report = {'agents': [{'name': 'creative_room', 'detail': {'digest': value}}]}
        with patch.object(evidence, 'creative_digest', return_value=value) as derive:
            self.assertFalse(evidence.classify_agent_field(self.root, report,
                ('agents', -1, 'detail', 'digest'), value, frozenset(), gate.read_regular))
        derive.assert_not_called()

    def test_creative_combinatorial_explosion_is_blocked(self):
        dimensions = {name: [{'id': str(i)} for i in range(16)] for name in evidence.CREATIVE_DIMENSIONS}
        lab = {'count': {'minimum': 1, 'maximum': 200}, 'dimensions': dimensions, 'hard_gates': []}
        bank = {'jobs': [{'slug': 'tb-s01e01'}]}
        with patch.object(evidence, 'load_json', side_effect=[lab, bank]), self.assertRaises(ValueError):
            evidence.creative_digest(self.root, frozenset(), gate.read_regular)

    def test_agent_digest_requires_correct_unique_agent_exact_field_and_recomputation(self):
        value = hashlib.sha256(b'synthetic agent digest').hexdigest()
        report = {'agents': [{'name': 'creative_room', 'detail': {'digest': value}},
                             {'name': 'toonbaazi_canon', 'detail': {'canon_digest': value}}]}
        allowed = frozenset()
        with patch.object(evidence, 'creative_digest', return_value=value) as creative, \
             patch.object(evidence, 'canon_digest', return_value=value) as canon:
            self.assertTrue(evidence.classify_agent_field(self.root, report, ('agents', 0, 'detail', 'digest'), value, allowed, gate.read_regular))
            self.assertTrue(evidence.classify_agent_field(self.root, report, ('agents', 1, 'detail', 'canon_digest'), value, allowed, gate.read_regular))
            self.assertFalse(evidence.classify_agent_field(self.root, report, ('agents', 1, 'detail', 'digest'), value, allowed, gate.read_regular))
            self.assertFalse(evidence.classify_agent_field(self.root, report, ('other', 0, 'detail', 'digest'), value, allowed, gate.read_regular))
            self.assertFalse(evidence.classify_agent_field(self.root, report, ('agents', 0, 'detail', 'digest'), 'b' * 64, allowed, gate.read_regular))
            duplicate = {'agents': [report['agents'][0], report['agents'][0]]}
            self.assertFalse(evidence.classify_agent_field(self.root, duplicate, ('agents', 0, 'detail', 'digest'), value, allowed, gate.read_regular))
            creative.assert_called_once()
            canon.assert_called_once()

    def test_gate_rejects_agent_digest_in_arbitrary_field(self):
        value = hashlib.sha256(b'synthetic correct digest').hexdigest()
        report = {'other': {'digest': value}, 'agents': [{'name': 'creative_room', 'detail': {'digest': value}}]}
        lines = json.dumps(report, indent=2).splitlines()
        indexes = [i for i, line in enumerate(lines, 1) if value in line]
        from types import SimpleNamespace
        candidates = [SimpleNamespace(type='Hex High Entropy String', line_number=i, secret_value=value) for i in indexes]
        with patch.object(gate, 'reviewed_backup_evidence', return_value=frozenset()), \
             patch.object(evidence, 'creative_digest', return_value=value):
            self.assertFalse(gate.classify(self.root, 'reports/latest.json', lines, candidates[0], set()))
            self.assertTrue(gate.classify(self.root, 'reports/latest.json', lines, candidates[1], set()))


if __name__ == '__main__':
    unittest.main()
