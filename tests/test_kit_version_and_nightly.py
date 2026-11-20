"""Tests for kit-build/kit_version.py and kit-build/nightly_status.py.

What the Owner is owed here:
  1. A kit can say which version it is, and a stale kit is FLAGGED, not passed.
  2. A kit cannot certify itself: expected files come from the repo inventory.
  3. A hash mismatch on any inventoried file is a failure.
  4. The nightly summary never invents a status, and never claims Stage 2 is open.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kit-build"))

import kit_version as kv  # noqa: E402
import nightly_status as ns  # noqa: E402

KIT_VERSION_PY = ROOT / "kit-build" / "kit_version.py"
NIGHTLY_PY = ROOT / "kit-build" / "nightly_status.py"


def _make_kit(root: Path, version: str = "11.5.0") -> Path:
    """Create a minimal kit that satisfies APP_FILES and carries a manifest."""
    for rel in kv.APP_FILES:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"# {rel}\n", encoding="utf-8")
    manifest = kv.build_manifest(root, version=version, main_commit="da71f74",
                                 previous="11.4.0", notes="test kit")
    kv.write_manifest(root, manifest)
    return root


class VersionParseTests(unittest.TestCase):
    def test_parse_accepts_plain_and_v_prefixed(self):
        self.assertEqual(kv._parse_version("11.5.0"), (11, 5, 0))
        self.assertEqual(kv._parse_version("v11.4.2"), (11, 4, 2))

    def test_parse_rejects_junk(self):
        for bad in ("", "11.5", "v", None, 11.5, "11.5.0.1", "eleven"):
            self.assertIsNone(kv._parse_version(bad), bad)

    def test_compare_orders_correctly(self):
        self.assertEqual(kv.compare_versions("11.4.0", "11.5.0"), -1)
        self.assertEqual(kv.compare_versions("11.5.0", "11.5.0"), 0)
        self.assertEqual(kv.compare_versions("11.6.0", "11.5.0"), 1)

    def test_compare_returns_none_when_unparseable(self):
        self.assertIsNone(kv.compare_versions("nope", "11.5.0"))


class ManifestTests(unittest.TestCase):
    def test_mirror_set_includes_the_nightly_summary(self):
        import laptop_runtime_mirror as mir
        self.assertIn("nightly-status.json", mir.MIRRORABLE)
        self.assertIn("heartbeat.json", mir.MIRRORABLE)
        self.assertIn("khattri_v11_ledger.jsonl", mir.MIRRORABLE)

    def test_inventory_is_not_empty_and_lists_the_mirror(self):
        self.assertIn("app/scripts/laptop_runtime_mirror.py", kv.APP_FILES)
        self.assertIn("app/scripts/nightly_status.py", kv.APP_FILES)
        self.assertGreaterEqual(len(kv.APP_FILES), 10)

    def test_manifest_records_publish_authorized_false(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = _make_kit(Path(tmp))
            m = json.loads((kit / kv.MANIFEST_NAME).read_text(encoding="utf-8"))
            self.assertIs(m["publish_authorized"], False)
            self.assertEqual(m["uploads_performed"], 0)
            self.assertEqual(m["network_calls"], 0)

    def test_manifest_has_no_duplicate_inventory_entries(self):
        self.assertEqual(len(kv.APP_FILES), len(set(kv.APP_FILES)))


class CheckKitTests(unittest.TestCase):
    def test_current_kit_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = _make_kit(Path(tmp))
            rc, notes = kv.check_kit(kit, expected_version="11.5.0")
            self.assertEqual(rc, 0, notes)

    def test_missing_manifest_returns_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, notes = kv.check_kit(Path(tmp))
            self.assertEqual(rc, 2)
            self.assertTrue(any("MANIFEST_MISSING" in n for n in notes), notes)

    def test_stale_kit_is_flagged_not_passed(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = _make_kit(Path(tmp), version="11.4.0")
            rc, notes = kv.check_kit(kit, expected_version="11.5.0")
            self.assertEqual(rc, 1, "a stale kit must not pass")
            self.assertTrue(any("KIT_STALE" in n for n in notes), notes)

    def test_ahead_kit_is_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = _make_kit(Path(tmp), version="11.9.0")
            rc, notes = kv.check_kit(kit, expected_version="11.5.0")
            self.assertEqual(rc, 1)
            self.assertTrue(any("AHEAD_OF_REPO" in n for n in notes), notes)

    def test_tampered_file_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = _make_kit(Path(tmp))
            (kit / "keep_awake.py").write_text("tampered\n", encoding="utf-8")
            rc, notes = kv.check_kit(kit)
            self.assertEqual(rc, 1)
            self.assertTrue(any("KIT_FILE_HASH_DRIFT" in n for n in notes), notes)

    def test_missing_inventoried_file_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = _make_kit(Path(tmp))
            (kit / "8-MIRROR-RUNTIME-TO-DRIVE.cmd").unlink()
            rc, notes = kv.check_kit(kit)
            self.assertEqual(rc, 1)
            self.assertTrue(any("KIT_FILE_MISSING" in n for n in notes), notes)

    def test_kit_claiming_publish_authority_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = _make_kit(Path(tmp))
            p = kit / kv.MANIFEST_NAME
            m = json.loads(p.read_text(encoding="utf-8"))
            m["publish_authorized"] = True
            p.write_text(json.dumps(m), encoding="utf-8")
            rc, notes = kv.check_kit(kit)
            self.assertEqual(rc, 1)
            self.assertTrue(any("CLAIMS_PUBLISH_AUTHORITY" in n for n in notes), notes)

    def test_differs_from_main_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = _make_kit(Path(tmp))
            mine = json.loads((kit / kv.MANIFEST_NAME).read_text(encoding="utf-8"))
            main = json.loads(json.dumps(mine))
            main["files"]["keep_awake.py"]["sha256"] = "0" * 64
            rc, notes = kv.check_kit(kit, main_manifest=main)
            self.assertEqual(rc, 1)
            self.assertTrue(any("DIFFERS_FROM_MAIN" in n for n in notes), notes)

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = _make_kit(Path(tmp))
            proc = subprocess.run([sys.executable, "-I", "-B", str(KIT_VERSION_PY),
                                   "--kit-root", str(kit), "--expect-version", "11.5.0"],
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            stale = subprocess.run([sys.executable, "-I", "-B", str(KIT_VERSION_PY),
                                    "--kit-root", str(kit), "--expect-version", "99.0.0"],
                                   capture_output=True, text=True, timeout=60)
            self.assertEqual(stale.returncode, 1)
            self.assertIn("KIT_STALE", stale.stdout)


class NightlyStatusTests(unittest.TestCase):
    def _runtime(self, tmp: Path, *, heartbeat: dict | None, ledger: bool = True) -> Path:
        rt = tmp / "runtime"
        rt.mkdir(parents=True, exist_ok=True)
        if heartbeat is not None:
            (rt / "heartbeat.json").write_text(json.dumps(heartbeat), encoding="utf-8")
        if ledger:
            (rt / "khattri_v11_ledger.jsonl").write_text(
                json.dumps({"event": {"kind": "readiness_cycle", "cycle": 9}}) + "\n",
                encoding="utf-8")
        return rt

    def test_missing_heartbeat_is_unknown_not_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = self._runtime(Path(tmp), heartbeat=None)
            s = ns.build_status(Path(tmp), rt)
            self.assertEqual(s["worker"]["liveness"], "unknown")
            self.assertEqual(s["stage1"]["state"], "prep_not_proven")

    def test_fresh_heartbeat_is_fresh(self):
        from datetime import datetime, timezone
        with tempfile.TemporaryDirectory() as tmp:
            hb = {"updated_at_utc": datetime.now(timezone.utc).isoformat(),
                  "cycle": 3, "publish_authorized": False, "ok": True}
            rt = self._runtime(Path(tmp), heartbeat=hb)
            s = ns.build_status(Path(tmp), rt)
            self.assertEqual(s["worker"]["liveness"], "fresh")
            self.assertEqual(s["stage1"]["state"], "prep_running")

    def test_old_heartbeat_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            hb = {"updated_at_utc": "2026-11-20T18:12:12+00:00",
                  "cycle": 83, "publish_authorized": False, "ok": True}
            rt = self._runtime(Path(tmp), heartbeat=hb)
            s = ns.build_status(Path(tmp), rt)
            self.assertEqual(s["worker"]["liveness"], "stale")
            self.assertEqual(s["stage1"]["state"], "prep_not_proven")

    def test_stage2_is_always_reported_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            from datetime import datetime, timezone
            hb = {"updated_at_utc": datetime.now(timezone.utc).isoformat(), "ok": True}
            rt = self._runtime(Path(tmp), heartbeat=hb)
            s = ns.build_status(Path(tmp), rt)
            self.assertEqual(s["stage2"]["state"], "blocked")
            self.assertEqual(s["stage2"]["uploads_performed"], 0)
            self.assertTrue(s["stage2"]["blocker"])

    def test_a_green_stage1_never_implies_stage2_open(self):
        from datetime import datetime, timezone
        with tempfile.TemporaryDirectory() as tmp:
            hb = {"updated_at_utc": datetime.now(timezone.utc).isoformat(), "ok": True}
            rt = self._runtime(Path(tmp), heartbeat=hb)
            s = ns.build_status(Path(tmp), rt)
            self.assertEqual(s["stage1"]["state"], "prep_running")
            self.assertEqual(s["stage2"]["state"], "blocked")

    def test_locks_are_reported_locked(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = self._runtime(Path(tmp), heartbeat=None)
            s = ns.build_status(Path(tmp), rt)
            self.assertIs(s["locks"]["wipe"], False)
            self.assertIs(s["locks"]["trading_finance_access"], False)
            self.assertEqual(s["locks"]["pem_in_kit"], 0)
            self.assertEqual(s["network_calls"], 0)

    def test_cli_writes_the_file(self):
        from datetime import datetime, timezone
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hb = {"updated_at_utc": datetime.now(timezone.utc).isoformat(), "ok": True}
            rt = self._runtime(root, heartbeat=hb)
            proc = subprocess.run([sys.executable, "-I", "-B", str(NIGHTLY_PY),
                                   "--kit-root", str(root), "--runtime", str(rt)],
                                  capture_output=True, text=True, timeout=90)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            out = rt / "nightly-status.json"
            self.assertTrue(out.is_file())
            doc = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(doc["schema"], ns.SCHEMA)

    def test_cli_never_reports_uploads(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt = self._runtime(root, heartbeat=None)
            proc = subprocess.run([sys.executable, "-I", "-B", str(NIGHTLY_PY),
                                   "--kit-root", str(root), "--runtime", str(rt)],
                                  capture_output=True, text=True, timeout=90)
            self.assertIn("uploads=0", proc.stdout)


if __name__ == "__main__":
    unittest.main()
