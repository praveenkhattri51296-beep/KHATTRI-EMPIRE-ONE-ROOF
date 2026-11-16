"""Synthetic checks for bounded, link-safe controller configuration reads."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from autopilot.config import load_config
from autopilot.controller import Controller
from autopilot.safety import CycleBlocked
from main import cli


SAFE = {"autonomy": {"safe_actions": True, "external_publish": False, "destructive_actions": False}}


@unittest.skipUnless(sys.platform.startswith("linux"), "safe configuration reader is Linux-only")
class ConfigSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "root"
        (self.root / "config").mkdir(parents=True)
        self.config = self.root / "config/control-plane.json"
        self.config.write_text(json.dumps(SAFE), encoding="utf-8")
        env = patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""})
        env.start()
        self.addCleanup(env.stop)

    def test_valid_configuration_and_missing_defaults(self):
        self.assertIs(load_config(self.root, require_explicit_safety=True)["autonomy"]["external_publish"], False)
        self.config.unlink()
        self.assertIs(load_config(self.root)["autonomy"]["external_publish"], False)
        with self.assertRaises(FileNotFoundError):
            load_config(self.root, require_explicit_safety=True)

    def test_leaf_and_parent_symlinks_fail_without_reading_targets(self):
        target = self.base / "outside.json"
        target.write_bytes(b"synthetic-private-content")
        self.config.unlink()
        self.config.symlink_to(target)
        with patch("autopilot.config.os.read") as read:
            with self.assertRaises(OSError):
                load_config(self.root)
            read.assert_not_called()
        self.config.unlink()
        (self.root / "config").rmdir()
        outside = self.base / "outside-dir"
        outside.mkdir()
        (outside / "control-plane.json").write_text(json.dumps(SAFE))
        (self.root / "config").symlink_to(outside, target_is_directory=True)
        with patch("autopilot.config.os.read") as read:
            with self.assertRaises(OSError):
                load_config(self.root)
            read.assert_not_called()
        self.assertEqual(target.read_bytes(), b"synthetic-private-content")

    def test_hardlink_group_writable_and_fifo_fail_before_read(self):
        os.link(self.config, self.base / "config-link.json")
        with patch("autopilot.config.os.read") as read:
            with self.assertRaises(ValueError):
                load_config(self.root)
            read.assert_not_called()
        (self.base / "config-link.json").unlink()
        self.config.chmod(0o664)
        with patch("autopilot.config.os.read") as read:
            with self.assertRaises(ValueError):
                load_config(self.root)
            read.assert_not_called()
        self.config.unlink()
        os.mkfifo(self.config)
        with patch("autopilot.config.os.read") as read:
            with self.assertRaises(ValueError):
                load_config(self.root)
            read.assert_not_called()

    def test_writable_config_directory_and_root_fail_closed(self):
        (self.root / "config").chmod(0o775)
        with self.assertRaises(ValueError):
            load_config(self.root)
        (self.root / "config").chmod(0o755)
        self.root.chmod(0o777)
        with self.assertRaises(ValueError):
            load_config(self.root)

    def test_oversize_config_fails_before_read(self):
        with self.config.open("wb") as file:
            file.truncate(256_001)
        with patch("autopilot.config.os.read") as read:
            with self.assertRaises(ValueError):
                load_config(self.root)
            read.assert_not_called()

    def test_duplicate_fields_and_nonfinite_numbers_are_rejected(self):
        for raw in ('{"autonomy": {}, "autonomy": {}}', '{"value": NaN}', '{"value": Infinity}'):
            with self.subTest(raw=raw):
                self.config.write_text(raw)
                with self.assertRaises(ValueError):
                    load_config(self.root)

    def test_configuration_changed_during_read_is_rejected(self):
        real_read = os.read
        changed = False
        def read_then_modify(fd, size):
            nonlocal changed
            data = real_read(fd, size)
            if data and not changed:
                changed = True
                with self.config.open("ab") as file:
                    file.write(b" ")
            return data
        with patch("autopilot.config.os.read", side_effect=read_then_modify):
            with self.assertRaises(ValueError):
                load_config(self.root)
        self.assertTrue(changed)

    def test_replacing_config_after_controller_creation_blocks_before_state(self):
        controller = Controller(self.root)
        target = self.base / "outside.json"
        target.write_text(json.dumps(SAFE))
        self.config.unlink()
        self.config.symlink_to(target)
        with patch.object(controller, "_run_once") as action:
            with self.assertRaises(CycleBlocked):
                controller.run_once()
            action.assert_not_called()
        self.assertFalse((self.root / "state").exists())

    def test_cli_blocks_unsafe_config_without_echoing_path(self):
        self.config.unlink()
        self.config.symlink_to(self.base / "sensitive-name.json")
        with patch("main.ROOT", self.root), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli(["run"]), 2)
        result = json.loads(output.getvalue())
        self.assertEqual(result["status"], "blocked")
        self.assertFalse(result["actions_started"])
        self.assertNotIn("sensitive-name", output.getvalue())
        self.assertFalse((self.root / "state").exists())

    def test_unsupported_config_reader_fails_closed(self):
        with patch("autopilot.config.sys.platform", "win32"), \
             patch("autopilot.config.os.open") as opened:
            with self.assertRaises(ValueError):
                load_config(self.root)
            opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()
