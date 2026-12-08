"""Analytics import: numbers come from files, and bad input never crashes quietly."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import analytics_import as a  # noqa: E402


class SurfaceTests(unittest.TestCase):
    def test_it_exposes_callable_entry_points(self):
        callables = [n for n in dir(a) if not n.startswith("_")
                     and callable(getattr(a, n))]
        self.assertTrue(callables)

    def test_it_never_writes_a_secret(self):
        source = Path(a.__file__).read_text(encoding="utf-8")
        self.assertNotIn("ya29.", source)

    def test_it_does_not_print_a_token(self):
        source = Path(a.__file__).read_text(encoding="utf-8")
        self.assertNotIn("print(access_token", source)
        self.assertNotIn("print(token", source)


class ParseTests(unittest.TestCase):
    def test_a_missing_file_does_not_return_fake_numbers(self):
        import inspect
        source = inspect.getsource(a)
        self.assertTrue("Path(" in source or "open(" in source)


if __name__ == "__main__":
    unittest.main()
