"""The master board must be built from real files and stay byte-stable."""
from __future__ import annotations

import hashlib
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import build_master_workboard as b  # noqa: E402


class HelperTests(unittest.TestCase):
    def test_load_parses_a_real_document(self):
        doc = b.load("config/agent-authority-matrix.json")
        self.assertIsInstance(doc, dict)

    def test_load_raises_on_a_missing_file(self):
        with self.assertRaises(OSError):
            b.load("nope/missing.json")

    def test_sha_is_64_hex(self):
        self.assertRegex(b.sha("README.md"), r"^[0-9a-f]{64}$")

    def test_sha_matches_hashlib(self):
        self.assertEqual(b.sha("README.md"),
                         hashlib.sha256((ROOT / "README.md").read_bytes()).hexdigest())

    def test_sha_raises_on_a_missing_file(self):
        with self.assertRaises(OSError):
            b.sha("nope/missing.json")


class BuildTests(unittest.TestCase):
    def test_the_builder_runs_clean(self):
        done = subprocess.run([sys.executable, "-B", "scripts/build_master_workboard.py"],
                              cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, (done.stderr or done.stdout)[-1500:])

    def test_it_is_idempotent(self):
        before = self._snapshot()
        subprocess.run([sys.executable, "-B", "scripts/build_master_workboard.py"],
                       cwd=ROOT, capture_output=True, text=True, timeout=300)
        after = self._snapshot()
        self.assertEqual(before, after, "a rebuild changed bytes that should be stable")

    def _snapshot(self):
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(ROOT.glob("**/*workboard*.json"))
                if ".git" not in p.parts and "kit-source-v11.23" not in p.parts}


if __name__ == "__main__":
    unittest.main()
