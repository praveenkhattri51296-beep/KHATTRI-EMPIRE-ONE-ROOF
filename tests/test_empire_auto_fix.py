"""The auto-fixer must only fix what is safe, and refuse everything else."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_auto_fix as af  # noqa: E402


class AutoFixTests(unittest.TestCase):
    def test_runs_and_reports_its_boundaries(self):
        done = subprocess.run([sys.executable, "-B", "scripts/empire_auto_fix.py"],
                              cwd=ROOT, capture_output=True, text=True, timeout=180)
        self.assertEqual(done.returncode, 0)
        report = json.loads(done.stdout)
        self.assertEqual(report["schema"], "EMPIRE_AUTO_FIX_V1")
        for flag in ("never_touches_credentials", "never_touches_publish_flag",
                     "never_touches_workflows", "never_deletes_tracked_content"):
            self.assertIs(report["boundaries"][flag], True, flag)

    def test_it_removes_bytecode_inside_a_temp_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp)
            cache = fake_root / "pkg" / "__pycache__"
            cache.mkdir(parents=True)
            (cache / "x.cpython-311.pyc").write_bytes(b"junk")
            with mock.patch.object(af, "ROOT", fake_root):
                removed = af.clear_bytecode()
            self.assertTrue(removed)
            self.assertFalse(cache.exists())

    def test_protected_paths_are_in_the_forbidden_list(self):
        for bad in ("config/toonbaazi-channel-lock.json",
                    "config/canon-execution-lock.json",
                    ".github/workflows/control-plane.yml"):
            self.assertTrue(any(bad.startswith(prefix) for prefix in af.FORBIDDEN), bad)

    def test_it_does_not_touch_the_owner_flag(self):
        flag = ROOT / "config" / "toonbaazi-channel-lock.json"
        before = flag.read_bytes()
        af.main()
        self.assertEqual(before, flag.read_bytes())

    def test_it_does_not_delete_tracked_files(self):
        tracked = subprocess.run(["git", "ls-files"], cwd=ROOT,
                                 capture_output=True, text=True).stdout.split()
        af.main()
        for rel in tracked[:50]:
            self.assertTrue((ROOT / rel).exists(), rel)


if __name__ == "__main__":
    unittest.main()
