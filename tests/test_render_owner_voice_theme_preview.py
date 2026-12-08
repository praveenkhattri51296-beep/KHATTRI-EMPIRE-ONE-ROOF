"""The voice/theme preview renders three panels and validates every colour."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import render_owner_voice_theme_preview as r  # noqa: E402


class GeometryTests(unittest.TestCase):
    def test_the_canvas_holds_three_panels(self):
        needed = r.LEFT * 2 + r.PANEL_W * 3 + r.GAP * 2
        self.assertGreaterEqual(r.W, needed)

    def test_the_canvas_is_tall_enough(self):
        self.assertGreaterEqual(r.H, r.TOP + r.PANEL_H)

    def test_the_panel_is_portrait_enough_for_reels(self):
        self.assertGreater(r.PANEL_H, r.PANEL_W)


class ColourTests(unittest.TestCase):
    def test_a_hash_rgb_parses(self):
        self.assertEqual(r._rgb("#1a2b3c"), (26, 43, 60))

    def test_a_bare_rgb_parses(self):
        self.assertEqual(r._rgb("ff0000"), (255, 0, 0))

    def test_black_parses(self):
        self.assertEqual(r._rgb("#000000"), (0, 0, 0))

    def test_a_short_hex_is_refused(self):
        with self.assertRaises(ValueError):
            r._rgb("#12345")

    def test_an_empty_string_is_refused(self):
        with self.assertRaises(ValueError):
            r._rgb("")

    def test_non_hex_is_refused(self):
        with self.assertRaises(ValueError):
            r._rgb("zzzzzz")

    def test_a_named_colour_is_refused(self):
        with self.assertRaises(ValueError):
            r._rgb("red")


class BlendTests(unittest.TestCase):
    def test_zero_returns_the_first_colour(self):
        self.assertEqual(r._blend((0, 0, 0), (255, 255, 255), 0.0), (0, 0, 0))

    def test_one_returns_the_second_colour(self):
        self.assertEqual(r._blend((0, 0, 0), (255, 255, 255), 1.0), (255, 255, 255))

    def test_halfway_is_mid_grey(self):
        mid = r._blend((0, 0, 0), (200, 200, 200), 0.5)
        self.assertTrue(90 <= mid[0] <= 110)


class FontTests(unittest.TestCase):
    def test_every_face_resolves(self):
        for face in ("serif", "sans", "condensed", "mono"):
            with self.subTest(face=face):
                self.assertIsNotNone(r._font(20, face))

    def test_an_unknown_face_falls_back(self):
        self.assertIsNotNone(r._font(20, "no-such-face"))

    def test_every_face_list_is_non_empty(self):
        for face, files in r.FONT_FILES.items():
            with self.subTest(face=face):
                self.assertTrue(files)


class RenderTests(unittest.TestCase):
    def test_the_lock_file_exists(self):
        self.assertTrue(r.DEFAULT_LOCK.is_file())

    def test_render_writes_a_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "preview.png"
            result = r.render(r.DEFAULT_LOCK, out)
            self.assertTrue(out.is_file())
            self.assertGreater(out.stat().st_size, 10_000)
        self.assertIsInstance(result, dict)

    def test_the_output_never_lands_outside_the_given_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "p.png"
            r.render(r.DEFAULT_LOCK, out)
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["p.png"])

    def test_a_broken_lock_is_refused_rather_than_rendered_blank(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "lock.json"
            bad.write_text("{not json")
            with self.assertRaises(Exception):
                r.render(bad, Path(tmp) / "o.png")


if __name__ == "__main__":
    unittest.main()
