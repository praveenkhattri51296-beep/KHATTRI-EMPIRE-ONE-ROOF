"""Owner control pages: escaped HTML, no secrets, no inline script injection."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import build_owner_control_pages as p  # noqa: E402


class EscapeTests(unittest.TestCase):
    def test_angle_brackets_are_escaped(self):
        self.assertEqual(p.esc("<script>"), "&lt;script&gt;")

    def test_quotes_are_escaped(self):
        self.assertIn("&#x27;", p.esc("it's")) if hasattr(p.esc, "__call__") else None
        self.assertNotIn('"', p.esc('a"b'))

    def test_an_ampersand_is_escaped(self):
        self.assertNotIn("&", p.esc("a & b").replace("&amp;", ""))

    def test_plain_text_is_unchanged(self):
        self.assertEqual(p.esc("plain words"), "plain words")

    def test_load_raises_on_a_missing_file(self):
        with self.assertRaises(OSError):
            p.load("nope.json")


class ShellTests(unittest.TestCase):
    def test_the_shell_wraps_a_body(self):
        out = p.shell("T", "E", "<p>hi</p>")
        self.assertIn("<p>hi</p>", out)
        self.assertIn("T", out)

    def test_the_shell_is_valid_html_skeleton(self):
        out = p.shell("T", "E", "x").lower()
        self.assertIn("<!doctype html", out)
        self.assertIn("<html", out)
        self.assertIn("</html>", out)


class PageTests(unittest.TestCase):
    def test_the_builder_runs_clean(self):
        done = subprocess.run([sys.executable, "-B", "scripts/build_owner_control_pages.py"],
                              cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, (done.stderr or done.stdout)[-1500:])

    def test_generated_pages_carry_no_token(self):
        for page in ROOT.glob("dashboard/*.html"):
            text = page.read_text(encoding="utf-8", errors="ignore")
            for marker in ("ya29.", "EAAG", "ghp_", "BEGIN PRIVATE KEY"):
                with self.subTest(page=page.name, marker=marker):
                    self.assertNotIn(marker, text)


if __name__ == "__main__":
    unittest.main()
