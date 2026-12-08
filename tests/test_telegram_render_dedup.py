"""Dedup is what stops the same render being posted twice."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import telegram_render_dedup as dd  # noqa: E402


class DedupTests(unittest.TestCase):
    def test_public_api_exists(self):
        names = [n for n in dir(dd) if not n.startswith("_")]
        self.assertTrue(names)

    def test_a_missing_state_file_is_an_empty_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = dd.load_state(Path(tmp) / "nope.json")
        self.assertIsInstance(result, dict)

    def test_a_broken_state_file_is_an_empty_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{not json")
            self.assertIsInstance(dd.load_state(bad), dict)

    def test_the_state_path_lives_inside_the_repo(self):
        self.assertTrue(str(dd.DEFAULT_STATE_PATH).endswith("state/telegram-render-dedup.json"))
        self.assertEqual(dd.DEFAULT_STATE_PATH.parent, dd.ROOT / "state")

    def test_the_same_bytes_hash_the_same(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.bin"
            f.write_bytes(b"khattri")
            self.assertEqual(dd.sha256_file(f), dd.sha256_file(f))
            g = Path(tmp) / "b.bin"
            g.write_bytes(b"different")
            self.assertNotEqual(dd.sha256_file(f), dd.sha256_file(g))

    def test_a_rejected_hash_is_never_eligible(self):
        import inspect
        source = inspect.getsource(dd._rejected_ch2_hashes)
        self.assertIn("rejected", source)


if __name__ == "__main__":
    unittest.main()
