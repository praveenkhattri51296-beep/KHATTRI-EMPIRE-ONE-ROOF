"""Owner approval CLI: only four pillars, and verify is the only safe verb."""
from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import pillar_owner_approval_cli as cli  # noqa: E402


class ParserTests(unittest.TestCase):
    def test_the_three_verbs_exist(self):
        parser = cli._parser()
        for verb in ("prepare", "assemble", "verify"):
            with self.subTest(verb=verb):
                ns = parser.parse_args([verb, *self._required(verb)])
                self.assertEqual(ns.command, verb)

    def _required(self, verb):
        common = ["--pillar", "CH2", "--target-id", "t1",
                  "--artifact-sha256", "a" * 64, "--contract-sha256", "b" * 64]
        if verb == "prepare":
            return common + ["--trusted-fingerprint-sha256", "c" * 64]
        if verb == "assemble":
            return ["--payload-file", "p.json", "--signature-file", "s.bin"]
        return common + ["--approval-file", "a.json",
                         "--trusted-public-key-der", "k.der",
                         "--trusted-fingerprint-sha256", "c" * 64,
                         "--nonce-directory", "/tmp/nonces"]

    def test_a_fifth_pillar_is_not_a_choice(self):
        parser = cli._parser()
        for bad in ("CH1", "TRADING", "TRADE", "TELEGRAM"):
            with self.subTest(pillar=bad):
                with self.assertRaises(SystemExit):
                    parser.parse_args(["prepare", "--pillar", bad, "--target-id", "t",
                                       "--artifact-sha256", "a" * 64,
                                       "--contract-sha256", "b" * 64,
                                       "--trusted-fingerprint-sha256", "c" * 64])

    def test_every_pillar_is_required(self):
        parser = cli._parser()
        for pillar in ("CH2", "FACEBOOK", "INSTAGRAM", "CH3"):
            with self.subTest(pillar=pillar):
                ns = parser.parse_args(["prepare", "--pillar", pillar,
                                        "--target-id", "t",
                                        "--artifact-sha256", "a" * 64,
                                        "--contract-sha256", "b" * 64,
                                        "--trusted-fingerprint-sha256", "c" * 64])
                self.assertEqual(ns.pillar, pillar)

    def test_the_default_lifetime_is_three_minutes(self):
        parser = cli._parser()
        ns = parser.parse_args(["prepare", "--pillar", "CH2", "--target-id", "t",
                                "--artifact-sha256", "a" * 64,
                                "--contract-sha256", "b" * 64,
                                "--trusted-fingerprint-sha256", "c" * 64])
        self.assertEqual(ns.lifetime_seconds, 180)

    def test_the_description_says_offline(self):
        self.assertIn("offline", cli._parser().description.lower())

    def test_verify_requires_a_nonce_directory(self):
        parser = cli._parser()
        with self.assertRaises(SystemExit):
            parser.parse_args(["verify", "--pillar", "CH2", "--target-id", "t",
                               "--artifact-sha256", "a" * 64,
                               "--contract-sha256", "b" * 64,
                               "--approval-file", "a.json",
                               "--trusted-public-key-der", "k.der",
                               "--trusted-fingerprint-sha256", "c" * 64])


class ReportingTests(unittest.TestCase):
    def test_report_prints_json(self):
        import json
        out = io.StringIO()
        with redirect_stdout(out):
            cli._report({"ok": True, "note": "x"})
        self.assertTrue(json.loads(out.getvalue())["ok"])

    def test_main_returns_an_int(self):
        code = cli.main(["prepare", "--pillar", "CH2", "--target-id", "t",
                         "--artifact-sha256", "a" * 64,
                         "--contract-sha256", "b" * 64,
                         "--trusted-fingerprint-sha256", "c" * 64])
        self.assertIsInstance(code, int)


if __name__ == "__main__":
    unittest.main()
