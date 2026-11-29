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


class SignedCutoverTransactionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import subprocess,shutil
        if not shutil.which('openssl'):raise unittest.SkipTest('OpenSSL needed for synthetic Ed25519 fixture')
        cls.temp=tempfile.TemporaryDirectory();root=Path(cls.temp.name)
        # Ephemeral synthetic key only; no owner key or credentials are opened.
        def run(args):subprocess.run(['openssl',*args],check=True,capture_output=True,timeout=10)
        cls.runopenssl=staticmethod(run)
        run(['genpkey','-algorithm','ED25519','-out',str(root/'fixture-private.pem')])
        run(['pkey','-in',str(root/'fixture-private.pem'),'-pubout','-outform','DER','-out',str(root/'public.der')])
        cls.pub=(root/'public.der').read_bytes()

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def fixture(self, **changes):
        from tools import build_laptop_kit as b
        from datetime import datetime,timezone
        root=Path(self.temp.name)
        pins=dict(transaction_id='a'*32,main_commit='b'*40,zip_sha256='c'*64,
                  old_inventory_sha256='d'*64,new_inventory_sha256='e'*64,
                  target=r'D:\Khattri-Supreme-V1\CORE-LIVE\Khattri-Sovereign-Core-v11')
        doc=dict(**pins,schema='KHATTRI_CUTOVER_APPROVAL_V1',scope='packaged_generation_cutover_only',
                 issued_utc='2026-11-25T10:00:00Z',expires_utc='2026-11-25T10:30:00Z',publish_authorized=False)
        doc.update(changes);payload=json.dumps(doc,sort_keys=True,separators=(',',':')).encode()
        (root/'payload').write_bytes(payload)
        self.runopenssl(['pkeyutl','-sign','-inkey',str(root/'fixture-private.pem'),'-rawin',
                         '-in',str(root/'payload'),'-out',str(root/'signature')])
        kwargs=dict(payload=payload,signature=(root/'signature').read_bytes(),public_key_der=self.pub,
                    trusted_key_sha256=hashlib.sha256(self.pub).hexdigest(),expected=pins,
                    now=datetime(2026,11,25,10,5,tzinfo=timezone.utc))
        return b,kwargs

    def test_real_signature_binding_and_valid_activation_state_order(self):
        b,k=self.fixture();binding=b.verify_cutover_approval(**k)
        self.assertTrue(binding['binding_verified']);self.assertFalse(binding['activation_allowed'])
        state=dict(schema='KHATTRI_CUTOVER_TRANSACTION_V1',phase='prepared',transaction_id='a'*32,
                   approval_sha256=binding['approval_sha256'])
        checks=dict.fromkeys(('lease_owned','route_verified','quiescent','halt_scope_clear',
            'backup_payload_verified','same_volume','new_payload_verified','native_health_verified','independent_acceptance_verified'),True)
        for event,phase in [('park_old','old_parked'),('activate','new_active'),('accept_health','health_confirmed'),('commit','committed')]:
            previous=dict(state)
            updated=b.verify_and_advance_cutover_transaction(state,event,checks=checks,**k)
            self.assertEqual(state,previous);self.assertEqual(updated['phase'],phase);state=updated

    def test_tampered_payload_signature_key_scope_and_target_rejected(self):
        b,k=self.fixture()
        for changes in ({'payload':k['payload']+b' '},{'signature':b'0'*64},
                        {'trusted_key_sha256':'0'*64},{'expected':{**k['expected'],'target':'C:\\wrong'}}):
            with self.subTest(changes=list(changes)),self.assertRaises((RuntimeError,ValueError)):
                b.verify_cutover_approval(**{**k,**changes})
        for changes in ({'scope':'publish'},{'publish_authorized':True},{'transaction_id':'f'*32}):
            b,k=self.fixture(**changes)
            with self.subTest(signed_changes=changes),self.assertRaises(RuntimeError):b.verify_cutover_approval(**k)

    def test_expired_naive_future_and_overlong_windows_rejected(self):
        from datetime import datetime,timezone
        b,k=self.fixture()
        for now in (datetime(2026,11,25,10,30,tzinfo=timezone.utc),datetime(2026,11,25,9,59,tzinfo=timezone.utc),datetime(2026,11,25,10,5)):
            with self.subTest(now=now),self.assertRaises(RuntimeError):b.verify_cutover_approval(**{**k,'now':now})
        b,k=self.fixture(expires_utc='2026-11-25T12:30:00Z')
        with self.assertRaises(RuntimeError):b.verify_cutover_approval(**k)

    def test_rollback_path_requires_verified_restore_and_does_not_skip_phases(self):
        b,k=self.fixture();binding=b.verify_cutover_approval(**k)
        state=dict(schema='KHATTRI_CUTOVER_TRANSACTION_V1',phase='new_active',transaction_id='a'*32,
                   approval_sha256=binding['approval_sha256'])
        checks=dict.fromkeys(('lease_owned','route_verified','quiescent','halt_scope_clear',
                              'backup_payload_verified','old_payload_restored_verified','same_volume'),True)
        state=b.verify_and_advance_cutover_transaction(state,'request_rollback',checks=checks,**k)
        self.assertEqual(state['phase'],'rollback_pending')
        for bad in (False,1,None):
            with self.subTest(bad=bad),self.assertRaises(RuntimeError):
                b.verify_and_advance_cutover_transaction(state,'restore_old',checks={**checks,'old_payload_restored_verified':bad},**k)
        self.assertEqual(b.verify_and_advance_cutover_transaction(state,'restore_old',checks=checks,**k)['phase'],'rolled_back')
        with self.assertRaises(RuntimeError):b.verify_and_advance_cutover_transaction(state,'commit',checks=checks,**k)

    def test_lease_stop_and_approval_identity_preconditions_not_bypassed(self):
        b,k=self.fixture();binding=b.verify_cutover_approval(**k)
        state=dict(schema='KHATTRI_CUTOVER_TRANSACTION_V1',phase='prepared',transaction_id='a'*32,approval_sha256=binding['approval_sha256'])
        checks=dict.fromkeys(('lease_owned','route_verified','quiescent','halt_scope_clear','backup_payload_verified','same_volume'),True)
        for key in checks:
            with self.subTest(key=key),self.assertRaises(RuntimeError):
                b.verify_and_advance_cutover_transaction(state,'park_old',checks={**checks,key:False},**k)
        with self.assertRaises(RuntimeError):
            b.verify_and_advance_cutover_transaction({**state,'transaction_id':'f'*32},'park_old',checks=checks,**k)


@unittest.skipUnless(__import__('os').name == 'posix', 'POSIX durable journal adapter tests')
class DurableCutoverJournalTests(unittest.TestCase):
    setUpClass=classmethod(SignedCutoverTransactionTests.setUpClass.__func__)
    tearDownClass=classmethod(SignedCutoverTransactionTests.tearDownClass.__func__)
    fixture=SignedCutoverTransactionTests.fixture

    def step(self, b,k,path,event,anchor=None,**overrides):
        checks=dict.fromkeys(('lease_owned','route_verified','quiescent','halt_scope_clear',
            'backup_payload_verified','same_volume','new_payload_verified','native_health_verified',
            'independent_acceptance_verified','old_payload_restored_verified'),True)
        args=dict(expected_sequence=anchor['sequence'] if anchor else 0,
                  expected_head_sha256=anchor['head_sha256'] if anchor else '0'*64,checks=checks)
        args.update(overrides)
        return b.persist_cutover_step(path,event,**args,**k)

    def test_durable_ordered_activation_and_rollback_journals(self):
        b,k=self.fixture()
        for events,last in ((('prepare','park_old','activate','accept_health','commit'),'committed'),
                            (('prepare','park_old','activate','request_rollback','restore_old'),'rolled_back')):
            with self.subTest(last=last),tempfile.TemporaryDirectory() as td:
                p=Path(td)/'journal';anchor=None
                for n,event in enumerate(events,1):
                    anchor=self.step(b,k,p,event,anchor)
                    self.assertEqual(anchor['sequence'],n)
                    self.assertEqual(len(p.read_bytes().splitlines()),n)
                    self.assertFalse(anchor['filesystem_activation_performed'])
                self.assertEqual(anchor['state']['phase'],last)
                before=p.read_bytes()
                with self.assertRaises(RuntimeError):self.step(b,k,p,'activate',anchor)
                self.assertEqual(p.read_bytes(),before)

    def test_stale_anchor_replay_and_truncation_refused(self):
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'journal';a=self.step(b,k,p,'prepare');first=p.read_bytes()
            second=self.step(b,k,p,'park_old',a);before=p.read_bytes()
            with self.assertRaisesRegex(RuntimeError,'anchor'):self.step(b,k,p,'park_old',a)
            self.assertEqual(p.read_bytes(),before)
            p.write_bytes(first)
            with self.assertRaisesRegex(RuntimeError,'anchor'):self.step(b,k,p,'activate',second)

    def test_corrupt_chain_and_torn_tail_preserved(self):
        b,k=self.fixture()
        for corrupt in (lambda raw:raw[:-1],lambda raw:raw.replace(b'prepared',b'committed')):
            with tempfile.TemporaryDirectory() as td:
                p=Path(td)/'journal';a=self.step(b,k,p,'prepare');bad=corrupt(p.read_bytes());p.write_bytes(bad)
                with self.assertRaises((RuntimeError,ValueError)):self.step(b,k,p,'park_old',a)
                self.assertEqual(p.read_bytes(),bad)

    def test_real_os_lock_and_links_prevent_writes(self):
        import os,fcntl
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'journal';a=self.step(b,k,p,'prepare');before=p.read_bytes()
            fd=os.open(p,os.O_RDWR)
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                with self.assertRaises(OSError):self.step(b,k,p,'park_old',a)
            finally:os.close(fd)
            self.assertEqual(p.read_bytes(),before)
            os.link(p,Path(td)/'alias')
            with self.assertRaises(RuntimeError):self.step(b,k,p,'park_old',a)
            self.assertEqual(p.read_bytes(),before)

    def test_fsync_failure_is_not_acknowledged_or_duplicated(self):
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'journal';a=self.step(b,k,p,'prepare');real=b.os.fsync;calls=[]
            def fail(fd):
                calls.append(fd)
                if len(calls)==2:raise OSError('synthetic interrupted durability')
                return real(fd)
            with patch.object(b.os,'fsync',side_effect=fail),self.assertRaises(OSError):
                self.step(b,k,p,'park_old',a)
            before=p.read_bytes()
            with self.assertRaisesRegex(RuntimeError,'anchor'):self.step(b,k,p,'park_old',a)
            self.assertEqual(p.read_bytes(),before)

    def test_invalid_signature_prevents_journal_creation(self):
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'journal'
            with self.assertRaises(RuntimeError):self.step(b,{**k,'signature':b'0'*64},p,'prepare')
            self.assertFalse(p.exists())

    def test_native_windows_adapter_refuses_before_io(self):
        from types import SimpleNamespace
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'journal'
            with patch.object(b,'os',SimpleNamespace(name='nt')),self.assertRaisesRegex(RuntimeError,'native_durability'):
                self.step(b,k,p,'prepare')
            self.assertFalse(p.exists())


@unittest.skipUnless(__import__('os').name == 'posix', 'POSIX independent anchor adapter')
class IndependentAnchorTests(unittest.TestCase):
    setUpClass=classmethod(SignedCutoverTransactionTests.setUpClass.__func__)
    tearDownClass=classmethod(SignedCutoverTransactionTests.tearDownClass.__func__)
    fixture=SignedCutoverTransactionTests.fixture

    def paths(self, root):
        (root/'journal-store').mkdir();(root/'anchor-store').mkdir()
        return root/'journal-store'/'log',root/'anchor-store'/'anchor'

    def step(self,b,k,j,a,event):
        checks=dict.fromkeys(('lease_owned','route_verified','quiescent','halt_scope_clear',
            'backup_payload_verified','same_volume','new_payload_verified','native_health_verified',
            'independent_acceptance_verified','old_payload_restored_verified'),True)
        return b.persist_anchored_cutover_step(j,a,event,checks=checks,**k)

    def test_independent_anchor_survives_calls_without_in_memory_head(self):
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            j,a=self.paths(Path(td))
            for n,event in enumerate(('prepare','park_old','activate','request_rollback','restore_old'),1):
                result=self.step(b,k,j,a,event)
                self.assertEqual(result['sequence'],n)
                self.assertTrue(result['independent_directory_anchor_persisted'])
                self.assertFalse(result['hardware_rollback_protected'])
                self.assertEqual(len(a.read_bytes().splitlines()),n)
            self.assertEqual(result['state']['phase'],'rolled_back')

    def test_journal_only_and_anchor_only_rollback_refused(self):
        b,k=self.fixture()
        for rollback in ('journal','anchor'):
            with self.subTest(rollback=rollback),tempfile.TemporaryDirectory() as td:
                j,a=self.paths(Path(td));self.step(b,k,j,a,'prepare');oldj,olda=j.read_bytes(),a.read_bytes()
                self.step(b,k,j,a,'park_old')
                (j if rollback=='journal' else a).write_bytes(oldj if rollback=='journal' else olda)
                beforej,beforea=j.read_bytes(),a.read_bytes()
                with self.assertRaisesRegex(RuntimeError,'anchor'):self.step(b,k,j,a,'activate')
                self.assertEqual((j.read_bytes(),a.read_bytes()),(beforej,beforea))

    def test_missing_anchor_never_bootstrapped_from_existing_journal(self):
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            j,a=self.paths(Path(td));self.step(b,k,j,a,'prepare');a.unlink();before=j.read_bytes()
            with self.assertRaisesRegex(RuntimeError,'anchor_missing'):self.step(b,k,j,a,'park_old')
            self.assertFalse(a.exists());self.assertEqual(j.read_bytes(),before)

    def test_journal_ahead_after_anchor_write_failure_holds_without_replay(self):
        import os
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            j,a=self.paths(Path(td));self.step(b,k,j,a,'prepare');real=b.os.write;anchor_ino=a.stat().st_ino
            def fail_anchor(fd,data):
                if os.fstat(fd).st_ino==anchor_ino:raise OSError('synthetic anchor write failure')
                return real(fd,data)
            with patch.object(b.os,'write',side_effect=fail_anchor),self.assertRaises(OSError):
                self.step(b,k,j,a,'park_old')
            before=j.read_bytes(),a.read_bytes()
            with self.assertRaisesRegex(RuntimeError,'anchor'):self.step(b,k,j,a,'park_old')
            self.assertEqual((j.read_bytes(),a.read_bytes()),before)

    def test_same_directory_and_symlinked_anchor_parent_refused(self):
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);j,a=self.paths(root)
            with self.assertRaisesRegex(RuntimeError,'separate'):
                self.step(b,k,j,j.parent/'anchor','prepare')
            alias=root/'alias';alias.symlink_to(a.parent)
            with self.assertRaises((RuntimeError,ValueError,OSError)):
                self.step(b,k,j,alias/'anchor','prepare')
            self.assertFalse(j.exists())

    def test_anchor_lock_contention_and_hardlink_refused(self):
        import os,fcntl
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            j,a=self.paths(Path(td));self.step(b,k,j,a,'prepare');before=j.read_bytes(),a.read_bytes()
            fd=os.open(a,os.O_RDWR)
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                with self.assertRaises(OSError):self.step(b,k,j,a,'park_old')
            finally:os.close(fd)
            self.assertEqual((j.read_bytes(),a.read_bytes()),before)
            os.link(a,a.parent/'alias')
            with self.assertRaises(RuntimeError):self.step(b,k,j,a,'park_old')
            self.assertEqual((j.read_bytes(),a.read_bytes()),before)

    def test_corrupt_and_torn_anchor_preserved(self):
        b,k=self.fixture()
        for change in (lambda raw:raw[:-1],lambda raw:raw.replace(b'ANCHOR_V1',b'ANCHOR_V2')):
            with tempfile.TemporaryDirectory() as td:
                j,a=self.paths(Path(td));self.step(b,k,j,a,'prepare');bad=change(a.read_bytes());a.write_bytes(bad)
                before=j.read_bytes()
                with self.assertRaises((RuntimeError,ValueError)):self.step(b,k,j,a,'park_old')
                self.assertEqual(a.read_bytes(),bad);self.assertEqual(j.read_bytes(),before)


@unittest.skipUnless(__import__('os').name=='posix','POSIX split-store inspector')
class SplitStoreInspectionTests(unittest.TestCase):
    setUpClass=classmethod(SignedCutoverTransactionTests.setUpClass.__func__)
    tearDownClass=classmethod(SignedCutoverTransactionTests.tearDownClass.__func__)
    fixture=SignedCutoverTransactionTests.fixture
    paths=IndependentAnchorTests.paths
    step=IndependentAnchorTests.step

    def inspect(self,b,k,j,a,want):
        before={p:p.read_bytes() for p in (j,a) if p.exists()}
        report=b.inspect_cutover_stores(j,a,**k)
        self.assertEqual(report['disposition'],want)
        self.assertFalse(report['recovery_authorized']);self.assertFalse(report['stores_modified'])
        self.assertFalse(report['activation_allowed']);self.assertFalse(report['rollback_allowed'])
        self.assertEqual(before,{p:p.read_bytes() for p in (j,a) if p.exists()})
        return report

    def test_missing_uninitialized_and_synchronized_stores_not_recreated(self):
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            j,a=self.paths(Path(td));self.inspect(b,k,j,a,'not_started')
            self.assertFalse(j.exists());self.assertFalse(a.exists())
            j.write_bytes(b'');a.write_bytes(b'');self.inspect(b,k,j,a,'uninitialized')
            self.step(b,k,j,a,'prepare');self.assertTrue(self.inspect(b,k,j,a,'synchronized')['stores_synchronized'])
            j.unlink();self.inspect(b,k,j,a,'hold_journal_missing');self.assertFalse(j.exists())

    def test_missing_anchor_remains_missing(self):
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            j,a=self.paths(Path(td));self.step(b,k,j,a,'prepare');a.unlink()
            self.inspect(b,k,j,a,'hold_anchor_missing');self.assertFalse(a.exists())

    def test_single_and_multiple_ahead_and_behind_classified(self):
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            j,a=self.paths(Path(td));self.step(b,k,j,a,'prepare');oldj,olda=j.read_bytes(),a.read_bytes()
            self.step(b,k,j,a,'park_old');secondj,seconda=j.read_bytes(),a.read_bytes()
            a.write_bytes(olda);self.inspect(b,k,j,a,'hold_journal_ahead_one_step')
            a.write_bytes(seconda);self.step(b,k,j,a,'activate');thirdj,thirda=j.read_bytes(),a.read_bytes()
            a.write_bytes(olda);self.inspect(b,k,j,a,'hold_journal_ahead_multiple_steps')
            a.write_bytes(thirda);j.write_bytes(oldj);self.inspect(b,k,j,a,'hold_journal_behind_anchor')

    def test_valid_hash_but_forked_historical_anchor_is_inspected_and_append_blocked(self):
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            j,a=self.paths(Path(td));self.step(b,k,j,a,'prepare');self.step(b,k,j,a,'park_old')
            records=[json.loads(line) for line in a.read_bytes().splitlines()]
            previous='0'*64
            for i,record in enumerate(records):
                if i==0:record['journal_head_sha256']='f'*64
                record['previous_anchor_sha256']=previous
                body={key:value for key,value in record.items() if key!='anchor_sha256'}
                record['anchor_sha256']=hashlib.sha256(b._cutover_canonical(body)).hexdigest()
                previous=record['anchor_sha256']
            a.write_bytes(b'\n'.join(b._cutover_canonical(r) for r in records)+b'\n')
            self.inspect(b,k,j,a,'hold_history_fork');before=j.read_bytes(),a.read_bytes()
            with self.assertRaisesRegex(RuntimeError,'history_fork'):self.step(b,k,j,a,'activate')
            self.assertEqual((j.read_bytes(),a.read_bytes()),before)

    def test_torn_busy_or_linked_store_does_not_get_repaired(self):
        import os,fcntl
        b,k=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            j,a=self.paths(Path(td));self.step(b,k,j,a,'prepare');fd=os.open(a,os.O_RDWR)
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                with self.assertRaises(OSError):b.inspect_cutover_stores(j,a,**k)
            finally:os.close(fd)
            before=j.read_bytes(),a.read_bytes();a.write_bytes(before[1][:-1])
            with self.assertRaises(RuntimeError):b.inspect_cutover_stores(j,a,**k)
            self.assertEqual(a.read_bytes(),before[1][:-1]);self.assertEqual(j.read_bytes(),before[0])
            a.unlink();a.symlink_to(j)
            with self.assertRaises(OSError):b.inspect_cutover_stores(j,a,**k)


class AtomicArtifactPublicationTests(unittest.TestCase):
    def fixture(self, root):
        from tools import build_laptop_kit as b
        source=root/'source';source.write_bytes(b'verified-fixture-bytes'*100)
        return b,source,root/'artifact.zip'

    def test_final_name_absent_during_copy_then_complete_and_no_scratch(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);b,source,dest=self.fixture(root);real=b.shutil.copyfileobj
            def copy(src,dst):
                self.assertFalse(dest.exists());self.assertNotEqual(Path(dst.name) if isinstance(dst.name,str) else None,dest)
                return real(src,dst)
            with patch.object(b.shutil,'copyfileobj',side_effect=copy):b._copy_new_artifact(source,dest)
            self.assertEqual(dest.read_bytes(),source.read_bytes())
            self.assertEqual(dest.stat().st_nlink,1)
            self.assertEqual(set(root.iterdir()),{source,dest})

    def test_interrupted_copy_never_exposes_final_file(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);b,source,dest=self.fixture(root)
            def interrupted(src,dst):dst.write(b'partial');raise OSError('fixture interruption')
            with patch.object(b.shutil,'copyfileobj',side_effect=interrupted),self.assertRaises(OSError):
                b._copy_new_artifact(source,dest)
            self.assertFalse(dest.exists());self.assertEqual(set(root.iterdir()),{source})
            b._copy_new_artifact(source,dest)
            self.assertEqual(dest.read_bytes(),source.read_bytes())

    def test_existing_or_concurrently_created_destination_never_overwritten(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);b,source,dest=self.fixture(root);dest.write_bytes(b'existing')
            with self.assertRaises(FileExistsError):b._copy_new_artifact(source,dest)
            self.assertEqual(dest.read_bytes(),b'existing')
            dest.unlink();real=b.os.link
            def race(src,dst,**kwargs):dest.write_bytes(b'concurrent');return real(src,dst,**kwargs)
            with patch.object(b.os,'link',side_effect=race),self.assertRaises(FileExistsError):
                b._copy_new_artifact(source,dest)
            self.assertEqual(dest.read_bytes(),b'concurrent');self.assertEqual(set(root.iterdir()),{source,dest})

    def test_fsync_or_unsupported_link_failure_never_falls_back_to_direct_copy(self):
        for fault in ('fsync','link'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as td:
                root=Path(td);b,source,dest=self.fixture(root)
                with patch.object(b.os,fault,side_effect=OSError('fixture unsupported')),self.assertRaises(OSError):
                    b._copy_new_artifact(source,dest)
                self.assertFalse(dest.exists());self.assertEqual(set(root.iterdir()),{source})

    def test_mutated_source_refused_before_final_publication(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);b,source,dest=self.fixture(root);real=b.shutil.copyfileobj
            def mutate(src,dst):
                real(src,dst);source.write_bytes(b'changed')
            with patch.object(b.shutil,'copyfileobj',side_effect=mutate),self.assertRaises(RuntimeError):
                b._copy_new_artifact(source,dest)
            self.assertFalse(dest.exists());self.assertEqual(set(root.iterdir()),{source})


class ArtifactIdentityGuardTests(unittest.TestCase):
    fixture=AtomicArtifactPublicationTests.fixture

    def test_replaced_scratch_symlink_refused_without_following_or_deleting_it(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);b,source,dest=self.fixture(root);real=b.shutil.copyfileobj
            unrelated=root/'unrelated-fixture';unrelated.write_bytes(b'unrelated')
            def substitute(src,dst):
                real(src,dst)
                scratch=next(root.glob('.khattri-artifact-*.tmp'))
                scratch.rename(root/'parked-copy');scratch.symlink_to(unrelated)
            with patch.object(b.shutil,'copyfileobj',side_effect=substitute),self.assertRaisesRegex(RuntimeError,'replaced'):
                b._copy_new_artifact(source,dest)
            self.assertFalse(dest.exists());self.assertEqual(unrelated.read_bytes(),b'unrelated')
            self.assertTrue(next(root.glob('.khattri-artifact-*.tmp')).is_symlink())

    def test_replaced_regular_scratch_is_not_accepted_or_cleaned_as_ours(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);b,source,dest=self.fixture(root);real=b.shutil.copyfileobj
            def substitute(src,dst):
                real(src,dst);scratch=next(root.glob('.khattri-artifact-*.tmp'))
                scratch.rename(root/'parked-copy');scratch.write_bytes(source.read_bytes())
            with patch.object(b.shutil,'copyfileobj',side_effect=substitute),self.assertRaisesRegex(RuntimeError,'replaced'):
                b._copy_new_artifact(source,dest)
            self.assertFalse(dest.exists())
            self.assertEqual(next(root.glob('.khattri-artifact-*.tmp')).read_bytes(),source.read_bytes())

    def test_final_name_replacement_detected_before_success(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);b,source,dest=self.fixture(root);real=b.os.link
            def substitute(src,dst,**kwargs):
                real(src,dst,**kwargs);dest.unlink();dest.write_bytes(b'concurrent replacement')
            with patch.object(b.os,'link',side_effect=substitute),self.assertRaisesRegex(RuntimeError,'identity_changed_after_publish'):
                b._copy_new_artifact(source,dest)
            self.assertEqual(dest.read_bytes(),b'concurrent replacement')
            self.assertEqual(set(root.iterdir()),{source,dest})

    def test_symlink_or_hardlinked_source_refused_before_scratch(self):
        import os
        for kind in ('symbolic','hard'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as td:
                root=Path(td);b,source,dest=self.fixture(root);alias=root/'source-alias'
                if kind=='symbolic':alias.symlink_to(source)
                else:os.link(source,alias)
                with self.assertRaisesRegex(RuntimeError,'source_unsafe'):
                    b._copy_new_artifact(alias,dest)
                self.assertFalse(dest.exists());self.assertEqual(list(root.glob('.khattri-artifact-*')),[])


class ArtifactInitialOpenGuardTests(unittest.TestCase):
    fixture=AtomicArtifactPublicationTests.fixture

    def swapped_source(self, kind):
        import os
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);b,source,dest=self.fixture(root);real=b.os.open
            parked=root/'original-source';replacement=root/'replacement'
            replacement.write_bytes(b'not-authorized-for-reading')
            swapped=False
            def substitute(path, flags, *args, **kwargs):
                nonlocal swapped
                if Path(path)==source and not swapped:
                    swapped=True;source.rename(parked)
                    if kind=='symlink':
                        self.assertTrue(flags & os.O_NOFOLLOW)
                        source.symlink_to(replacement)
                    elif kind=='fifo':
                        # Assert before opening so a regression cannot hang the suite.
                        self.assertTrue(flags & os.O_NONBLOCK)
                        os.mkfifo(source)
                    else:source.write_bytes(parked.read_bytes())
                return real(path,flags,*args,**kwargs)
            with patch.object(b.os,'open',side_effect=substitute), \
                    patch.object(b.shutil,'copyfileobj') as copy, \
                    self.assertRaises((OSError,RuntimeError)):
                b._copy_new_artifact(source,dest)
            self.assertTrue(swapped);copy.assert_not_called()
            self.assertFalse(dest.exists())
            self.assertEqual(list(root.glob('.khattri-artifact-*')),[])
            self.assertTrue(source.is_symlink() if kind=='symlink' else source.exists())
            self.assertEqual(replacement.read_bytes(),b'not-authorized-for-reading')
            self.assertEqual(parked.read_bytes(),b'verified-fixture-bytes'*100)

    @unittest.skipUnless(hasattr(__import__('os'),'O_NOFOLLOW'),'requires no-follow open')
    def test_symlink_swap_at_initial_open_is_not_followed(self):
        self.swapped_source('symlink')

    @unittest.skipUnless(hasattr(__import__('os'),'mkfifo'),'requires POSIX FIFO')
    def test_fifo_swap_at_initial_open_is_nonblocking_and_never_copied(self):
        self.swapped_source('fifo')

    def test_identical_byte_replacement_at_initial_open_never_copied(self):
        self.swapped_source('regular')


@unittest.skipUnless(__import__('os').name == 'posix','legacy rehearsal requires POSIX')
class CutoverUpdaterInterlockTests(unittest.TestCase):
    def test_cutover_marker_blocks_apply_and_rollback_at_every_checked_scope(self):
        for scope in ('kit','app','runtime','stage','stage_app'):
            with self.subTest(scope=scope),tempfile.TemporaryDirectory() as td:
                root=Path(td);kit=root/'kit';runtime=kit/'runtime';stage=root/'stage'
                runtime.mkdir(parents=True);(kit/'app').mkdir();(stage/'app').mkdir(parents=True)
                folder={'kit':kit,'app':kit/'app','runtime':runtime,'stage':stage,'stage_app':stage/'app'}[scope]
                marker=folder/'CUTOVER-JOURNAL.json';marker.write_bytes(b'unresolved fixture journal')
                with patch.object(UPDATER,'_snapshot_signature_bundle',side_effect=AssertionError('no payload reads')):
                    self.assertEqual(UPDATER.apply_update(kit,runtime,stage,'11.99'),
                                     (False,'stop_or_recovery_pending',None))
                self.assertEqual(UPDATER._legacy_write_hold(kit,runtime,stage,rollback=True),
                                 'stop_or_recovery_pending')
                self.assertEqual(marker.read_bytes(),b'unresolved fixture journal')
                self.assertEqual(list(runtime.glob('backup-*')),[])
                if scope in ('kit','app','runtime'):
                    rc,lines=UPDATER.rollback_once(kit,runtime)
                    self.assertNotEqual(rc,0)
                    self.assertTrue(any('stop_or_recovery_pending' in line for line in lines))


class SplitStoreInspectionCliTests(unittest.TestCase):
    setUpClass=classmethod(SignedCutoverTransactionTests.setUpClass.__func__)
    tearDownClass=classmethod(SignedCutoverTransactionTests.tearDownClass.__func__)
    fixture=SignedCutoverTransactionTests.fixture
    paths=IndependentAnchorTests.paths
    step=IndependentAnchorTests.step

    def cli_fixture(self, root):
        from datetime import datetime,timezone,timedelta
        now=datetime.now(timezone.utc).replace(microsecond=0)
        stamp=lambda t:t.strftime('%Y-%m-%dT%H:%M:%SZ')
        b,k=self.fixture(issued_utc=stamp(now-timedelta(seconds=30)),expires_utc=stamp(now+timedelta(minutes=5)))
        k['now']=now;j,a=self.paths(root)
        argv=['--version','11.23.0','--inspect-cutover-stores',str(j),'--anchor-store',str(a),
              '--approval-json',k['payload'].decode(),'--approval-signature-hex',k['signature'].hex(),
              '--approval-public-key-hex',k['public_key_der'].hex(),
              '--trusted-key-sha256',k['trusted_key_sha256'],'--expected-cutover-pins',json.dumps(k['expected'])]
        return b,k,j,a,argv

    def invoke(self,b,argv,rc):
        import io
        with patch('sys.stdout',new_callable=io.StringIO) as out:
            self.assertEqual(b.main(argv),rc)
        return out.getvalue()

    def test_signed_synchronized_and_journal_ahead_diagnosis_never_writes(self):
        with tempfile.TemporaryDirectory() as td:
            b,k,j,a,argv=self.cli_fixture(Path(td))
            doc=json.loads(self.invoke(b,argv,0));self.assertEqual(doc['disposition'],'not_started')
            self.assertFalse(j.exists());self.assertFalse(a.exists())
            self.step(b,k,j,a,'prepare');old=a.read_bytes();self.step(b,k,j,a,'park_old')
            before=j.read_bytes(),a.read_bytes()
            doc=json.loads(self.invoke(b,argv,0));self.assertTrue(doc['stores_synchronized'])
            self.assertEqual((j.read_bytes(),a.read_bytes()),before)
            a.write_bytes(old);before=j.read_bytes(),a.read_bytes()
            doc=json.loads(self.invoke(b,argv,1));self.assertEqual(doc['disposition'],'hold_journal_ahead_one_step')
            self.assertFalse(doc['activation_allowed']);self.assertFalse(doc['rollback_allowed'])
            self.assertEqual((j.read_bytes(),a.read_bytes()),before)

    def test_invalid_expired_or_wrong_independent_inputs_hold_without_creation(self):
        with tempfile.TemporaryDirectory() as td:
            b,k,j,a,argv=self.cli_fixture(Path(td))
            for flag,value in (('--approval-signature-hex','00'*64),
                               ('--approval-public-key-hex','not-der'),
                               ('--trusted-key-sha256','0'*64),
                               ('--expected-cutover-pins','{"transaction_id":"a","transaction_id":"b"}'),
                               ('--approval-json',k['payload'].decode().replace('2026','2020'))):
                with self.subTest(flag=flag):
                    bad=list(argv);bad[bad.index(flag)+1]=value
                    self.assertIn('KIT_RECOVERY_HOLD',self.invoke(b,bad,1))
                    self.assertFalse(j.exists());self.assertFalse(a.exists())

    def test_mixed_modes_and_orphan_public_inputs_are_usage_errors_before_inspection(self):
        with tempfile.TemporaryDirectory() as td:
            b,k,j,a,argv=self.cli_fixture(Path(td))
            for bad in (argv+['--offline-demo'],argv+['--timestamp','2026-11-25T10:00:00Z'],
                        ['--version','11.23.0','--anchor-store',str(a)]):
                with self.subTest(last=bad[-1]),patch('sys.stderr'), \
                        patch.object(b,'inspect_cutover_stores') as inspect,self.assertRaises(SystemExit) as exc:
                    b.main(bad)
                self.assertEqual(exc.exception.code,2);inspect.assert_not_called()
            self.assertFalse(j.exists());self.assertFalse(a.exists())

    def test_isolated_cli_process_verifies_public_signature_without_creating_stores(self):
        import subprocess,sys
        with tempfile.TemporaryDirectory() as td:
            b,k,j,a,argv=self.cli_fixture(Path(td))
            result=subprocess.run([sys.executable,'-I','-B',str(REPO_ROOT/'tools/build_laptop_kit.py'),*argv],
                                  cwd=td,capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            doc=json.loads(result.stdout)
            self.assertEqual(doc['disposition'],'not_started')
            self.assertFalse(doc['stores_modified']);self.assertFalse(doc['recovery_authorized'])
            self.assertFalse(j.exists());self.assertFalse(a.exists())


class HandoffInputSnapshotTests(unittest.TestCase):
    _fixture=StagedPackageHandoffTests._fixture

    def test_companion_mutated_after_zip_reads_never_returns_verified(self):
        with tempfile.TemporaryDirectory() as td:
            b,p,c,commit,loader=self._fixture(Path(td));digest=hashlib.sha256(p.read_bytes()).hexdigest()
            real=b._sha256;calls=0
            def hash_then_change(path):
                nonlocal calls
                value=real(path);calls+=1
                if calls==2:c.write_bytes(b'late replacement index')
                return value
            with patch.object(b,'_load',side_effect=loader),patch.object(b,'_sha256',side_effect=hash_then_change), \
                    self.assertRaisesRegex(RuntimeError,'handoff_input_changed'):
                b.validate_staged_package(p,c,expected_sha256=digest,expected_commit=commit,expected_version='11.44.0')
            self.assertEqual(c.read_bytes(),b'late replacement index')

    def test_identical_byte_companion_replacement_is_detected(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);b,p,c,commit,loader=self._fixture(root);digest=hashlib.sha256(p.read_bytes()).hexdigest()
            real=b._sha256;calls=0;original=c.read_bytes()
            def hash_then_change(path):
                nonlocal calls
                value=real(path);calls+=1
                if calls==2:
                    c.rename(root/'parked-index');c.write_bytes(original)
                return value
            with patch.object(b,'_load',side_effect=loader),patch.object(b,'_sha256',side_effect=hash_then_change), \
                    self.assertRaisesRegex(RuntimeError,'handoff_input_changed'):
                b.validate_staged_package(p,c,expected_sha256=digest,expected_commit=commit,expected_version='11.44.0')
            self.assertEqual(c.read_bytes(),original);self.assertEqual((root/'parked-index').read_bytes(),original)

    def test_parent_replacement_detected_even_when_original_file_inodes_are_moved_back(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);folder=root/'inputs';folder.mkdir();b,p,c,commit,loader=self._fixture(folder)
            digest=hashlib.sha256(p.read_bytes()).hexdigest();real=b._sha256;calls=0
            def hash_then_change(path):
                nonlocal calls
                value=real(path);calls+=1
                if calls==2:
                    folder.rename(root/'parked');folder.mkdir()
                    (root/'parked'/p.name).rename(p);(root/'parked'/c.name).rename(c)
                return value
            with patch.object(b,'_load',side_effect=loader),patch.object(b,'_sha256',side_effect=hash_then_change), \
                    self.assertRaisesRegex(RuntimeError,'handoff_input_route_changed'):
                b.validate_staged_package(p,c,expected_sha256=digest,expected_commit=commit,expected_version='11.44.0')
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),digest)


class StableShaIndexReadTests(unittest.TestCase):
    raw=('a'*64+'  app/data.txt\n').encode()

    def test_hardlinked_file_and_linked_parent_refused_before_open(self):
        import os
        for kind in ('hardlink','parent_link'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as td:
                root=Path(td);folder=root/'source';folder.mkdir();path=folder/'index.txt';path.write_bytes(self.raw)
                if kind=='hardlink':os.link(path,root/'alias.txt');candidate=path
                else:
                    alias=root/'alias';alias.symlink_to(folder,target_is_directory=True);candidate=alias/path.name
                with patch.object(UPDATER.os,'open',side_effect=AssertionError('must not open unsafe index')):
                    self.assertEqual(UPDATER.parse_sha_index(candidate),{})
                self.assertEqual(path.read_bytes(),self.raw)

    def test_same_byte_replacement_or_parent_swap_during_open_invalidates_read(self):
        for kind in ('file','parent'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as td:
                root=Path(td);folder=root/'source';folder.mkdir();path=folder/'index.txt';path.write_bytes(self.raw)
                real=UPDATER.os.open
                def open_then_swap(name,flags,*args,**kwargs):
                    fd=real(name,flags,*args,**kwargs)
                    if Path(name)==path:
                        if kind=='file':
                            path.rename(root/'parked-index');path.write_bytes(self.raw)
                        else:
                            folder.rename(root/'parked');folder.mkdir();(root/'parked'/path.name).rename(path)
                    return fd
                with patch.object(UPDATER.os,'open',side_effect=open_then_swap):
                    self.assertEqual(UPDATER.parse_sha_index(path),{})
                self.assertEqual(path.read_bytes(),self.raw)

    def test_stable_relative_index_preserves_comments_case_and_binary_marker_support(self):
        import os
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as td:
            path=Path(td)/'index.txt';raw=('# public fixture\n'+'A'*64+' *app/हिंदी.txt\n').encode()
            path.write_bytes(raw);relative=Path(os.path.relpath(path,REPO_ROOT))
            self.assertEqual(UPDATER.parse_sha_index(relative),{'app/हिंदी.txt':'a'*64})
            self.assertEqual(path.read_bytes(),raw)

    def test_in_place_mutation_after_read_is_rejected_and_left_untouched(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'index.txt';path.write_bytes(self.raw);real=UPDATER.os.fstat;calls=0
            changed=('b'*64+'  app/data.txt\n').encode()
            def stat_after_mutation(fd):
                nonlocal calls
                calls+=1
                if calls==2:
                    before=path.stat();path.write_bytes(changed)
                    # Make the mutation observable even on coarse-time mounts.
                    UPDATER.os.utime(path,ns=(before.st_atime_ns,before.st_mtime_ns+1_000_000_000))
                return real(fd)
            with patch.object(UPDATER.os,'fstat',side_effect=stat_after_mutation):
                self.assertEqual(UPDATER.parse_sha_index(path),{})
            self.assertEqual(path.read_bytes(),changed)
