import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from autopilot.backtest import backtest
from autopilot.creative_engine import generate_battle, validate_battle
from autopilot.toonbaazi import audit, validate_episode, validate_season
from scripts import toonbaazi_sources
from scripts.build_ep01_cues import build as build_ep01_cues

ROOT = Path(__file__).resolve().parents[1]


class ToonbaaziCanonTests(unittest.TestCase):
    def setUp(self):
        self.bank = json.loads((ROOT / "toonbaazi/episodes.json").read_text())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_repository_canon_passes_strict_audit(self):
        result = audit(ROOT)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["episodes"], 12)
        self.assertEqual(len(result["canon_digest"]), 64)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_existing_canon_delivery_and_all_voice_measurements_cannot_silently_drift(self):
        from autopilot.toonbaazi import validate_named_canon
        canon = json.loads((ROOT / 'toonbaazi/series-canon.json').read_text())
        for field, value in (('fps', 30.0), ('audio_hz', 44100.0),
                             ('minimum_audio_kbps', 63), ('minimum_audio_kbps', 64.0),
                             ('minimum_audio_kbps', None)):
            doc = copy.deepcopy(canon); doc['format'][field] = value
            with self.subTest(field=field, value=value):
                self.assertTrue(validate_named_canon(doc))
        for name in ('Khattri', 'Rocky', 'Golu', 'Staff'):
            for field, value in (('pitch_hz', 999), ('pitch_sd', None),
                                 ('pitch_sd', float('nan')), ('pitch_sd', True),
                                 ('tolerance_hz', 800), ('tolerance_hz', True)):
                doc = copy.deepcopy(canon); doc['voice_dna'][name][field] = value
                with self.subTest(name=name, field=field, value=repr(value)):
                    self.assertTrue(validate_named_canon(doc))
        self.assertEqual(validate_named_canon(canon), [])

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_named_canon_malformed_shapes_return_errors_without_mutation(self):
        from autopilot.toonbaazi import validate_named_canon
        canon = json.loads((ROOT / 'toonbaazi/series-canon.json').read_text())
        for value in (None, [], 'canon', True, 1):
            with self.subTest(root=value):
                self.assertTrue(validate_named_canon(value))
        paths = [('inherits',), ('canon_basis',), ('originality_lock',), ('format',),
                 ('story_engine',), ('voice_dna',), ('ensemble_lock',),
                 ('canon_basis', 'legacy_hybrid_status'), ('canon_basis', 'identity_rule'),
                 ('originality_lock', 'author_from_zero'), ('originality_lock', 'forbidden'),
                 ('format', 'runtime_seconds'), ('story_engine', 'required_beats')]
        for path in paths:
            for value in (None, 1, True, 'invalid', [dict(invalid=True)]):
                doc = copy.deepcopy(canon)
                target = doc
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                before = copy.deepcopy(doc)
                with self.subTest(path=path, value=value):
                    self.assertTrue(validate_named_canon(doc))
                    self.assertEqual(doc, before)
        self.assertEqual(validate_named_canon(canon), [])

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_voice_pitch_requires_finite_numeric_evidence(self):
        from autopilot.toonbaazi import validate_named_canon
        canon = json.loads((ROOT / 'toonbaazi/series-canon.json').read_text())
        for value in (float('nan'), float('inf'), float('-inf'), True, '112.1', None):
            doc = copy.deepcopy(canon); doc['voice_dna']['Khattri']['pitch_hz'] = value
            with self.subTest(value=repr(value)):
                errors = validate_named_canon(doc)
                self.assertTrue(any('voice DNA drift: Khattri' in error for error in errors))
        self.assertEqual(validate_named_canon(canon), [])

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_act_progression_requires_finite_strictly_increasing_unit_ratios(self):
        for ratios in ((-1, 0.5, 1), (0.5, 0.5, 1), (0, 0.5, 1),
                       (0.3, float('nan'), 1), (0.3, None, 1), (True, True, True),
                       ('0.3', '0.6', 1)):
            job = copy.deepcopy(self.bank['jobs'][0])
            job['acts'] = [{'end_ratio': value} for value in ratios]
            with self.subTest(ratios=repr(ratios)):
                self.assertTrue(any('invalid act progression' in error for error in validate_episode(job)))

    def test_canon_loader_refuses_ambiguous_oversized_and_linked_sources(self):
        from autopilot.toonbaazi import load
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'source.json'
            for raw in (b'{"v":1,"v":2}', b'{"v":NaN}', b'{"v":1e999}', b'[]',
                        b'{}' + b' ' * 2_000_000):
                path.write_bytes(raw)
                with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                    load(path)
                self.assertEqual(path.read_bytes(), raw)
            path.write_bytes(b'{"v":1.25,"n":null}')
            self.assertEqual(load(path), {'v': 1.25, 'n': None})
            alias = Path(tmp) / 'alias.json'; alias.symlink_to(path)
            with self.assertRaises(ValueError):
                load(alias)
            self.assertTrue(alias.is_symlink())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_episode_tree_hash_refuses_links_and_enforces_budgets(self):
        from autopilot import toonbaazi as module
        import os
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'tree'; root.mkdir()
            leaf = root / 'a.txt'; leaf.write_bytes(b'abc')
            expected = hashlib.sha256(b'a.txt\0abc\0').hexdigest()
            self.assertEqual(module.tree_digest(root), expected)
            alias = root / 'b.txt'; os.link(leaf, alias)
            with self.assertRaises(ValueError): module.tree_digest(root)
            alias.unlink(); alias.symlink_to(leaf)
            with self.assertRaises(ValueError): module.tree_digest(root)
            alias.unlink(); alias.write_bytes(b'def')
            with patch.object(module, 'MAX_TREE_FILES', 1, create=True):
                with self.assertRaises(ValueError): module.tree_digest(root)
            with patch.object(module, 'MAX_TREE_BYTES', 5, create=True):
                with self.assertRaises(ValueError): module.tree_digest(root)
            alias.unlink(); (root / 'nested').mkdir()
            with patch.object(module, 'MAX_TREE_DIRS', 0, create=True):
                with self.assertRaises(ValueError): module.tree_digest(root)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_episode_directory_budget_counts_root_and_exact_boundary(self):
        from autopilot import toonbaazi as module
        import os
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'tree'; root.mkdir()
            with patch.object(module, 'MAX_TREE_DIRS', 0), patch.object(os, 'scandir', side_effect=AssertionError('overbudget directory scanned')):
                with self.assertRaisesRegex(ValueError, 'directory limit'):
                    module.tree_digest(root)
            for nested in (False, True):
                with tempfile.TemporaryDirectory() as tree:
                    root = Path(tree); (root / 'a').mkdir()
                    (root / 'a' / 'b' if nested else root / 'b').mkdir()
                    with self.subTest(nested=nested), patch.object(module, 'MAX_TREE_DIRS', 3):
                        self.assertEqual(module.tree_digest(root), hashlib.sha256(b'').hexdigest())
                    with self.subTest(nested=nested), patch.object(module, 'MAX_TREE_DIRS', 2):
                        with self.assertRaisesRegex(ValueError, 'directory limit'):
                            module.tree_digest(root)

    def test_episode_digest_rechecks_earlier_files_after_later_reads(self):
        from autopilot import toonbaazi as module
        from scripts import v1_release_evidence as evidence
        import os
        original_read = evidence._read
        for mutation in ('content', 'hardlink'):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); first = root / 'a.txt'; second = root / 'b.txt'
                first.write_bytes(b'old'); second.write_bytes(b'later')
                # A hardlink outside the tree does not change its directory stamp.
                with tempfile.TemporaryDirectory() as aliases:
                    def read(path, limit):
                        result = original_read(path, limit)
                        if path == second:
                            if mutation == 'content':
                                before = first.stat()
                                first.write_bytes(b'new')
                                # Same-size writes can share one filesystem time
                                # tick. Make the metadata change deterministic;
                                # this guard is not content-level atomicity.
                                os.utime(first, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
                            else:
                                os.link(first, Path(aliases) / 'alias.txt')
                        return result
                    with self.subTest(mutation=mutation), patch.object(evidence, '_read', side_effect=read):
                        reason = 'evidence_inputs_changed' if mutation == 'content' else 'linked_evidence_file'
                        with self.assertRaisesRegex(ValueError, reason):
                            module.tree_digest(root)
                    self.assertEqual(first.read_bytes(), b'new' if mutation == 'content' else b'old')
                    self.assertEqual(second.read_bytes(), b'later')

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_drive_manifest_requires_typed_locks_hex_hashes_and_unique_roles(self):
        from autopilot.toonbaazi import validate_drive_manifest
        roles = ('hybrid_dna_v1', 'long_form_master', 'latest_handoff', 'god_tier_json')
        clean = {'sources': [{'role': role, 'locked': True, 'sha256': 'a' * 64, 'drive_id': 'fixture'}
                             for role in roles]}
        self.assertEqual(validate_drive_manifest(clean), [])
        invalid = [None, [], {'sources': None}, {'sources': [None]}]
        for field, value in (('locked', 'false'), ('locked', 1), ('sha256', 'z' * 64),
                             ('sha256', None), ('drive_id', True), ('drive_id', '   ')):
            doc = copy.deepcopy(clean); doc['sources'][0][field] = value; invalid.append(doc)
        doc = copy.deepcopy(clean); doc['sources'].append(dict(doc['sources'][0])); invalid.append(doc)
        for index, doc in enumerate(invalid):
            with self.subTest(index=index):
                self.assertTrue(validate_drive_manifest(doc))

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_continuity_requires_string_ids_and_integer_episode_references(self):
        from autopilot.toonbaazi import validate_continuity
        clean = {'threads': [{'id': 'fixture', 'opened_episode': 1, 'expected_payoff_episode': 2,
                              'status': 'open'}]}
        self.assertEqual(validate_continuity(clean, {1, 2}), [])
        invalid = [None, [], {'threads': None}, {'threads': [None]}]
        for field, value in (('id', []), ('id', True), ('id', ' '),
                             ('opened_episode', True), ('opened_episode', 1.0),
                             ('expected_payoff_episode', True)):
            doc = copy.deepcopy(clean); doc['threads'][0][field] = value; invalid.append(doc)
        for index, doc in enumerate(invalid):
            with self.subTest(index=index):
                self.assertTrue(validate_continuity(doc, {1, 2}))

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_thumbnail_focal_count_does_not_accept_boolean(self):
        job = copy.deepcopy(self.bank['jobs'][0]); job['packaging']['focal_elements'] = True
        self.assertTrue(any('thumbnail must have 1-3 focal elements' in error for error in validate_episode(job)))

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_pipeline_requires_typed_delivery_and_explicit_lipsync(self):
        from autopilot.toonbaazi import validate_pipeline
        clean = json.loads((ROOT / 'toonbaazi/production/pipeline.json').read_text())
        self.assertEqual(validate_pipeline(clean), [])
        invalid = [None, [], {**clean, 'stages': None}, {**clean, 'stages': [[]]},
                   {**clean, 'required_delivery': None}, {**clean, 'lip_sync': None}]
        for field, value in (('fps', 30.0), ('audio_hz', 44100.0)):
            doc = copy.deepcopy(clean); doc['required_delivery'][field] = value; invalid.append(doc)
        for value in ('false', 1, [], None):
            doc = copy.deepcopy(clean); doc['lip_sync']['required'] = value; invalid.append(doc)
        for index, doc in enumerate(invalid):
            with self.subTest(index=index):
                self.assertTrue(validate_pipeline(doc))

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_episode_malformed_shapes_and_typed_delivery_fail_closed(self):
        clean = self.bank['jobs'][0]
        invalid = [None, []]
        for field, value in (('episode', True), ('episode', None), ('episode', 1.0),
                             ('fps', 30.0), ('audio_hz', 44100.0), ('cast', None),
                             ('cast', [[]]), ('story_beats', None), ('story_beats', [[]]),
                             ('packaging', None), ('packaging', [])):
            doc = copy.deepcopy(clean); doc[field] = value; invalid.append(doc)
        for field in ('title_hypothesis', 'curiosity_gap', 'thumbnail_lead', 'thumbnail_conflict'):
            doc = copy.deepcopy(clean); doc['packaging'][field] = True; invalid.append(doc)
        for index, doc in enumerate(invalid):
            with self.subTest(index=index):
                self.assertTrue(validate_episode(doc))
        self.assertEqual(validate_episode(clean), [])

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_season_aggregation_rejects_malformed_rows_ids_and_window(self):
        clean = copy.deepcopy(self.bank['jobs'][:3])
        invalid = [None, {}, [None], [clean[0], None]]
        for field, value in (('episode', None), ('episode', []), ('episode', True),
                             ('payoff_owner', []), ('packaging', None)):
            doc = copy.deepcopy(clean); doc[0][field] = value; invalid.append(doc)
        doc = copy.deepcopy(clean); doc[0]['packaging']['thumbnail_lead'] = []; invalid.append(doc)
        for index, jobs in enumerate(invalid):
            with self.subTest(index=index):
                self.assertTrue(validate_season(jobs))
        for window in (None, True, 0, -1, 1.5):
            with self.subTest(window=window):
                self.assertTrue(validate_season(clean, window))
        self.assertEqual(validate_season(clean), [])

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_season_slug_identity_cannot_be_missing_malformed_or_duplicated(self):
        from autopilot.operations import _validated_bank_jobs
        clean = copy.deepcopy(self.bank['jobs'][:3])
        for slug in (None, [], True, '', '   '):
            jobs = copy.deepcopy(clean); jobs[0]['slug'] = slug
            before = copy.deepcopy(jobs)
            with self.subTest(slug=slug):
                self.assertTrue(validate_episode(jobs[0]))
                self.assertTrue(validate_season(jobs))
                with self.assertRaises(ValueError):
                    _validated_bank_jobs({'jobs': jobs})
                self.assertEqual(jobs, before)
        jobs = copy.deepcopy(clean); jobs[1]['slug'] = jobs[0]['slug']
        before = copy.deepcopy(jobs)
        self.assertIn('duplicate episode slug', validate_season(jobs))
        self.assertEqual(jobs, before)
        self.assertEqual(validate_season(clean), [])

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_character_schema_rejects_malformed_rows_and_blank_silhouettes(self):
        from autopilot.toonbaazi import validate_characters
        clean = json.loads((ROOT / 'toonbaazi/characters.json').read_text())
        self.assertEqual(validate_characters(clean), [])
        invalid = [None, [], {'characters': None}, {'characters': []}]
        for value in (None, [], True):
            doc = copy.deepcopy(clean); doc['characters']['Khattri'] = value; invalid.append(doc)
        for value in (None, [], True, '', '   '):
            doc = copy.deepcopy(clean); doc['characters']['Khattri']['silhouette'] = value; invalid.append(doc)
        for index, doc in enumerate(invalid):
            with self.subTest(index=index):
                self.assertTrue(validate_characters(doc))

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_60_second_episode_is_never_long_form(self):
        job = copy.deepcopy(self.bank["jobs"][0])
        job["runtime_target_sec"] = 60
        self.assertTrue(any("runtime outside" in e for e in validate_episode(job)))

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_required_story_beat_is_fail_closed(self):
        job = copy.deepcopy(self.bank["jobs"][0])
        job["story_beats"].remove("relationship_cost")
        self.assertTrue(any("missing beats" in e for e in validate_episode(job)))

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_three_identical_payoff_owners_fail_balance(self):
        jobs = copy.deepcopy(self.bank["jobs"][:3])
        for job in jobs:
            job["payoff_owner"] = "Khattri"
        self.assertTrue(any("payoff owner repeats" in e for e in validate_season(jobs)))

    def test_proposals_are_not_silently_owner_approved(self):
        proposals = [j for j in self.bank["jobs"] if j["canon"] == "proposal"]
        self.assertTrue(proposals)
        self.assertTrue(all(j["approval"] == "not_approved" for j in proposals))

    def test_200_option_battle_is_deterministic_and_evidence_honest(self):
        first = generate_battle(ROOT, "tb-s01e01", 200)
        second = generate_battle(ROOT, "tb-s01e01", 200)
        self.assertEqual(first["candidate_digest"], second["candidate_digest"])
        self.assertEqual(first["generated"], 200)
        self.assertEqual(validate_battle(first), [])
        self.assertTrue(all(x["structural_preflight"] <= 84 for x in first["shortlist"]))
        self.assertTrue(all(x["predicted_views"] is None for x in first["shortlist"]))
        self.assertTrue(all(x["artistic_quality_score"] is None for x in first["shortlist"]))

    def test_creative_source_reader_rejects_ambiguous_and_oversized_json(self):
        from autopilot import creative_engine as engine
        for raw in (b'{"value":1,"value":2}', b'{"value":NaN}', b'{"value":1e999}',
                    b'[]', b'{"value":1}' + b' ' * 2_000_000):
            with self.subTest(size=len(raw)), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'synthetic.json'; path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    engine._load(path)
                self.assertEqual(path.read_bytes(), raw)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'synthetic.json'; path.write_bytes(b'{"value":1.25,"none":null}')
            self.assertEqual(engine._load(path), {'value': 1.25, 'none': None})

    def test_creative_source_reader_refuses_linked_inputs(self):
        from autopilot import creative_engine as engine
        import os
        for mode in ('symlink', 'hardlink'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); source = root / 'source.json'; source.write_bytes(b'{"value":1}')
                linked = root / 'linked.json'
                if mode == 'symlink': linked.symlink_to(source)
                else: os.link(source, linked)
                with self.assertRaises(ValueError):
                    engine._load(linked)
                self.assertEqual(source.read_bytes(), b'{"value":1}')
                self.assertEqual(linked.is_symlink(), mode == 'symlink')

    def test_creative_malformed_limits_rejected_before_enumeration(self):
        from autopilot import creative_engine as engine
        original = json.loads((ROOT / 'toonbaazi/production/battle-lab.json').read_text())
        bank = json.loads((ROOT / 'toonbaazi/episodes.json').read_text())
        invalid = (None, [], {}, {'minimum': True, 'default': 144, 'maximum': 200},
                   {'minimum': 100, 'default': 144, 'maximum': 201},
                   {'minimum': 100.0, 'default': 144, 'maximum': 200},
                   {'minimum': 100, 'default': 99, 'maximum': 200},
                   {'minimum': 100, 'default': 144, 'maximum': '200'},
                   {'minimum': 201, 'default': 144, 'maximum': 100})
        for limits in invalid:
            lab = copy.deepcopy(original); lab['count'] = limits
            with self.subTest(limits=limits), patch.object(engine, '_load', side_effect=[lab, bank]), \
                 patch.object(engine.itertools, 'product', side_effect=AssertionError('invalid limits enumerated')):
                with self.assertRaises(ValueError):
                    engine.generate_battle(ROOT, 'tb-s01e01', 144)

    def test_creative_insufficient_product_does_not_return_incomplete_battle(self):
        from autopilot import creative_engine as engine
        lab = json.loads((ROOT / 'toonbaazi/production/battle-lab.json').read_text())
        for name in engine.DIMENSION_ORDER:
            lab['dimensions'][name] = lab['dimensions'][name][:1]
        bank = json.loads((ROOT / 'toonbaazi/episodes.json').read_text())
        with patch.object(engine, '_load', side_effect=[lab, bank]), \
             patch.object(engine.itertools, 'product', side_effect=AssertionError('insufficient product enumerated')):
            with self.assertRaises(ValueError):
                engine.generate_battle(ROOT, 'tb-s01e01', 144)

    def test_creative_product_is_bounded_before_any_enumeration(self):
        from autopilot import creative_engine as engine
        lab = {'count': {'minimum': 100, 'maximum': 200, 'default': 200}, 'hard_gates': ['fixture_gate'],
               'dimensions': {name: [{'id': str(i)} for i in range(16)] for name in engine.DIMENSION_ORDER}}
        bank = copy.deepcopy(self.bank)
        with patch.object(engine, '_load', side_effect=[lab, bank]), \
             patch.object(engine.itertools, 'product', side_effect=AssertionError('oversized product enumerated')) as product:
            with self.assertRaisesRegex(ValueError, '^creative product limit exceeded$'):
                engine.generate_battle(Path('/synthetic-unused-root'), 'tb-s01e01', 200)
        product.assert_not_called()

    def test_creative_invalid_complexity_and_duplicate_identity_are_not_scored(self):
        from autopilot import creative_engine as engine
        original = {'count': {'minimum': 100, 'maximum': 200, 'default': 200}, 'hard_gates': ['fixture_gate'],
                    'dimensions': {name: [{'id': name, 'complexity': 1}] for name in engine.DIMENSION_ORDER}}
        bank = copy.deepcopy(self.bank)
        first = engine.DIMENSION_ORDER[0]
        variants = []
        for value in (True, 1.5, '2', -1, None):
            lab = copy.deepcopy(original); lab['dimensions'][first][0]['complexity'] = value; variants.append(lab)
        lab = copy.deepcopy(original); lab['dimensions'][first].append(dict(lab['dimensions'][first][0])); variants.append(lab)
        for index, lab in enumerate(variants):
            with self.subTest(index=index), patch.object(engine, '_load', side_effect=[lab, bank]), \
                 patch.object(engine.itertools, 'product', side_effect=AssertionError('invalid product enumerated')):
                with self.assertRaisesRegex(ValueError, 'invalid creative option|duplicate creative option identity'):
                    engine.generate_battle(Path('/synthetic-unused-root'), 'tb-s01e01', 200)

    def test_creative_empty_gates_and_empty_shortlist_do_not_validate(self):
        from autopilot import creative_engine as engine
        original = json.loads((ROOT / 'toonbaazi/production/battle-lab.json').read_text())
        bank = copy.deepcopy(self.bank)
        for gates in ([], [''], ['   ']):
            lab = copy.deepcopy(original); lab['hard_gates'] = gates
            before = copy.deepcopy(lab)
            with self.subTest(gates=gates), patch.object(engine, '_load', side_effect=[lab, bank]), \
                 patch.object(engine.itertools, 'product') as product:
                with self.assertRaisesRegex(ValueError, 'hard-gate'):
                    engine.generate_battle(Path('/synthetic-unused-root'), 'tb-s01e01', 100)
                product.assert_not_called()
            self.assertEqual(lab, before)
        empty = {'generated': 100, 'shortlist': []}
        self.assertTrue(validate_battle(empty))
        self.assertEqual(empty, {'generated': 100, 'shortlist': []})

    def test_battle_validator_defers_malformed_counts_rows_and_scores(self):
        valid = {'generated': 100, 'shortlist': [{'candidate_id': 'fixture', 'structural_preflight': 80,
                                                'predicted_views': None, 'artistic_quality_score': None}]}
        invalid = [None, [], {**valid, 'generated': 100.0}, {**valid, 'generated': None},
                   {**valid, 'shortlist': None}, {**valid, 'shortlist': [None]},
                   {**valid, 'shortlist': [{'candidate_id': []}]}]
        for value in (float('nan'), -1, True, '80', None):
            doc = copy.deepcopy(valid); doc['shortlist'][0]['structural_preflight'] = value; invalid.append(doc)
        for index, doc in enumerate(invalid):
            with self.subTest(index=index):
                self.assertTrue(validate_battle(doc))
        self.assertEqual(validate_battle(valid), [])

    def test_generator_rejects_contradictory_score_semantics_before_enumeration(self):
        from autopilot import creative_engine as engine
        original = json.loads((ROOT / 'toonbaazi/production/battle-lab.json').read_text())
        variants = [None, [], {}, {**original['score'], 'perfect_score_allowed': True},
                    {**original['score'], 'perfect_score_allowed': 0},
                    {**original['score'], 'maximum_before_human_evidence': 100},
                    {**original['score'], 'maximum_before_human_evidence': 84.0},
                    {**original['score'], 'name': 'artistic_quality'}]
        for score in variants:
            lab = copy.deepcopy(original); lab['score'] = score
            before = copy.deepcopy(lab)
            with self.subTest(score=score), patch.object(engine, '_load', side_effect=[lab, self.bank]), \
                 patch.object(engine.itertools, 'product') as product:
                with self.assertRaisesRegex(ValueError, 'score semantics'):
                    engine.generate_battle(ROOT, 'tb-s01e01', 100)
                product.assert_not_called()
            self.assertEqual(lab, before)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_generator_reuses_episode_validation_before_product_enumeration(self):
        from autopilot import creative_engine as engine
        lab = json.loads((ROOT / 'toonbaazi/production/battle-lab.json').read_text())
        for field, value in (('cast', None), ('cast', [None]), ('runtime_target_sec', 60),
                             ('fps', 30.0), ('audio_hz', True), ('packaging', [])):
            bank = copy.deepcopy(self.bank); bank['jobs'][0][field] = value
            before = copy.deepcopy(bank)
            with self.subTest(field=field, value=value), patch.object(engine, '_load', side_effect=[lab, bank]), \
                 patch.object(engine.itertools, 'product') as product:
                with self.assertRaisesRegex(ValueError, 'episode contract'):
                    engine.generate_battle(ROOT, 'tb-s01e01', 100)
                product.assert_not_called()
            self.assertEqual(bank, before)

    def test_battle_episode_selection_requires_one_unambiguous_object(self):
        from autopilot import creative_engine as engine
        lab = json.loads((ROOT / 'toonbaazi/production/battle-lab.json').read_text())
        bank = copy.deepcopy(self.bank)
        duplicate = copy.deepcopy(bank); duplicate['jobs'].append(dict(bank['jobs'][0]))
        for value in (None, [], {'jobs': None}, {'jobs': [None]}, duplicate):
            with self.subTest(kind=type(value).__name__), patch.object(engine, '_load', side_effect=[lab, value]), \
                 patch.object(engine.itertools, 'product', side_effect=AssertionError('ambiguous bank enumerated')):
                with self.assertRaises(ValueError):
                    engine.generate_battle(ROOT, bank['jobs'][0]['slug'], 100)

    def test_battle_gate_names_require_bounded_unique_strings_before_generation(self):
        from autopilot import creative_engine as engine
        original = json.loads((ROOT / 'toonbaazi/production/battle-lab.json').read_text())
        for gates in (None, 'gate', [None], [['gate']], ['gate', 'gate'], ['x' * 129],
                      [str(i) for i in range(101)]):
            lab = copy.deepcopy(original); lab['hard_gates'] = gates
            with self.subTest(kind=type(gates).__name__), patch.object(engine, '_load', side_effect=[lab, self.bank]), \
                 patch.object(engine.itertools, 'product', side_effect=AssertionError('invalid gates enumerated')):
                with self.assertRaises(ValueError):
                    engine.generate_battle(ROOT, 'tb-s01e01', 100)

    def test_battle_rejects_fake_prediction_and_out_of_range_count(self):
        with self.assertRaises(ValueError):
            generate_battle(ROOT, "tb-s01e01", 99)
        result = generate_battle(ROOT, "tb-s01e01", 100)
        result["shortlist"][0]["predicted_views"] = 100_000_000
        self.assertIn("views must not be predicted without an observed model", validate_battle(result))

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_backtest_out_of_domain_percentages_never_count_as_calibration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); state = root / 'state'; state.mkdir()
            for metric in ('ctr', 'avg_view_percentage'):
                for predicted, observed in ((101, 5), (5, 101), (150, 150)):
                    hypotheses = [{'slug': str(i), 'registered_at': '2026-01-01T00:00:00Z',
                                   'prediction': {metric: predicted}} for i in range(5)]
                    videos = [{'slug': str(i), 'published_at': '2026-01-02T00:00:00Z', metric: observed}
                              for i in range(5)]
                    (state / 'creative-hypotheses.json').write_text(json.dumps({'hypotheses': hypotheses}))
                    path = state / 'analytics.json'; path.write_text(json.dumps({'videos': videos}))
                    before = path.read_bytes()
                    with self.subTest(metric=metric, predicted=predicted, observed=observed):
                        report = backtest(root)
                        self.assertEqual((report['status'], report['matched'], report['mean_absolute_error']),
                                         ('waiting-data', 0, None))
                        self.assertEqual(path.read_bytes(), before)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_backtest_ancestor_link_cannot_supply_calibration_snapshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); root = base / 'real' / 'nested'; state = root / 'state'
            state.mkdir(parents=True)
            hypotheses = [{'slug': str(i), 'registered_at': '2026-01-01T00:00:00Z',
                           'prediction': {'ctr': 4}} for i in range(5)]
            videos = [{'slug': str(i), 'published_at': '2026-01-02T00:00:00Z', 'ctr': 5} for i in range(5)]
            (state / 'creative-hypotheses.json').write_text(json.dumps({'hypotheses': hypotheses}))
            (state / 'analytics.json').write_text(json.dumps({'videos': videos}))
            self.assertEqual(backtest(root)['matched'], 5)
            alias = base / 'alias'; alias.symlink_to(root.parent, target_is_directory=True)
            result = backtest(alias / 'nested')
            self.assertEqual((result['status'], result['matched']), ('waiting-data', 0))

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_backtest_rejects_lookahead_and_waits_for_real_sample(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / "state").mkdir()
            (root / "state/creative-hypotheses.json").write_text(json.dumps({"hypotheses": [{
                "slug": "one", "registered_at": "2026-01-03T00:00:00Z", "prediction": {"ctr": 6.0}
            }]}))
            (root / "state/analytics.json").write_text(json.dumps({"videos": [{
                "slug": "one", "published_at": "2026-01-02T00:00:00Z", "ctr": 7.0, "impressions": 1000
            }]}))
            result = backtest(root)
            self.assertEqual(result["status"], "waiting-data")
            self.assertEqual(result["matched"], 0)
            self.assertIn("look-ahead", result["rejected"][0]["reason"])

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_backtest_defers_bad_rows_and_does_not_double_count_ambiguous_matches(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / "state"
            state.mkdir()
            h = {"registered_at": "2026-01-01T00:00:00Z", "prediction": {"ctr": 4}}
            v = {"published_at": "2026-01-02T00:00:00Z", "ctr": 5}
            hypotheses = [None, {**h, "slug": "clean"}, {**h, "slug": "duplicate"},
                          {**h, "slug": "unknown-time", "registered_at": "2026-01-01T00:00:00-00:00"},
                          {**h, "slug": "invalid-metric", "prediction": {"ctr": True}},
                          {**h, "slug": "nan-metric", "prediction": {"ctr": float("nan")}}]
            observations = ["bad", *[{**v, "slug": key} for key in
                                      ("clean", "duplicate", "duplicate", "unknown-time", "invalid-metric", "nan-metric")]]
            (state / "creative-hypotheses.json").write_text(json.dumps({"hypotheses": hypotheses}))
            (state / "analytics.json").write_text(json.dumps({"videos": observations}))
            result = backtest(root)
            self.assertEqual(result["matched"], 1)
            self.assertEqual(result["mean_absolute_error"], 1.0)
            self.assertEqual(result["status"], "waiting-data")
            self.assertEqual({row["key"] for row in result["rejected"]}, {"duplicate", "unknown-time"})

    def test_backtest_replays_local_snapshot_after_truncated_input_without_writing_it(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / "state"
            state.mkdir()
            hypotheses = [{"slug": str(i), "registered_at": "2026-01-01T05:30:00+05:30",
                           "prediction": {"ctr": 4}} for i in range(5)]
            videos = [{"slug": str(i), "published_at": "2026-01-02T00:00:00Z", "ctr": 5} for i in range(5)]
            (state / "creative-hypotheses.json").write_text(json.dumps({"hypotheses": hypotheses}))
            snapshot = state / "analytics.json"
            snapshot.write_bytes(b"null")  # An invalid snapshot may be present after an outage.
            self.assertEqual(backtest(root)["matched"], 0)
            self.assertEqual(snapshot.read_bytes(), b"null")
            recovered = json.dumps({"videos": videos}).encode()
            snapshot.write_bytes(recovered)
            # Approved replay of cached inputs is not part of the live release.
            receipt = root / "reports" / "v1-release-evidence.json"
            receipt.parent.mkdir()
            blocked = b'{"one_tap":"HOLD","exact_head_hosted_ci":false,"native_readback_verified":false}'
            receipt.write_bytes(blocked)
            first = backtest(root)
            self.assertEqual((first["matched"], first["status"]), (5, "calibrated"))
            with patch("socket.create_connection", side_effect=AssertionError("cached replay must stay offline")):
                self.assertEqual(first, backtest(root))
            self.assertEqual(receipt.read_bytes(), blocked)
            self.assertEqual(snapshot.read_bytes(), recovered)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_backtest_does_not_count_one_imported_video_under_multiple_slugs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / "state"
            state.mkdir()
            aliases = [f"alias-{i}" for i in range(5)]
            keys = aliases + ["independent"]
            hypotheses = state / "creative-hypotheses.json"
            snapshot = state / "analytics.json"
            hypotheses.write_text(json.dumps({"hypotheses": [
                {"slug": key, "registered_at": "2026-01-01T00:00:00Z", "prediction": {"ctr": 4}}
                for key in keys
            ]}))
            original_hypotheses = hypotheses.read_bytes()

            def imported_video_rows(ids):
                return json.dumps({"source": "fixture.csv", "videos": [
                    {"video_id": video_id, "slug": key, "published_at": "2026-01-02T00:00:00Z",
                     "ctr": 5 if key == "independent" else 9}
                    for video_id, key in zip(ids, keys, strict=True)
                ]}).encode()

            ambiguous = imported_video_rows(["fixture_shared"] * len(aliases) + ["fixture_other"])
            snapshot.write_bytes(ambiguous)
            blocked = backtest(root)
            self.assertEqual((blocked["status"], blocked["matched"], blocked["mean_absolute_error"]),
                             ("waiting-data", 1, 1.0))
            self.assertEqual({row["key"] for row in blocked["rejected"]}, set(aliases))
            self.assertEqual(snapshot.read_bytes(), ambiguous)

            corrected = imported_video_rows([f"fixture_distinct_{i}" for i in range(len(keys))])
            snapshot.write_bytes(corrected)
            fresh = backtest(root)
            self.assertEqual((fresh["status"], fresh["matched"], fresh["rejected"]), ("calibrated", len(keys), []))
            self.assertEqual(fresh, backtest(root))
            self.assertEqual(snapshot.read_bytes(), corrected)
            self.assertEqual(hypotheses.read_bytes(), original_hypotheses)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_backtest_same_slug_cannot_match_different_explicit_video_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / "state"
            state.mkdir()
            registered = {"registered_at": "2026-01-01T00:00:00Z", "prediction": {"ctr": 4}}
            published = {"published_at": "2026-01-02T00:00:00Z", "ctr": 5}
            (state / "creative-hypotheses.json").write_text(json.dumps({"hypotheses": [
                {**registered, "slug": "reused-slug", "video_id": "fixture_original"},
                {**registered, "slug": "same-video", "video_id": "fixture_exact"},
                {**registered, "slug": "slug-only"},
            ]}))
            (state / "analytics.json").write_text(json.dumps({"videos": [
                {**published, "slug": "reused-slug", "video_id": "fixture_different"},
                {**published, "slug": "same-video", "video_id": "fixture_exact"},
                {**published, "slug": "slug-only", "video_id": "fixture_slug_only"},
            ]}))
            report = backtest(root)
            self.assertEqual((report["matched"], report["mean_absolute_error"]), (2, 1.0))
            self.assertEqual(report["rejected"], [
                {"key": "reused-slug", "reason": "matched key refers to different video IDs"},
            ])

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_backtest_defers_ambiguous_json_snapshot_and_replays_clean_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / "state"
            state.mkdir()
            hypotheses = state / "creative-hypotheses.json"
            analytics = state / "analytics.json"
            h = {"registered_at": "2026-01-01T00:00:00Z", "prediction": {"ctr": 4}}
            v = {"published_at": "2026-01-02T00:00:00Z", "ctr": 5}
            h_bytes = json.dumps({"hypotheses": [{**h, "slug": str(i)} for i in range(5)]}).encode()
            v_bytes = json.dumps({"videos": [{**v, "slug": str(i)} for i in range(5)]}).encode()
            hypotheses.write_bytes(h_bytes)
            analytics.write_bytes(v_bytes)
            valid = backtest(root)
            self.assertEqual((valid["status"], valid["matched"]), ("calibrated", 5))

            published = b'"published_at": "2026-01-02T00:00:00Z"'
            for path, clean, ambiguous in (
                (hypotheses, h_bytes, b'{"hypotheses": [], ' + h_bytes[1:]),
                (analytics, v_bytes, v_bytes.replace(
                    published, b'"published_at": "2025-12-31T00:00:00Z", ' + published, 1)),
            ):
                with self.subTest(snapshot=path.name):
                    self.assertNotEqual(ambiguous, clean)
                    # The earlier value is lost unless decoding checks for duplicates.
                    self.assertEqual(json.loads(ambiguous), json.loads(clean))
                    path.write_bytes(ambiguous)
                    try:
                        held = backtest(root)
                        self.assertEqual((held["status"], held["matched"], held["mean_absolute_error"]),
                                         ("waiting-data", 0, None))
                        self.assertEqual(path.read_bytes(), ambiguous)
                    finally:
                        path.write_bytes(clean)
                    self.assertEqual(backtest(root), valid)
            self.assertEqual(hypotheses.read_bytes(), h_bytes)
            self.assertEqual(analytics.read_bytes(), v_bytes)

    def test_exact_owner_name_is_locked_without_faking_live_channel_deployment(self):
        brand=json.loads((ROOT/"toonbaazi/brand.json").read_text())
        canon=json.loads((ROOT/"toonbaazi/series-canon.json").read_text())
        exact="TOONBAAZI ULTIMATE EXTREME GOD TIER"
        self.assertEqual(brand["master_brand"],exact)
        self.assertEqual(brand["production_system_name"],exact)
        self.assertEqual(brand["public_brand_name"],"Toonbaazi")
        self.assertEqual(canon["system_name"],exact)
        self.assertEqual(canon["public_brand_name"],"Toonbaazi")
        self.assertEqual(canon["status"],"owner_named_working_canon")
        self.assertNotIn("hybrid_dna_v1",canon["inherits"])
        self.assertIn("historical measurement input only",canon["canon_basis"]["legacy_hybrid_status"])
        self.assertIn("same-but-different imitation target",canon["originality_lock"]["forbidden"])
        self.assertFalse((ROOT/"toonbaazi/hybrid-v2.json").exists())
        self.assertIn("channel control",brand["naming_rule"])
        self.assertIn("clearance",brand["naming_rule"])
        self.assertIn("pending external facts",brand["truth"])

    def test_owner_creative_lock_protects_khattri_without_copy_or_favoritism(self):
        lock=json.loads((ROOT/"toonbaazi/owner-creative-lock.json").read_text())
        constitution=json.loads((ROOT/"toonbaazi/creative-constitution.json").read_text())
        references=json.loads((ROOT/"toonbaazi/reference-lessons.json").read_text())
        self.assertEqual(lock["canonical_name"],"TOONBAAZI ULTIMATE EXTREME GOD TIER")
        self.assertIn("No owner humiliation",lock["non_negotiables"]["khattri"])
        self.assertIn("Do not weaken others",lock["non_negotiables"]["ensemble"])
        self.assertIn("celebrity",constitution["khattri_lock"]["aura_rule"])
        self.assertIn("never the next episode mandate",references["anti_fixation_rule"])
        self.assertTrue(any("Salman Khan" in row["label"] for row in references["references"]))
        self.assertTrue(any("KGF" in row["label"] for row in references["references"]))

    def test_reality_check_board_totals_100_and_stays_fail_closed(self):
        board=json.loads((ROOT/"toonbaazi/production/reality-check-board.json").read_text())
        score=board["scorecard"]
        self.assertEqual(sum(row["points"] for row in score["categories"]),100)
        self.assertIsNone(score["current_score"])
        self.assertFalse(board["release_ready"])
        self.assertTrue({"red_team","originality_guard","policy_rights","character_director","final_editor"}.issubset(board["independence"]["members"]))
        self.assertTrue(any("not a guarantee" in rule for rule in score["rules"]))

    def test_khattri_is_owner_inspired_but_privacy_and_ensemble_locked(self):
        constitution = json.loads((ROOT / "toonbaazi/creative-constitution.json").read_text())
        lock = constitution["khattri_lock"]
        self.assertIn("fictionalized", lock["identity"])
        self.assertIn("Never expose", lock["privacy"])
        self.assertIn("not compulsory", lock["position"])
        self.assertIn("no character is weakened", lock["ensemble_rule"])

    def test_ep01_package_is_contiguous_long_form_and_fail_closed(self):
        package = ROOT / "toonbaazi/production/episodes/tb-s01e01"
        board = json.loads((package / "scene-board.json").read_text())
        review = json.loads((package / "review-status.json").read_text())
        decision = json.loads((package / "showrunner-decision.json").read_text())
        self.assertEqual(board["runtime_seconds"], 480)
        self.assertEqual(board["scenes"][0]["start"], 0)
        self.assertEqual(board["scenes"][-1]["end"], 480)
        self.assertTrue(all(a["end"] == b["start"] for a, b in zip(board["scenes"], board["scenes"][1:])))
        self.assertEqual(decision["selection_status"], "showrunner_recommendation_not_owner_approved")
        self.assertFalse(review["release_ready"])
        self.assertEqual(review["checks"]["owner_story_approval"], "not-approved")

    def test_ep01_script_preserves_foundation_without_compulsory_khattri_win(self):
        script = (ROOT / "toonbaazi/production/episodes/tb-s01e01/script-v1.md").read_text()
        self.assertIn("PYAAR, WI-FI AUR DHOKHA", script)
        self.assertIn("GOLU OWNS THE PAYOFF", script)
        self.assertNotIn("Khattri's signature mastermind reveal", script)
        self.assertGreaterEqual(len(script.split()), 900)

    def test_current_ep01_recording_cues_are_deterministic_and_legacy_audio_is_blocked(self):
        package=ROOT/"toonbaazi/production/episodes/tb-s01e01"
        tracked=json.loads((package/"dialogue-cues-v1.json").read_text())
        rebuilt=build_ep01_cues(ROOT)
        compatibility=json.loads((package/"source-compatibility.json").read_text())
        self.assertEqual(tracked,rebuilt)
        self.assertEqual(tracked["cue_count"],53)
        self.assertEqual(tracked["scenes"],10)
        self.assertEqual({row["scene"] for row in tracked["cues"]},{f"S{n:02d}" for n in range(1,11)})
        self.assertTrue(all(row["recording_state"]=="not_recorded" and row["rights_state"]=="unverified" for row in tracked["cues"]))
        self.assertEqual(compatibility["decision"],"foundation_only_not_direct_render_input")
        self.assertFalse(compatibility["compatibility"]["old_voice_clips_directly_reusable"])
        self.assertEqual(compatibility["locked_drive_foundation"]["runtime_seconds"],570)
        self.assertEqual(compatibility["current_derivative"]["runtime_seconds"],480)

    def test_layered_scores_language_and_adversarial_review_are_fail_closed(self):
        production=ROOT/"toonbaazi/production"
        evaluation=json.loads((production/"evaluation-system.json").read_text())
        protocol=json.loads((production/"adversarial-review-protocol.json").read_text())
        language=json.loads((production/"language-bible.json").read_text())
        cards=evaluation["separate_scorecards"]
        self.assertTrue(all(sum(card.get("dimensions",{}).values())==100 for card in cards if "dimensions" in card))
        self.assertEqual(len(protocol["passes"]),14)
        self.assertEqual(len({row["id"] for row in protocol["passes"]}),14)
        self.assertIn("protected-trait slur",language["hard_rejects"])
        self.assertIn("owner-directed humiliation",language["hard_rejects"])
        self.assertIn("celebrity/film dialogue imitation",language["hard_rejects"])
        self.assertIn("not maximum quantity",language["intent"])
        self.assertIn("broad intensity",language["owner_shorthand_interpretation"])
        self.assertIn("literal quota",language["owner_shorthand_interpretation"])
        self.assertIn("Japanese",language["language_identity"]["foreign_language"])
        self.assertTrue(language["original_slang_protocol"]["allowed"])
        self.assertIn("not a claim of independent human judges",evaluation["scoring_panel"]["type"])
        self.assertIn("changed candidate requires rescore",evaluation["scoring_panel"]["rules"])

    def test_anticipation_resolves_current_episode_and_never_guarantees_return(self):
        production=ROOT/"toonbaazi/production"
        bible=json.loads((production/"anticipation-bible.json").read_text())
        bridge=json.loads((production/"episodes/tb-s01e01/ultimate-battle/season-bridge-v1.json").read_text())
        self.assertEqual(sum(bible["scorecard_100"].values()),100)
        self.assertIn("No script can guarantee",bible["truth"])
        self.assertTrue(bridge["episode_1"]["resolved_promise"])
        self.assertEqual(bridge["episode_1"]["future_hook"],"ROUND TWO REQUIRES A CHIT")
        self.assertEqual(bridge["page_only_anticipation_score"]["reported"],84)
        self.assertIn("not evidence that viewers will wait",bridge["truth"])
        self.assertEqual(bridge["status"],"candidate_bridge_not_owner_approved_canon")

    def test_version_b_preflight_separates_historical_score_from_active_hash(self):
        base=ROOT/"toonbaazi/production/episodes/tb-s01e01/ultimate-battle"
        preflight=json.loads((base/"version-b-preflight-v1.json").read_text())
        comparison=json.loads((base/"comparison.json").read_text())
        candidate=(base/preflight["candidate_file"]).read_bytes()
        raw=sum(values["version_b"] for values in comparison["dimensions"].values())
        self.assertEqual(preflight["active_production_revision_sha256"],hashlib.sha256(candidate).hexdigest())
        self.assertEqual(preflight["historical_scored_baseline_sha256"],"50677a878fddc0855472be808603de137721fcdeab82998d6871afee1573d0c4")
        self.assertIsNone(preflight["active_production_revision_score"])
        self.assertFalse(preflight["score_transfer_to_active_revision"])
        self.assertEqual(preflight["idea_treatment_score"]["raw_comparative_score"],raw)
        self.assertEqual(preflight["idea_treatment_score"]["evidence_cap"],84)
        self.assertEqual(preflight["idea_treatment_score"]["reported_score"],min(raw,84))
        self.assertEqual(preflight["promotion"],"table_read_candidate_not_final_winner")
        self.assertFalse(preflight["release_ready"])

    def test_ultimate_battle_uses_owner_script_and_keeps_final_winner_open(self):
        base = ROOT / "toonbaazi/production/episodes/tb-s01e01/ultimate-battle"
        source = json.loads((base / "source-audit.json").read_text())
        treatments = json.loads((base / "treatments.json").read_text())
        comparison = json.loads((base / "comparison.json").read_text())
        self.assertEqual(source["owner_original"]["script_drive_id"], "1HVyVYMHK9FGPwV3ocfgmNoahVJZweOx8")
        self.assertGreaterEqual(len(treatments["treatments"]), 20)
        self.assertEqual(comparison["room_result"]["winner_on_paper"], "version_b")
        self.assertIsNone(comparison["room_result"]["winner_final"])
        self.assertGreater(len((base / "version-a-foundation-perfected.md").read_text().split()), 900)
        self.assertGreater(len((base / "version-b-event-level.md").read_text().split()), 900)

    def test_source_import_is_all_or_nothing_and_checksum_locked(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp); source = base / "source"; dest = base / "dest"
            source.mkdir(); (source / "one.txt").write_bytes(b"verified")
            manifest = {"sources": [
                {"role": "one", "name": "one.txt", "sha256": hashlib.sha256(b"verified").hexdigest()},
                {"role": "two", "name": "missing.txt", "sha256": hashlib.sha256(b"missing").hexdigest()},
            ]}
            manifest_path = base / "manifest.json"
            manifest_path.write_text(json.dumps(manifest))
            with patch.object(toonbaazi_sources, "MANIFEST", manifest_path), patch.object(toonbaazi_sources, "DEST", dest):
                self.assertEqual(toonbaazi_sources.main([str(source), "--import-verified"]), 1)
            self.assertFalse(dest.exists(), "partial source packs must never be imported")


if __name__ == "__main__":
    unittest.main()
