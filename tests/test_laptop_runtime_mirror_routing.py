import importlib.util
import tempfile
import unittest
from unittest import mock
from pathlib import Path


SCRIPT = (Path(__file__).resolve().parents[1] / "kit-source-v11.23" /
          "app/scripts/laptop_runtime_mirror.py")
SPEC = importlib.util.spec_from_file_location("laptop_runtime_mirror_routing", SCRIPT)
MIRROR = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MIRROR)


class MirrorTargetRoutingTests(unittest.TestCase):
    def _runtime(self, root: Path, kit_folder: str) -> Path:
        runtime = (root / "KHATTRI SUPREME V1" / kit_folder /
                   "KHATTRI-SUPREME-V1" / "runtime")
        runtime.mkdir(parents=True)
        (runtime / "heartbeat.json").write_text("{}\n", encoding="utf-8")
        return runtime

    def test_canonical_unversioned_runtime_beats_stale_versioned_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "My Drive"
            root.mkdir()
            stale = self._runtime(root, "Khattri-Sovereign-Core-v11.17-Laptop-Kit")
            canonical = self._runtime(root, MIRROR.CANONICAL_KIT_FOLDER_NAME)

            target, reason = MIRROR._find_mirror_target(root)

            self.assertEqual(target, canonical)
            self.assertNotEqual(target, stale)
            self.assertEqual(reason, "canonical_kit_runtime")

    def test_multiple_noncanonical_runtime_targets_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "My Drive"
            root.mkdir()
            self._runtime(root, "Khattri-Sovereign-Core-v11.17-Laptop-Kit")
            self._runtime(root, "Khattri-Sovereign-Core-v11.21-Laptop-Kit")

            target, reason = MIRROR._find_mirror_target(root)

            self.assertIsNone(target)
            self.assertEqual(reason, "ambiguous_runtime_targets")

    def test_detect_dest_prefers_canonical_across_overlapping_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            stale_root = base / "My Drive" / "stale-view"
            canonical_root = base / "My Drive" / "canonical-view"
            stale = self._runtime(stale_root, "Khattri-Sovereign-Core-v11.17-Laptop-Kit")
            canonical = self._runtime(canonical_root, MIRROR.CANONICAL_KIT_FOLDER_NAME)

            with mock.patch.object(MIRROR, "candidate_roots", return_value=[stale_root, canonical_root]):
                target, reason = MIRROR.detect_dest()

            self.assertEqual(target, canonical)
            self.assertNotEqual(target, stale)
            self.assertEqual(reason, "detected_canonical_kit_runtime")

    def test_detect_dest_refuses_multiple_canonical_targets_across_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            first_root = base / "My Drive" / "first"
            second_root = base / "My Drive" / "second"
            self._runtime(first_root, MIRROR.CANONICAL_KIT_FOLDER_NAME)
            self._runtime(second_root, MIRROR.CANONICAL_KIT_FOLDER_NAME)

            with mock.patch.object(MIRROR, "candidate_roots", return_value=[first_root, second_root]):
                target, reason = MIRROR.detect_dest()

            self.assertIsNone(target)
            self.assertEqual(reason, "ambiguous_canonical_runtime_targets")

    def test_no_existing_target_reports_absence_for_safe_root_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            target, reason = MIRROR._find_mirror_target(Path(tmp))

            self.assertIsNone(target)
            self.assertEqual(reason, "no_existing_runtime_target")


if __name__ == "__main__":
    unittest.main()


class BridgeReportPublicationTests(unittest.TestCase):
    def test_staged_in_place_mutation_does_not_replace_existing_report(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);target=root/MIRROR.BRIDGE_PROOF_FILE;target.write_bytes(b'original')
            def mutate():
                next(root.glob('.v1-bridge-*.tmp')).write_bytes(b'{}\n')
            with self.assertRaisesRegex(OSError,'staged report bytes changed'):
                MIRROR._replace_bridge_report(root,target.name,{'state':'fixture'},before_replace=mutate)
            self.assertEqual(target.read_bytes(),b'original')
            self.assertEqual(list(root.glob('.v1-bridge-*.tmp')),[])

    def test_concurrent_final_replacement_is_reported_and_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);target=root/MIRROR.BRIDGE_PROOF_FILE;real=MIRROR.os.replace
            def replace(src,dst):
                real(src,dst);target.unlink();target.write_bytes(b'concurrent')
            with mock.patch.object(MIRROR.os,'replace',side_effect=replace), \
                    self.assertRaisesRegex(OSError,'published report changed'):
                MIRROR._replace_bridge_report(root,target.name,{'state':'fixture'})
            self.assertEqual(target.read_bytes(),b'concurrent')

    def test_oversized_or_nonfinite_report_is_rejected_before_staging(self):
        for payload,error in (({'data':'x'*MIRROR.BRIDGE_REPORT_LIMIT},OSError),
                              ({'value':float('nan')},ValueError)):
            with self.subTest(error=error),tempfile.TemporaryDirectory() as td:
                root=Path(td)
                with mock.patch.object(MIRROR.tempfile,'mkstemp') as stage,self.assertRaises(error):
                    MIRROR._replace_bridge_report(root,MIRROR.BRIDGE_PROOF_FILE,payload)
                stage.assert_not_called();self.assertEqual(list(root.iterdir()),[])

    def test_success_is_exact_bytes_and_file_sync_failure_preserves_old_report(self):
        import json
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);target=root/MIRROR.BRIDGE_PROOF_FILE;target.write_bytes(b'original')
            with mock.patch.object(MIRROR.os,'fsync',side_effect=OSError('fixture')),self.assertRaises(OSError):
                MIRROR._replace_bridge_report(root,target.name,{'state':'fixture'})
            self.assertEqual(target.read_bytes(),b'original')
            self.assertEqual(list(root.glob('.v1-bridge-*.tmp')),[])
            payload={'state':'fixture','unicode':'हिंदी'}
            self.assertIsNone(MIRROR._replace_bridge_report(root,target.name,payload))
            self.assertEqual(target.read_bytes(),(json.dumps(payload,indent=2,sort_keys=True)+'\n').encode())

    def test_in_place_final_mutation_is_not_acknowledged_as_handoff(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);target=root/MIRROR.BRIDGE_PROOF_FILE;real=MIRROR.os.replace
            def replace(src,dst):
                real(src,dst);target.write_bytes(b'changed in place')
            with mock.patch.object(MIRROR.os,'replace',side_effect=replace), \
                    self.assertRaisesRegex(OSError,'published report changed'):
                MIRROR._replace_bridge_report(root,target.name,{'state':'fixture'})
            self.assertEqual(target.read_bytes(),b'changed in place')


class CutoverBridgeInterlockTests(unittest.TestCase):
    def test_journal_at_each_supervisor_scope_blocks_handoff_bind_and_feed_before_reads(self):
        for scope in ('kit','app','runtime'):
            with self.subTest(scope=scope),tempfile.TemporaryDirectory() as td:
                root=Path(td);runtime=root/'runtime';runtime.mkdir();(root/'app').mkdir()
                folder={'kit':root,'app':root/'app','runtime':runtime}[scope]
                marker=folder/'CUTOVER-JOURNAL.json';marker.write_bytes(b'unresolved fixture journal')
                with mock.patch.object(MIRROR,'detect_bridge_dest',side_effect=AssertionError('no discovery')), \
                        mock.patch.object(MIRROR,'_read_plain_local_bytes',side_effect=AssertionError('no reads')):
                    self.assertEqual(MIRROR._handoff_bridge(runtime,None,None),(2,'paused'))
                    self.assertEqual(MIRROR._bind_bridge_dest(runtime,root),(2,'paused'))
                    self.assertEqual(MIRROR.observe_bound_v1_update_feed(runtime,None),(None,'paused_or_halted'))
                self.assertEqual(marker.read_bytes(),b'unresolved fixture journal')

    def test_broken_link_and_directory_journal_are_holds_not_parsed_receipts(self):
        for kind in ('broken_link','directory'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as td:
                root=Path(td);runtime=root/'runtime';runtime.mkdir();marker=runtime/'CUTOVER-JOURNAL.json'
                if kind=='broken_link':marker.symlink_to(root/'absent')
                else:marker.mkdir()
                self.assertTrue(MIRROR._bridge_halted(runtime))
                self.assertTrue(marker.is_symlink() if kind=='broken_link' else marker.is_dir())


class BridgeReadRouteTests(unittest.TestCase):
    def test_linked_ancestor_is_refused_before_open_for_local_and_sync_reads(self):
        for sync in (False,True):
            with self.subTest(sync=sync),tempfile.TemporaryDirectory() as td:
                root=Path(td);real=root/'real';real.mkdir();(real/'report.json').write_bytes(b'fixture')
                alias=root/'alias';alias.symlink_to(real,target_is_directory=True)
                with mock.patch.object(MIRROR.os,'open',side_effect=AssertionError('must not open through link')):
                    self.assertEqual(MIRROR._read_stable_bridge_bytes(alias/'report.json',100,allow_sync_reparse=sync),b'')
                self.assertEqual((real/'report.json').read_bytes(),b'fixture')

    def test_parent_replacement_during_open_is_refused_even_for_same_file_inode(self):
        import os
        for sync in (False,True):
            with self.subTest(sync=sync),tempfile.TemporaryDirectory() as td:
                root=Path(td);folder=root/'folder';folder.mkdir();path=folder/'report.json';path.write_bytes(b'fixture')
                real=MIRROR.os.open;changed=False
                def swap(name,flags,*args,**kwargs):
                    nonlocal changed
                    if Path(name)==path and not changed:
                        changed=True;folder.rename(root/'parked');folder.mkdir()
                        # Move the original inode to defeat file-only snapshots.
                        os.rename(root/'parked'/'report.json',path)
                    return real(name,flags,*args,**kwargs)
                with mock.patch.object(MIRROR.os,'open',side_effect=swap):
                    self.assertEqual(MIRROR._read_stable_bridge_bytes(path,100,allow_sync_reparse=sync),b'')
                self.assertTrue(changed);self.assertEqual(path.read_bytes(),b'fixture')

    def test_regular_relative_route_remains_readable_and_bounded(self):
        import os
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as td:
            path=Path(td)/'report.json';path.write_bytes(b'fixture')
            relative=Path(os.path.relpath(path,Path.cwd()))
            self.assertEqual(MIRROR._read_plain_local_bytes(relative),b'fixture')
            self.assertEqual(MIRROR._read_stable_bridge_bytes(relative,3),b'')


class BridgeReportJsonContractTests(unittest.TestCase):
    def test_invalid_extensions_and_encodings_cannot_become_reports(self):
        variants=[b'{"state":"healthy","extra":NaN}',b'{"extra":Infinity}',
                  b'{"extra":-Infinity}',b'{"extra":1e9999}',
                  b'{"extra":{"x":1,"x":2}}',b'{"extra":"\xff"}',
                  '{"state":"healthy"}'.encode('utf-16'),
                  b'{"state":"healthy"}'+b' '*MIRROR.BRIDGE_REPORT_LIMIT]
        for raw in variants:
            with self.subTest(size=len(raw)):
                self.assertEqual(MIRROR._decode_bridge_report(raw),{})

    def test_finite_utf8_extensions_are_preserved_without_coercing_integers(self):
        import json
        doc={'state':'fixture','extension':{'fraction':1.25,'integer':10**100,'text':'हिंदी','empty':None}}
        raw=json.dumps(doc,ensure_ascii=False).encode('utf-8')
        decoded=MIRROR._decode_bridge_report(raw)
        self.assertEqual(decoded,doc);self.assertIs(type(decoded['extension']['integer']),int)

    def test_invalid_local_report_bytes_are_preserved_by_shared_reader(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'report.json';raw=b'{"state":"healthy","extra":NaN}';path.write_bytes(raw)
            self.assertEqual(MIRROR._read_bridge_report(path),{})
            self.assertEqual(path.read_bytes(),raw)
