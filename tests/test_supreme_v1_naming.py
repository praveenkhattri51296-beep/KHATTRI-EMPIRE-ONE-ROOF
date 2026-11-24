"""KHATTRI SUPREME V1 canonical naming, alias and extreme-case tests.

These tests pin the single public name while proving that legacy installed kits
remain readable. No network, no credential access, no destructive file action.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT / "config" / "supreme-v1-naming.json"


def _load(path: Path, tag: str):
    spec = importlib.util.spec_from_file_location(tag, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CONTRACT = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
UPDATER = _load(ROOT / "kit-source-v11.23/app/scripts/auto_updater.py", "supreme_v1_updater")
MIRROR = _load(ROOT / "kit-source-v11.23/app/scripts/laptop_runtime_mirror.py", "supreme_v1_mirror")
MANIFEST = _load(ROOT / "kit-source-v11.23/app/scripts/system_manifest.py", "supreme_v1_manifest")
BUILDER = _load(ROOT / "tools/build_laptop_kit.py", "supreme_v1_builder")


class SupremeV1NamingTests(unittest.TestCase):
    def test_contract_has_one_public_name_and_one_job_per_folder(self):
        self.assertEqual(CONTRACT["canonical_display_name"], "KHATTRI SUPREME V1")
        self.assertEqual(CONTRACT["canonical_slug"], "KHATTRI-SUPREME-V1")
        rows = CONTRACT["drive"]["layout"]
        names = [row["name"] for row in rows]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual([row["order"] for row in rows],
                         sorted(row["order"] for row in rows))
        self.assertTrue(all(row["job"] for row in rows))
        self.assertEqual(CONTRACT["boundaries"]["permanent_deletion"], False)
        self.assertEqual(CONTRACT["boundaries"]["real_money_access"], False)
        self.assertEqual(CONTRACT["boundaries"]["ch2_unlock"], False)

    def test_builder_uses_canonical_artifact_names(self):
        self.assertEqual(BUILDER.ZIP_WRAPPER, CONTRACT["kit"]["wrapper"])
        self.assertEqual(BUILDER.INDEX_NAME, "SHA256-KHATTRI-SUPREME-V1.txt")
        self.assertEqual(
            CONTRACT["kit"]["zip_template"].format(minor="40"),
            "KHATTRI-SUPREME-V1.40-Laptop-Kit.zip",
        )
        self.assertEqual(
            CONTRACT["kit"]["index_template"].format(minor="40"),
            "SHA256-KHATTRI-SUPREME-V1.40.txt",
        )

    def test_updater_accepts_canonical_and_legacy_names(self):
        self.assertEqual(UPDATER.CANONICAL_FOLDER_NAME, "KHATTRI SUPREME V1")
        self.assertIn("00-KHATTRI-LAPTOP-24X7-CORE-V11", UPDATER.KIT_FOLDER_NAMES)
        canonical_zip = "KHATTRI-SUPREME-V1.40-Laptop-Kit.zip"
        legacy_zip = "Khattri-Sovereign-Core-v11.40-Laptop-Kit.zip"
        canonical_index = "SHA256-KHATTRI-SUPREME-V1.40.txt"
        legacy_index = "SHA256-KIT-V11.40.txt"
        self.assertEqual(UPDATER.ZIP_RE.match(canonical_zip).group(1),
                         UPDATER.ZIP_RE.match(legacy_zip).group(1))
        self.assertEqual(UPDATER.SHA_RE.match(canonical_index).group(1),
                         UPDATER.SHA_RE.match(legacy_index).group(1))
        self.assertIsNone(UPDATER.ZIP_RE.match("RANDOM-KIT.40-Laptop-Kit.zip"))
        self.assertIsNone(UPDATER.SHA_RE.match("SHA256-RANDOM.40.txt"))

    def test_updater_verifies_both_wrapper_names_and_refuses_extra_root(self):
        import hashlib
        index_name = "SHA256-KHATTRI-SUPREME-V1.txt"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = b"canonical-kit-body\n"
            digest = hashlib.sha256(payload).hexdigest()
            index = {index_name: "stale-self-digest", "app/scripts/auto_updater.py": digest}
            for wrapper in UPDATER.WRAPPER_NAMES:
                archive = root / f"{wrapper.replace('/', '_')}.zip"
                with zipfile.ZipFile(archive, "w") as zf:
                    zf.writestr(f"{wrapper}/app/scripts/auto_updater.py", payload)
                    zf.writestr(f"{wrapper}/{index_name}", b"self")
                ok, reason = UPDATER.verify_zip_against_index(archive, index, index_name)
                self.assertTrue(ok, reason)
            bad_archive = root / "bad-wrapper.zip"
            with zipfile.ZipFile(bad_archive, "w") as zf:
                zf.writestr(f"UNKNOWN-WRAPPER/app/scripts/auto_updater.py", payload)
            ok, reason = UPDATER.verify_zip_against_index(bad_archive, index, index_name)
            self.assertFalse(ok)
            self.assertIn("not_in_index", reason)

    def test_canonical_and_legacy_candidate_pairs_are_both_discovered(self):
        with tempfile.TemporaryDirectory() as tmp:
            sync = Path(tmp) / CONTRACT["canonical_display_name"]
            sync.mkdir()
            (sync / "KHATTRI-SUPREME-V1.40-Laptop-Kit.zip").write_bytes(b"new")
            (sync / "SHA256-KHATTRI-SUPREME-V1.40.txt").write_bytes(b"new-index")
            legacy = sync / "legacy"
            legacy.mkdir()
            (legacy / "Khattri-Sovereign-Core-v11.39-Laptop-Kit.zip").write_bytes(b"old")
            (legacy / "SHA256-KIT-V11.39.txt").write_bytes(b"old-index")
            found = UPDATER.find_candidates(sync)
            self.assertEqual([item[0] for item in found], [(11, 40, 0), (11, 39, 0)])

    def test_version_history_folder_is_not_an_active_update_candidate(self):
        self.assertIn("09-version-history", UPDATER._SKIP_CANDIDATE_DIRS)
        with tempfile.TemporaryDirectory() as tmp:
            sync = Path(tmp) / "sync"
            history = sync / "09-VERSION-HISTORY"
            history.mkdir(parents=True)
            (history / "KHATTRI-SUPREME-V1.40-Laptop-Kit.zip").write_bytes(b"old")
            (history / "SHA256-KHATTRI-SUPREME-V1.40.txt").write_bytes(b"old-index")
            self.assertEqual(UPDATER.find_candidates(sync), [])

    def test_same_version_canonical_and_legacy_candidates_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sync = root / "sync"
            sync.mkdir()
            (sync / "KHATTRI-SUPREME-V1.40-Laptop-Kit.zip").write_bytes(b"a")
            (sync / "SHA256-KHATTRI-SUPREME-V1.40.txt").write_bytes(b"ia")
            legacy = sync / "legacy"
            legacy.mkdir()
            (legacy / "Khattri-Sovereign-Core-v11.40-Laptop-Kit.zip").write_bytes(b"b")
            (legacy / "SHA256-KIT-V11.40.txt").write_bytes(b"ib")
            kit = root / "kit"
            kit.mkdir()
            (kit / "VERSION.json").write_text(json.dumps({"version": "11.39.0"}))
            rc, notes = UPDATER.check_once(kit, root / "runtime", sync)
            self.assertEqual(rc, 1)
            self.assertTrue(any("conflicting_same_version_candidates" in n for n in notes))

    def test_mirror_prefers_canonical_name_but_keeps_legacy_alias(self):
        self.assertIn("KHATTRI SUPREME V1", MIRROR.KIT_SYNC_FOLDER_NAMES)
        self.assertIn("KHATTRI-SUPREME-V1-Laptop-Kit", MIRROR.CANONICAL_KIT_FOLDER_NAMES)
        self.assertNotIn("KHATTRI-SUPREME-V1", MIRROR.CANONICAL_KIT_FOLDER_NAMES)
        self.assertIn("Khattri-Sovereign-Core-v11-Laptop-Kit",
                      MIRROR.CANONICAL_KIT_FOLDER_NAMES)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "My Drive"
            stale = root / "00-KHATTRI-LAPTOP-24X7-CORE-V11" / \
                "Khattri-Sovereign-Core-v11.17-Laptop-Kit" / "KHATTRI-SUPREME-V1" / "runtime"
            canonical = root / "KHATTRI SUPREME V1" / \
                "KHATTRI-SUPREME-V1-Laptop-Kit" / "KHATTRI-SUPREME-V1" / "runtime"
            for path in (stale, canonical):
                path.mkdir(parents=True)
                (path / "heartbeat.json").write_text("{}\n")
            target, reason = MIRROR._find_mirror_target(root)
            self.assertEqual(target, canonical)
            self.assertEqual(reason, "canonical_kit_runtime")

    def test_system_manifest_states_canonical_root_without_claiming_authority(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "VERSION.json").write_text(json.dumps({"version": "11.40.0"}))
            payload = MANIFEST.build_manifest(root, root / "runtime")
            system = payload["system"]
            self.assertEqual(system["canonical_display_name"], "KHATTRI SUPREME V1")
            self.assertEqual(system["canonical_windows_root"],
                             CONTRACT["canonical_windows_root"])
            self.assertNotEqual(system["canonical_windows_root"],
                                system["legacy_windows_root"])
            self.assertIs(system["publish_authorized"], False)


if __name__ == "__main__":
    unittest.main()
