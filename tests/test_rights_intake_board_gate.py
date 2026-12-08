"""Rights evidence must be hash-bound; a changed board must not match."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import rights_intake_board_gate as g  # noqa: E402


class HashTests(unittest.TestCase):
    def test_sha_changes_when_the_bytes_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.json"
            f.write_text('{"a": 1}')
            first = g.sha(f)
            f.write_text('{"a": 2}')
            self.assertNotEqual(first, g.sha(f))

    def test_sha_is_64_hex(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.json"
            f.write_text("{}")
            digest = g.sha(f)
        self.assertEqual(len(digest), 64)
        int(digest, 16)

    def test_sha_is_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.json"
            f.write_text("{}")
            self.assertEqual(g.sha(f), g.sha(f))

    def test_load_returns_the_parsed_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.json"
            f.write_text('{"rights": []}')
            self.assertEqual(g.load(f), {"rights": []})

    def test_load_on_broken_json_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.json"
            f.write_text("{broken")
            with self.assertRaises(ValueError):
                g.load(f)

    def test_main_exists_and_is_callable(self):
        self.assertTrue(callable(g.main))


if __name__ == "__main__":
    unittest.main()
