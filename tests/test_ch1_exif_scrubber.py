"""The scrubber is the privacy guard on every published still."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch1_exif_scrubber as x  # noqa: E402

# Smallest useful JPEG: SOI + APP1(EXIF stub) + EOI.
EXIF = (b"\xff\xd8"
        b"\xff\xe1\x00\x10Exif\x00\x00MM\x00*\x00\x00\x00\x08"
        b"\xff\xd9")
CLEAN = b"\xff\xd8\xff\xd9"


class CleanPathTests(unittest.TestCase):
    def test_quotes_are_stripped(self):
        self.assertEqual(x.clean_path_arg('"a.jpg"'), "a.jpg")
        self.assertEqual(x.clean_path_arg("'a.jpg'"), "a.jpg")

    def test_whitespace_is_trimmed(self):
        self.assertEqual(x.clean_path_arg("  a.jpg \n"), "a.jpg")

    def test_none_becomes_dot(self):
        self.assertEqual(x.clean_path_arg(None), ".")

    def test_empty_becomes_dot(self):
        self.assertEqual(x.clean_path_arg("   "), ".")


class PathProblemTests(unittest.TestCase):
    def test_a_quoted_path_is_flagged(self):
        self.assertEqual(x.path_problem('a"b.jpg'), "embedded_quote")

    def test_a_control_character_is_flagged(self):
        self.assertEqual(x.path_problem("a\x00b.jpg"), "control_character")

    def test_a_normal_path_is_fine(self):
        self.assertIsNone(x.path_problem("ch1/still-01.jpg"))


class ScrubTests(unittest.TestCase):
    def test_non_jpeg_is_refused(self):
        for blob in (b"", b"ab", b"\x89PNG\r\n\x1a\n", b"not an image"):
            with self.subTest(blob=blob[:8]):
                self.assertIsNone(x.scrub_jpeg(blob))

    def test_exif_segment_is_removed(self):
        out = x.scrub_jpeg(EXIF)
        self.assertIsNotNone(out)
        self.assertNotIn(b"Exif", out)
        self.assertTrue(out.startswith(b"\xff\xd8"))
        self.assertTrue(out.endswith(b"\xff\xd9"))

    def test_a_clean_jpeg_stays_clean(self):
        out = x.scrub_jpeg(CLEAN)
        self.assertEqual(out, CLEAN)

    def test_output_is_never_longer_than_input(self):
        out = x.scrub_jpeg(EXIF)
        self.assertLessEqual(len(out), len(EXIF))

    def test_sha_is_64_hex(self):
        digest = x._sha256(b"khattri")
        self.assertEqual(len(digest), 64)
        int(digest, 16)


if __name__ == "__main__":
    unittest.main()
