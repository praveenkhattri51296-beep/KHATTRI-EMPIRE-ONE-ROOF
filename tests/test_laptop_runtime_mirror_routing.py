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
