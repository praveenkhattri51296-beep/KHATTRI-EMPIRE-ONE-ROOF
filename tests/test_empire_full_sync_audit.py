"""The full sync audit must count from files, not from hope."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_full_sync_audit as a  # noqa: E402


class AuditTests(unittest.TestCase):
    def test_evaluate_returns_a_dict(self):
        self.assertIsInstance(a.evaluate(ROOT), dict)

    def test_evaluate_is_reproducible_apart_from_the_clock(self):
        def strip(doc):
            return {k: v for k, v in doc.items()
                    if not k.lower().endswith(("_at", "_utc", "timestamp"))}
        self.assertEqual(strip(a.evaluate(ROOT)), strip(a.evaluate(ROOT)))

    def test_load_on_a_missing_file_is_an_empty_dict(self):
        self.assertEqual(a._load(ROOT / "no-such.json"), {})

    def test_load_on_broken_json_raises_rather_than_passing(self):
        """Fail closed: a corrupt audit input must not read as an empty pass."""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{nope")
            with self.assertRaises(ValueError):
                a._load(bad)

    def test_load_returns_the_parsed_object(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.json"
            good.write_text('{"a": 1}')
            self.assertEqual(a._load(good), {"a": 1})

    def test_main_is_callable(self):
        self.assertTrue(callable(a.main))

    def test_root_is_the_repo(self):
        self.assertEqual(a.ROOT, ROOT)


if __name__ == "__main__":
    unittest.main()
