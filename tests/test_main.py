import unittest

from main import validate_slug


class ValidateSlugTests(unittest.TestCase):
    def test_accepts_expected_slug(self):
        self.assertEqual(
            validate_slug("toonbaazi-shaadi-plate"),
            "toonbaazi-shaadi-plate",
        )

    def test_accepts_single_character(self):
        self.assertEqual(validate_slug("a"), "a")

    def test_rejects_shell_metacharacters(self):
        for slug in ("x; echo unsafe", "$(id)", "a/b", "hello world", "UPPERCASE"):
            with self.subTest(slug=slug), self.assertRaises(ValueError):
                validate_slug(slug)

    def test_rejects_bad_edges_and_too_long(self):
        for slug in ("-start", "end_", "", "a" * 81):
            with self.subTest(slug=slug), self.assertRaises(ValueError):
                validate_slug(slug)


if __name__ == "__main__":
    unittest.main()
