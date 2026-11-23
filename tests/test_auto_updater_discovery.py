import importlib.util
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


class AutoUpdaterDiscoveryTests(unittest.TestCase):
    def _candidate(self, folder: Path, version: int, zip_bytes=b"zip", index_bytes=b"index"):
        folder.mkdir(parents=True, exist_ok=True)
        zip_path = folder / f"Khattri-Sovereign-Core-v11.{version}-Laptop-Kit.zip"
        index_path = folder / f"SHA256-KIT-V11.{version}.txt"
        zip_path.write_bytes(zip_bytes)
        index_path.write_bytes(index_bytes)
        return zip_path, index_path

    def test_discovers_newer_pair_in_nested_runtime_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "00-KHATTRI-LAPTOP-24X7-CORE-V11"
            self._candidate(root, 23)
            runtime = root / "Khattri-Sovereign-Core-v11.17-Laptop-Kit" / "Khattri-Sovereign-Core-v11" / "runtime"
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
