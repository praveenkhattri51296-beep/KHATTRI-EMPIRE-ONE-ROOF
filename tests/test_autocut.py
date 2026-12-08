"""Autocut must never use a shell and must never overwrite its source."""
from __future__ import annotations

import argparse
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import autocut as ac  # noqa: E402


class MarginTests(unittest.TestCase):
    def test_a_normal_margin_is_accepted(self):
        self.assertEqual(ac._safe_margin("0.12"), 0.12)

    def test_zero_is_allowed(self):
        self.assertEqual(ac._safe_margin(0), 0.0)

    def test_ten_is_allowed(self):
        self.assertEqual(ac._safe_margin(10), 10.0)

    def test_above_ten_is_rejected(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            ac._safe_margin(10.1)

    def test_negative_is_rejected(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            ac._safe_margin(-0.1)

    def test_nan_is_rejected(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            ac._safe_margin(float("nan"))

    def test_infinity_is_rejected(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            ac._safe_margin(float("inf"))

    def test_garbage_is_rejected(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            ac._safe_margin("soon")


class ShellSafetyTests(unittest.TestCase):
    def test_auto_editor_is_called_without_a_shell(self):
        with mock.patch.object(ac.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            code, _ = ac.run_autocut("in.mp4", "out.mp4", 0.12)
        self.assertEqual(code, 0)
        _, kwargs = run.call_args
        self.assertFalse(kwargs.get("shell", False), "shell=True is an injection risk")
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[0], "auto-editor")
        self.assertIn("--no-open", cmd)

    def test_the_margin_is_formatted_with_a_unit(self):
        with mock.patch.object(ac.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            ac.run_autocut("i.mp4", "o.mp4", 0.25)
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[cmd.index("--margin") + 1], "0.25s")

    def test_a_shell_metacharacter_stays_a_literal_argument(self):
        with mock.patch.object(ac.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            ac.run_autocut("a; rm -rf /.mp4", "o.mp4", 0.1)
        cmd = run.call_args[0][0]
        self.assertIn("a; rm -rf /.mp4", cmd)

    def test_it_never_overwrites_in_place(self):
        with mock.patch.object(ac.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            ac.run_autocut("same.mp4", "same.mp4", 0.1)
        cmd = run.call_args[0][0]
        self.assertIn("--output", cmd)


class DurationTests(unittest.TestCase):
    def test_an_unreadable_file_reports_zero(self):
        with mock.patch.object(ac.subprocess, "run") as run:
            run.return_value = mock.Mock(stderr="no duration here")
            self.assertEqual(ac.duration("x.mp4"), 0.0)

    def test_a_real_duration_line_parses(self):
        fake = mock.Mock(stderr="  Duration: 00:07:31.42, start: 0.0, bitrate: 1")
        # duration() shells out to ffmpeg and then reads .stderr off the result.
        with mock.patch.object(ac.subprocess, "run", return_value=fake):
            self.assertAlmostEqual(ac.duration("x.mp4"), 451.42, places=2)


if __name__ == "__main__":
    unittest.main()
