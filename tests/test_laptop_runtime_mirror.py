"""Tests for kit-build/laptop_runtime_mirror.py (v2, auto-detect).

Guards what the Owner was promised tonight:
  1. It copies heartbeat.json / khattri_v11_ledger.jsonl and nothing else.
  2. It never copies a secret and never deletes anything.
  3. It refuses a destination that is not a Drive sync root, unless told otherwise.
  4. It auto-detects a Drive sync root instead of demanding a hard-coded G:\\.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "kit-build" / "laptop_runtime_mirror.py"
sys.path.insert(0, str(ROOT / "kit-build"))

import laptop_runtime_mirror as m  # noqa: E402


def _write(path: Path, data: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding="utf-8")
    return path


class MirrorableSetTests(unittest.TestCase):
    def test_only_heartbeat_and_ledger_are_mirrorable(self):
        self.assertEqual(sorted(m.MIRRORABLE), ["heartbeat.json", "khattri_v11_ledger.jsonl"])

    def test_canonical_folder_id_is_pinned(self):
        self.assertEqual(m.CANONICAL_DRIVE_FOLDER_ID, "1uHhr6rudqBtoHv7LlWy46UWLcED37s1F")

    def test_secret_names_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("token.local.json", "token.json", "client_secret.json",
                         "owner-priv.pem", "owner-pub.pem"):
                p = _write(Path(tmp) / name, "x")
                self.assertEqual(m._refuse_reason(p), "forbidden_secret_name", name)

    def test_secret_suffixes_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(m._refuse_reason(_write(Path(tmp) / "a.pem", "x")),
                             "forbidden_secret_suffix")

    def test_unauthorized_third_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(m._refuse_reason(_write(Path(tmp) / "notes.txt", "x")),
                             "not_in_mirrorable_set")

    def test_heartbeat_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(m._refuse_reason(_write(Path(tmp) / "heartbeat.json", "{}")))


class DetectionTests(unittest.TestCase):
    def test_candidates_are_deduplicated(self):
        cands = m.candidate_roots()
        keys = [str(c).casefold() for c in cands]
        self.assertEqual(len(keys), len(set(keys)))

    def test_my_drive_path_is_recognised_as_sync_root(self):
        self.assertTrue(m._looks_like_drive_root(Path("G:/My Drive/KHATTRI-LIVE")))
        self.assertTrue(m._looks_like_drive_root(Path("/tmp/My Drive/x")))
        self.assertFalse(m._looks_like_drive_root(Path("/tmp/random/x")))

    def test_detect_returns_none_reason_when_nothing_matches(self):
        # Sandbox has no Windows drives, so detection must fail honestly, not guess.
        detected, reason = m.detect_dest()
        if detected is None:
            self.assertEqual(reason, "no_drive_sync_root_found")
        else:  # pragma: no cover - only if a real My Drive exists
            self.assertTrue(detected.is_dir())


class MirrorOnceTests(unittest.TestCase):
    def _build(self, tmp: Path) -> tuple[Path, Path]:
        src = tmp / "D_kit" / "runtime"
        _write(src / "heartbeat.json", json.dumps({"cycle": 84}))
        _write(src / "khattri_v11_ledger.jsonl", '{"a":1}\n')
        return src, tmp / "My Drive" / "KHATTRI-LIVE"

    def test_copies_both_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dest = self._build(Path(tmp))
            rc, notes = m.mirror_once(src, dest)
            self.assertEqual(rc, 0, notes)
            self.assertTrue((dest / "heartbeat.json").is_file())
            self.assertTrue((dest / "khattri_v11_ledger.jsonl").is_file())

    def test_writes_a_status_file_for_the_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dest = self._build(Path(tmp))
            m.mirror_once(src, dest)
            status = json.loads((dest / m.STATUS_NAME).read_text(encoding="utf-8"))
            self.assertEqual(status["schema"], m.SCHEMA)
            self.assertEqual(status["copied"], 2)
            self.assertEqual(status["deleted"], 0)
            self.assertEqual(status["secrets_copied"], 0)
            self.assertEqual(status["network_calls"], 0)
            self.assertIs(status["publish_authorized"], False)

    def test_second_run_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dest = self._build(Path(tmp))
            m.mirror_once(src, dest)
            rc, notes = m.mirror_once(src, dest)
            self.assertEqual(rc, 0)
            self.assertTrue(any("MIRROR_UNCHANGED" in n for n in notes), notes)
            self.assertFalse(any("MIRROR_COPIED" in n for n in notes), notes)

    def test_changed_source_is_recopied(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dest = self._build(Path(tmp))
            m.mirror_once(src, dest)
            _write(src / "heartbeat.json", json.dumps({"cycle": 85}))
            m.mirror_once(src, dest)
            self.assertIn("85", (dest / "heartbeat.json").read_text(encoding="utf-8"))

    def test_source_files_never_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dest = self._build(Path(tmp))
            m.mirror_once(src, dest)
            self.assertTrue((src / "heartbeat.json").is_file())
            self.assertTrue((src / "khattri_v11_ledger.jsonl").is_file())

    def test_secrets_never_reach_the_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dest = self._build(Path(tmp))
            _write(src / "token.local.json", '{"secret":1}')
            _write(src / "owner-priv.pem", "PRIVATE")
            m.mirror_once(src, dest)
            names = sorted(p.name for p in dest.iterdir() if p.is_file())
            self.assertNotIn("token.local.json", names)
            self.assertNotIn("owner-priv.pem", names)

    def test_refuses_non_sync_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, _ = self._build(Path(tmp))
            plain = Path(tmp) / "random_folder"
            rc, notes = m.mirror_once(src, plain)
            self.assertEqual(rc, 1)
            self.assertTrue(any("dest_is_not_a_drive_sync_root" in n for n in notes), notes)

    def test_allow_any_dest_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, _ = self._build(Path(tmp))
            plain = Path(tmp) / "random_folder"
            rc, notes = m.mirror_once(src, plain, allow_any_dest=True)
            self.assertEqual(rc, 0, notes)

    def test_missing_source_dir_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, notes = m.mirror_once(Path(tmp) / "nope", Path(tmp) / "My Drive")
            self.assertEqual(rc, 1)
            self.assertTrue(any("source_dir_missing" in n for n in notes), notes)

    def test_empty_source_returns_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "runtime"
            src.mkdir(parents=True)
            rc, _ = m.mirror_once(src, Path(tmp) / "My Drive" / "x")
            self.assertEqual(rc, 2)


class CliTests(unittest.TestCase):
    def test_detect_only_cli_runs_and_is_honest(self):
        proc = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--detect-only"],
                              capture_output=True, text=True, timeout=60)
        self.assertIn(proc.returncode, (0, 1))
        self.assertTrue("MIRROR_DETECTED" in proc.stdout
                        or "MIRROR_DETECT_FAILED" in proc.stdout, proc.stdout)

    def test_cli_without_dest_and_without_detection_is_refused(self):
        proc = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--once"],
                              capture_output=True, text=True, timeout=60)
        # Either it found a real sync root (0/2) or it refused (1). Never a crash.
        self.assertIn(proc.returncode, (0, 1, 2), proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_cli_declares_zero_network_and_zero_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "runtime"
            _write(src / "heartbeat.json", "{}")
            dest = Path(tmp) / "My Drive" / "live"
            proc = subprocess.run(
                [sys.executable, "-I", "-B", str(SCRIPT), "--once",
                 "--source-dir", str(src), "--dest-dir", str(dest)],
                capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("deleted=0", proc.stdout)
            self.assertIn("secrets_copied=0", proc.stdout)
            self.assertIn("network_calls=0", proc.stdout)


if __name__ == "__main__":
    unittest.main()
