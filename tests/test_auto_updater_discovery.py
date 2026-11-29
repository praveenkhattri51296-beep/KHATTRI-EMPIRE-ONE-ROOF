import importlib.util
import hashlib
import warnings
import zipfile
from unittest.mock import patch
import json
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
UPDATER_PATH = (
    REPO_ROOT
    / "kit-source-v11.23"
    / "app"
    / "scripts"
    / "auto_updater.py"
)
_spec = importlib.util.spec_from_file_location("_kit_auto_updater_discovery", UPDATER_PATH)
UPDATER = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(UPDATER)


class PackageMemberIdentityTests(unittest.TestCase):
    def test_watch_report_write_failure_warns_and_next_pass_recovers(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as td:
            kit = Path(td) / 'kit'
            runtime = kit / 'runtime'
            runtime.mkdir(parents=True)
            observer = SimpleNamespace(
                _physical_kit_root=Mock(return_value=kit),
                _plain_local_info=Mock(return_value=True),
                observe_bound_v1_update_feed=Mock(return_value=(None, 'feed_waiting')),
                _replace_bridge_report=Mock(side_effect=[OSError('private-path'), None]))
            with patch.object(UPDATER, '_core_live_slot', return_value=True), \
                 patch.object(UPDATER, '_load_v1_watch_observer', return_value=observer), \
                 patch.object(UPDATER, '_build_status', return_value={'synthetic':True}), \
                 patch.object(UPDATER.time, 'sleep', side_effect=[None, KeyboardInterrupt]), \
                 patch('builtins.print') as output:
                self.assertEqual(UPDATER.main(['--watch', '--kit-root', str(kit), '--runtime', str(runtime)]), 0)
            self.assertEqual(observer._replace_bridge_report.call_count, 2)
            self.assertIn(unittest.mock.call('AUTO_UPDATE_WATCH_HOLD reason=status_write_failed', flush=True), output.call_args_list)
            self.assertFalse(any('private-path' in str(call) for call in output.call_args_list))

    def test_reserved_apply_and_rollback_modes_refuse_before_any_runtime_action(self):
        import contextlib
        import io
        import itertools
        flags = ('--once', '--watch', '--rollback', '--dry-run')
        # Every apply/rollback combination is held, including conflicting flags.
        # Watch-only is the existing separately guarded observer, not an apply.
        for mask in itertools.product((False, True), repeat=len(flags)):
            args = [flag for flag, enabled in zip(flags, mask) if enabled]
            if '--watch' in args and '--once' not in args and '--rollback' not in args:
                continue
            with self.subTest(args=args), contextlib.ExitStack() as stack:
                probes = [stack.enter_context(patch.object(UPDATER, name, side_effect=AssertionError('runtime action before refusal')))
                          for name in ('check_once', 'apply_update', 'rollback_once', '_load_v1_watch_observer')]
                output = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                self.assertEqual(UPDATER.main(args), 2)
                self.assertIn('REFUSED', output.getvalue())
                for probe in probes:
                    probe.assert_not_called()

    def test_duplicate_and_windows_alias_members_are_not_verified(self):
        payload = b'synthetic-package-data'
        digest = hashlib.sha256(payload).hexdigest()
        cases = [
            (['KHATTRI-SUPREME-V1/app/a.py']*2, {'app/a.py':digest}),
            (['KHATTRI-SUPREME-V1/app/a.py','app/a.py'], {'app/a.py':digest}),
            (['app/a.py','app/A.py'], {'app/a.py':digest,'app/A.py':digest}),
            (['app/a.py','app/a.py.'], {'app/a.py':digest,'app/a.py.':digest}),
            (['app/a.py','app/a.py:stream'], {'app/a.py':digest,'app/a.py:stream':digest}),
            (['app/a.py',UPDATER.CANONICAL_WRAPPER+'/SHA256-KHATTRI-SUPREME-V1.txt',
              'SHA256-KHATTRI-SUPREME-V1.txt'], {'app/a.py':digest}),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'synthetic.zip'
            for names,index in cases:
                with self.subTest(names=names):
                    with warnings.catch_warnings():
                        warnings.simplefilter('ignore',UserWarning)
                        with zipfile.ZipFile(path,'w') as archive:
                            for name in names:archive.writestr(name,payload)
                    self.assertFalse(UPDATER.verify_zip_against_index(path,index)[0])

    def test_duplicate_inventory_is_refused_before_payload_hashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'synthetic.zip';payload=b'fixture'
            with warnings.catch_warnings():
                warnings.simplefilter('ignore',UserWarning)
                with zipfile.ZipFile(path,'w') as archive:
                    archive.writestr('app/a.py',payload);archive.writestr('app/a.py',payload)
            with patch.object(UPDATER,'_sha256_stream',side_effect=AssertionError('ambiguous inventory must precede reads')):
                self.assertFalse(UPDATER.verify_zip_against_index(path,{'app/a.py':hashlib.sha256(payload).hexdigest()})[0])


class PackageResourceBudgetTests(unittest.TestCase):
    def test_zip_metadata_budgets_refuse_before_payload_hashing(self):
        payload = b'fixture-payload'
        digest = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic.zip'
            with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('app/a.py', payload)
                archive.writestr('app/b.py', payload)
            index = {'app/a.py': digest, 'app/b.py': digest}
            for limit, cap in (('MAX_UPDATE_ZIP_BYTES', 1), ('MAX_UPDATE_MEMBERS', 1),
                               ('MAX_UPDATE_MEMBER_BYTES', len(payload) - 1),
                               ('MAX_UPDATE_EXPANDED_BYTES', len(payload))):
                with self.subTest(limit=limit), patch.object(UPDATER, limit, cap, create=True), \
                     patch.object(UPDATER, '_sha256_stream', side_effect=AssertionError('payload read before metadata refusal')):
                    self.assertEqual(UPDATER.verify_zip_against_index(path, index),
                                     (False, 'zip_resource_limit'))

    def test_exact_metadata_boundaries_remain_valid(self):
        payload = b'fixture'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic.zip'
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('app/a.py', payload)
            with patch.object(UPDATER, 'MAX_UPDATE_ZIP_BYTES', path.stat().st_size, create=True), \
                 patch.object(UPDATER, 'MAX_UPDATE_MEMBERS', 1, create=True), \
                 patch.object(UPDATER, 'MAX_UPDATE_MEMBER_BYTES', len(payload), create=True), \
                 patch.object(UPDATER, 'MAX_UPDATE_EXPANDED_BYTES', len(payload), create=True):
                self.assertEqual(UPDATER.verify_zip_against_index(
                    path, {'app/a.py': hashlib.sha256(payload).hexdigest()}), (True, 'all_members_verified'))


class ShaIndexInputSafetyTests(unittest.TestCase):
    def test_ambiguous_or_malformed_index_is_never_partially_accepted(self):
        digest = 'a' * 64
        valid = f'{digest}  app/a.py\n'
        for suffix in (f'{digest}  app/a.py\n', f'{digest}  APP/A.py\n',
                       f'{digest}  app\\a.py\n', 'malformed\n',
                       f'{digest}  ../outside.py\n', f'{digest}  /absolute.py\n',
                       f'{digest}  app/a.py.\n', f'{digest}  app/a.py:stream\n'):
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'index.txt'
                path.write_text(valid + suffix)
                with self.subTest(suffix=suffix):
                    self.assertEqual(UPDATER.parse_sha_index(path), {})

    def test_strict_utf8_bounded_read_and_standard_hashsum_compatibility(self):
        digest = 'a' * 64
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'index.txt'
            path.write_text(f'# synthetic\n\n{digest.upper()} *app/a.py\n')
            self.assertEqual(UPDATER.parse_sha_index(path), {'app/a.py': digest})
            path.write_bytes(f'{digest}  app/a.py\n'.encode() + b'\xff')
            self.assertEqual(UPDATER.parse_sha_index(path), {})
            path.write_text(f'{digest}  app/a.py\n')
            with patch.object(UPDATER, 'MAX_SHA_INDEX_BYTES', 8, create=True):
                self.assertEqual(UPDATER.parse_sha_index(path), {})


class AutoUpdaterDiscoveryTests(unittest.TestCase):
    def _candidate(self, folder: Path, version: int, zip_bytes=b"zip", index_bytes=b"index"):
        folder.mkdir(parents=True, exist_ok=True)
        zip_path = folder / f"KHATTRI-SUPREME-V1.{version}-Laptop-Kit.zip"
        index_path = folder / f"SHA256-KHATTRI-SUPREME-V1.{version}.txt"
        zip_path.write_bytes(zip_bytes)
        index_path.write_bytes(index_bytes)
        return zip_path, index_path

    def test_discovers_newer_pair_in_nested_runtime_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "KHATTRI SUPREME V1"
            self._candidate(root, 23)
            runtime = root / "KHATTRI-SUPREME-V1.17-Laptop-Kit" / "KHATTRI-SUPREME-V1" / "runtime"
            self._candidate(runtime, 27)

            found = UPDATER.find_candidates(root)

            self.assertEqual([item[0] for item in found], [(11, 27, 0), (11, 23, 0)])
            self.assertEqual(found[0][1].parent, runtime)

    def test_does_not_follow_symlinked_candidate_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "sync"
            root.mkdir()
            outside = Path(tmp) / "outside"
            self._candidate(outside, 99)
            link = root / "linked-release"
            try:
                link.symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("directory symlinks are unavailable")

            self.assertEqual(UPDATER.find_candidates(root), [])

    def test_conflicting_same_version_copies_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sync = root / "sync"
            self._candidate(sync, 27, b"first zip", b"first index")
            self._candidate(sync / "runtime", 27, b"different zip", b"different index")
            kit = root / "kit"
            kit.mkdir()
            (kit / "VERSION.json").write_text(json.dumps({"version": "11.23.0"}))

            rc, notes = UPDATER.check_once(kit, root / "runtime-state", sync)

            self.assertEqual(rc, 1)
            self.assertTrue(any("conflicting_same_version_candidates" in note for note in notes))

    def test_unreadable_or_overlarge_scan_does_not_claim_up_to_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "sync"
            root.mkdir()
            previous = UPDATER.MAX_CANDIDATE_SCAN_DIRS
            UPDATER.MAX_CANDIDATE_SCAN_DIRS = 0
            try:
                with self.assertRaisesRegex(ValueError, "candidate_scan_directory_limit"):
                    UPDATER.find_candidates(root)
            finally:
                UPDATER.MAX_CANDIDATE_SCAN_DIRS = previous


if __name__ == "__main__":
    unittest.main()
