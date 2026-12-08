"""The creative battle must generate a real field and refuse a bad slug."""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import toonbaazi_battle as tb  # noqa: E402


class CliTests(unittest.TestCase):
    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = tb.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_an_unknown_slug_is_blocked_with_exit_2(self):
        code, _, err = self._run(["no-such-episode"])
        self.assertEqual(code, 2)
        self.assertIn("BLOCKED", err)

    def test_a_traversal_slug_is_blocked(self):
        code, _, err = self._run(["../../etc"])
        self.assertEqual(code, 2)
        self.assertIn("BLOCKED", err)

    def test_a_real_episode_generates_a_battle(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "battle.json"
            code, out, err = self._run(["tb-s01e01", "--count", "100",
                                        "--output", str(out_file)])
            self.assertEqual(code, 0, err)
            doc = json.loads(out_file.read_text())
        self.assertTrue(json.loads(out)["ok"])
        self.assertEqual(doc["generated"], 100)

    def test_the_shortlist_is_ten_and_diverse(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "battle.json"
            self._run(["tb-s01e01", "--count", "144", "--output", str(out_file)])
            doc = json.loads(out_file.read_text())
            self.assertEqual(len(doc["shortlist"]), 10)
            self.assertEqual(len({json.dumps(c, sort_keys=True) for c in doc["shortlist"]}), 10)

    def test_the_digest_is_a_sha256(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "battle.json"
            _, out, _ = self._run(["tb-s01e01", "--count", "100",
                                   "--output", str(out_file)])
            self.assertRegex(json.loads(out)["digest"], r"^[0-9a-f]{64}$")

    def test_a_small_count_is_rejected_or_clamped_honestly(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "battle.json"
            code, out, err = self._run(["tb-s01e01", "--count", "2",
                                        "--output", str(out_file)])
            # Either it refuses, or it reports exactly what it made. Never fakes.
            if code == 0:
                self.assertEqual(json.loads(out)["generated"], 2)
            else:
                self.assertIn("BLOCKED", err + out)


if __name__ == "__main__":
    unittest.main()
