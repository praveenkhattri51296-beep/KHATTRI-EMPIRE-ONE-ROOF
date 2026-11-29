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


class StagedPackageHandoffTests(unittest.TestCase):
    def _fixture(self, root, **changes):
        from tools import build_laptop_kit as builder
        from types import SimpleNamespace
        commit = 'a' * 40
        payload = b'synthetic-data\n'
        doc = dict(schema='fixture-schema', main_commit=commit, version='11.44.0',
                   tree_dirty=False, publish_authorized=False, uploads_performed=0,
                   expected_files=['app/data.txt'], files={'app/data.txt': {
                       'present': True, 'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()}})
        doc.update(changes)
        contents = {'app/data.txt': payload, 'VERSION.json': json.dumps(doc).encode()}
        index = ''.join(hashlib.sha256(v).hexdigest()+'  '+k+'\n' for k,v in contents.items()).encode()
        package, companion = root/'fixture.zip', root/'index.txt'
        companion.write_bytes(index)
        with zipfile.ZipFile(package,'w') as z:
            for name,data in {**contents,builder.INDEX_NAME:index}.items():
                z.writestr(builder.ZIP_WRAPPER+'/'+name,data)
        inventory = SimpleNamespace(SCHEMA='fixture-schema', APP_FILES=('app/data.txt',),
                                    _review_manifest_fields=lambda pairs: dict(pairs))
        real_load = builder._load
        loader = lambda path,tag: inventory if tag=='handoff_inventory' else real_load(path,tag)
        return builder,package,companion,commit,loader

    def test_valid_handoff_is_read_only_and_never_cutover_authority(self):
        with tempfile.TemporaryDirectory() as td:
            b,p,c,commit,loader = self._fixture(Path(td))
            original=(p.read_bytes(),c.read_bytes())
            with patch.object(b,'_load',side_effect=loader):
                report=b.validate_staged_package(p,c,expected_sha256=hashlib.sha256(original[0]).hexdigest(),expected_commit=commit,expected_version='11.44.0')
            self.assertEqual(report['integrity'],'verified')
            self.assertFalse(report['cutover_allowed'])
            self.assertFalse(report['live_install_touched'])
            self.assertEqual((p.read_bytes(),c.read_bytes()),original)
            self.assertEqual(set(Path(td).iterdir()),{p,c})

    def test_dirty_unlocked_wrong_inventory_and_wrong_identity_refused(self):
        for changes in ({'tree_dirty':True},{'publish_authorized':True},{'uploads_performed':False},
                        {'main_commit':'b'*40},{'expected_files':[]},{'files':{}},
                        {'version':'11.45.0'}):
            with self.subTest(changes=changes),tempfile.TemporaryDirectory() as td:
                b,p,c,commit,loader=self._fixture(Path(td),**changes)
                with patch.object(b,'_load',side_effect=loader),self.assertRaises(RuntimeError):
                    b.validate_staged_package(p,c,expected_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),expected_commit=commit,expected_version='11.44.0')

    def test_wrong_digest_or_companion_refused(self):
        with tempfile.TemporaryDirectory() as td:
            b,p,c,commit,loader=self._fixture(Path(td))
            for digest in ('invalid','0'*64):
                with patch.object(b,'_load',side_effect=loader),self.assertRaises(RuntimeError):
                    b.validate_staged_package(p,c,expected_sha256=digest,expected_commit=commit,expected_version='11.44.0')
            c.write_text('')
            with patch.object(b,'_load',side_effect=loader),self.assertRaises(RuntimeError):
                b.validate_staged_package(p,c,expected_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),expected_commit=commit,expected_version='11.44.0')

    def test_handoff_refuses_zip_symlink_even_with_matching_digest(self):
        import stat
        with tempfile.TemporaryDirectory() as td:
            b,p,c,commit,loader=self._fixture(Path(td))
            with zipfile.ZipFile(p) as z:
                members=[(i,z.read(i)) for i in z.infolist()]
            with zipfile.ZipFile(p,'w') as z:
                for info,data in members:
                    if info.filename.endswith('/app/data.txt'):
                        info.create_system=3
                        info.external_attr=(stat.S_IFLNK | 0o777)<<16
                    z.writestr(info,data)
            with patch.object(b,'_load',side_effect=loader),self.assertRaisesRegex(RuntimeError,'handoff_member_not_regular'):
                b.validate_staged_package(p,c,expected_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),expected_commit=commit,expected_version='11.44.0')

    def test_handoff_refuses_hardlinked_package_input(self):
        import os
        with tempfile.TemporaryDirectory() as td:
            b,p,c,commit,loader=self._fixture(Path(td))
            os.link(p,Path(td)/'alias.zip')
            with patch.object(b,'_load',side_effect=loader),self.assertRaisesRegex(RuntimeError,'handoff_input_not_plain'):
                b.validate_staged_package(p,c,expected_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),expected_commit=commit,expected_version='11.44.0')


class CutoverRecoveryInspectionTests(unittest.TestCase):
    def inspect(self, root, phase_name, active=b'new', backup=b'old', **changes):
        from tools import build_laptop_kit as b
        old,new=hashlib.sha256(b'old').hexdigest(),hashlib.sha256(b'new').hexdigest()
        j,a,k=root/'CUTOVER-JOURNAL.json',root/'active.json',root/'backup.json'
        doc=dict(schema='KHATTRI_CUTOVER_JOURNAL_V1',transaction_id='a'*32,phase=phase_name,
                 old_manifest_sha256=old,new_manifest_sha256=new,version='11.44.0')
        doc.update(changes);j.write_text(json.dumps(doc))
        if active is not None:a.write_bytes(active)
        if backup is not None:k.write_bytes(backup)
        before={p.name:p.read_bytes() for p in root.iterdir()}
        report=b.inspect_cutover_recovery(j,a,k,old_sha256=old,new_sha256=new,expected_version='11.44.0')
        self.assertEqual(before,{p.name:p.read_bytes() for p in root.iterdir()})
        self.assertFalse(report['cutover_allowed']);self.assertFalse(report['rollback_allowed'])
        self.assertFalse(report['whole_generation_verified'])
        return report

    def test_all_crash_phases_classified_without_mutation(self):
        cases=[('prepared',b'old',None,'old_generation_manifest_present'),
               ('old_parked',None,b'old','backup_manifest_available_for_reviewed_restore'),
               ('new_active',b'new',b'old','health_acceptance_required'),
               ('health_confirmed',b'new',b'old','independent_acceptance_required'),
               ('committed',b'new',b'old','committed_manifest_pair_observed'),
               ('rollback_pending',b'new',b'old','backup_manifest_available_for_reviewed_restore'),
               ('rolled_back',b'old',None,'rollback_manifest_observed')]
        for phase,active,backup,want in cases:
            with self.subTest(phase=phase),tempfile.TemporaryDirectory() as td:
                self.assertEqual(self.inspect(Path(td),phase,active,backup)['disposition'],want)

    def test_missing_or_corrupt_backup_holds(self):
        for backup in (None,b'corrupt'):
            with self.subTest(backup=backup),tempfile.TemporaryDirectory() as td:
                self.assertEqual(self.inspect(Path(td),'new_active',backup=backup)['disposition'],'hold_inconsistent_state')

    def test_wrong_pins_phase_version_or_journal_supplied_paths_refused(self):
        for changes in ({'phase':'execute'},{'version':'11.45.0'},{'old_manifest_sha256':'0'*64},
                        {'destination':'D:\\unexpected'},{'transaction_id':'../escape'}):
            with self.subTest(changes=changes),tempfile.TemporaryDirectory() as td,self.assertRaises(RuntimeError):
                self.inspect(Path(td),'prepared',active=b'old',**changes)

    def test_cli_inspection_is_executable_and_fail_closed(self):
        import subprocess,sys
        from tools import build_laptop_kit as b
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.inspect(root,'new_active')
            result=subprocess.run([sys.executable,'-B',str(Path(b.__file__)),
                '--inspect-cutover-journal',str(root/'CUTOVER-JOURNAL.json'),
                '--active-manifest',str(root/'active.json'),'--backup-manifest',str(root/'backup.json'),
                '--old-manifest-sha256',hashlib.sha256(b'old').hexdigest(),
                '--new-manifest-sha256',hashlib.sha256(b'new').hexdigest(),'--version','11.44.0'],
                capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertFalse(json.loads(result.stdout)['cutover_allowed'])


class PackagedGenerationVerificationTests(unittest.TestCase):
    _fixture = StagedPackageHandoffTests._fixture

    def generation_fixture(self, root):
        b,p,c,commit,loader=self._fixture(root)
        generation=root/'generation';generation.mkdir()
        scope=[]
        with zipfile.ZipFile(p) as z:
            for info in z.infolist():
                rel=info.filename[len(b.ZIP_WRAPPER)+1:];scope.append(rel)
                dest=generation/rel;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(z.read(info))
        real=b._load
        def load(path,tag):
            return real(path,tag) if tag=='generation_inventory' else loader(path,tag)
        return b,p,c,commit,generation,tuple(sorted(scope)),load

    def verify(self, root, mutate=None, role='backup'):
        b,p,c,commit,g,scope,loader=self.generation_fixture(root)
        if mutate:mutate(g)
        with patch.object(b,'_generation_scope',return_value=scope),patch.object(b,'_load',side_effect=loader):
            return b.verify_packaged_generation(p,c,g,expected_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                expected_commit=commit,expected_version='11.44.0',role=role)

    def test_backup_and_active_all_payload_bytes_verified_without_authority(self):
        for role in ('backup','active','staged'):
            with self.subTest(role=role),tempfile.TemporaryDirectory() as td:
                result=self.verify(Path(td),role=role)
                self.assertTrue(result['packaged_generation_verified'])
                self.assertEqual(result['checked_files'],3)
                self.assertFalse(result['activation_allowed']);self.assertFalse(result['rollback_allowed'])
                self.assertFalse(result['unpackaged_state_verified']);self.assertFalse(result['extra_files_verified'])

    def test_missing_or_modified_shipped_file_refused(self):
        for mutate in (lambda g:(g/'app/data.txt').unlink(),lambda g:(g/'app/data.txt').write_bytes(b'tampered')):
            with tempfile.TemporaryDirectory() as td,self.assertRaises((OSError,ValueError)):
                self.verify(Path(td),mutate)

    def test_linked_payload_refused(self):
        import os
        for link in ('hard','symbolic'):
            def mutate(g):
                path=g/'app/data.txt'
                if link=='hard':os.link(path,g/'alias')
                else:
                    path.rename(g/'original');path.symlink_to(g/'original')
            with self.subTest(link=link),tempfile.TemporaryDirectory() as td,self.assertRaises((OSError,ValueError)):
                self.verify(Path(td),mutate)

    def test_runtime_credentials_not_traversed(self):
        def mutate(g):
            # A broken private/mutable route must not be followed or inspected.
            (g/'runtime').symlink_to(g/'missing-private-directory')
        with tempfile.TemporaryDirectory() as td:
            self.assertTrue(self.verify(Path(td),mutate)['packaged_generation_verified'])

    def test_package_extra_scope_refused_before_generation_file_reads(self):
        with tempfile.TemporaryDirectory() as td:
            b,p,c,commit,g,scope,loader=self.generation_fixture(Path(td))
            with patch.object(b,'_generation_scope',return_value=scope+('unexpected.txt',)),patch.object(b,'_load',side_effect=loader),self.assertRaisesRegex(RuntimeError,'scope_mismatch'):
                b.verify_packaged_generation(p,c,g,expected_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),expected_commit=commit,expected_version='11.44.0')
