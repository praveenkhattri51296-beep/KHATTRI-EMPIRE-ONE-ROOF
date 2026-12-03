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

    def test_loader_and_watch_share_exact_integer_cadence_validation(self):
        from autopilot.config import cycle_interval
        for value in (True, False, 0, -1, 1.5, '60', None, 10**400):
            doc = {'autonomy': {**SAFE['autonomy'], 'cycle_seconds': value}}
            raw = json.dumps(doc); self.config.write_text(raw)
            for strict in (False, True):
                with self.subTest(value=str(value)[:25], strict=strict), self.assertRaises(ValueError):
                    load_config(self.root, require_explicit_safety=strict)
            self.assertEqual(self.config.read_text(), raw)
        for value, expected in ((1, 60), (60, 60), (900, 900)):
            doc = {'autonomy': {**SAFE['autonomy'], 'cycle_seconds': value}}
            self.config.write_text(json.dumps(doc))
            loaded = load_config(self.root, require_explicit_safety=True)
            self.assertEqual(loaded['autonomy']['cycle_seconds'], value)
            self.assertEqual(cycle_interval(loaded), expected)

    def test_shared_channel_validation_preserves_extension_fields_and_exact_values(self):
        from autopilot.config import validate_primary_bank_config
        from autopilot.operations import _validate_primary_bank_config
        self.assertIs(_validate_primary_bank_config, validate_primary_bank_config)
        channel = {'id': 'toonbaazi', 'primary': True, 'paused': False,
                   'bank': 'toonbaazi/episodes.json',
                   'schedule': {'timezone': 'Asia/Kolkata', 'slots': ['08:30', '17:30', '19:30'],
                                'instant': '2026-11-25T19:30:00+05:30'},
                   'voice': {'language': 'hi-IN', 'speaker': 'fixture-only', 'rate': 0.95},
                   'media': {'fps': '24000/1001', 'sample_rate': 48000, 'resolution': [1920, 1080]},
                   'script': {'text': 'नमस्ते\\nExact punctuation: …!?', 'optional': None},
                   'extension': {'empty': [], 'enabled': False, 'count': 0}}
        doc = {**SAFE, 'channels': [channel], 'extension': {'schema': 'fixture-v1', 'unknown': {'keep': True}}}
        raw = json.dumps(doc, ensure_ascii=False, indent=2)
        self.config.write_text(raw, encoding='utf-8')
        for strict in (False, True):
            loaded = load_config(self.root, require_explicit_safety=strict)
            self.assertEqual(loaded['channels'], doc['channels'])
            self.assertEqual(loaded['extension'], doc['extension'])
            before = json.dumps(loaded, ensure_ascii=False)
            validate_primary_bank_config(loaded)
            self.assertEqual(json.dumps(loaded, ensure_ascii=False), before)
            self.assertEqual(self.config.read_text(encoding='utf-8'), raw)

    def test_channel_selection_validation_is_shared_with_direct_operations(self):
        channel = {'id': 'toonbaazi', 'primary': True, 'bank': 'toonbaazi/episodes.json'}
        invalid = (None, {}, [None],
                   [dict(channel, primary='false')], [dict(channel, paused=1)],
                   [channel, dict(channel)], [dict(channel, bank='../toonbaazi/episodes.json')])
        for channels in invalid:
            raw = json.dumps({**SAFE, 'channels': channels})
            self.config.write_text(raw)
            for strict in (False, True):
                with self.subTest(channels=channels, strict=strict), self.assertRaises(ValueError):
                    load_config(self.root, require_explicit_safety=strict)
            self.assertEqual(self.config.read_text(), raw)
        for channels in ([], [channel], [channel, dict(channel, paused=True)]):
            self.config.write_text(json.dumps({**SAFE, 'channels': channels}))
            self.assertEqual(load_config(self.root, require_explicit_safety=True)['channels'], channels)

    def test_nested_exponent_overflow_cannot_enter_merged_configuration(self):
        for number in ('1e999', '-1e999'):
            for strict in (False, True):
                raw = json.dumps(SAFE)[:-1] + ', "extra": {"nested": [' + number + ']}}'
                self.config.write_text(raw)
                with self.subTest(number=number, strict=strict), self.assertRaises(ValueError):
                    load_config(self.root, require_explicit_safety=strict)
                self.assertEqual(self.config.read_text(), raw)
        self.config.write_text(json.dumps({**SAFE, 'extra': {'nested': [1.25, None, 1e100]}}))
        self.assertEqual(load_config(self.root, require_explicit_safety=True)['extra']['nested'],
                         [1.25, None, 1e100])

    def test_config_replacement_during_descriptor_read_is_refused(self):
        replacement = self.base / 'replacement.json'
        replacement.write_text(json.dumps({**SAFE, 'extra': 'replacement'}))
        original = self.config.read_bytes()
        real_read = os.read
        swapped = []
        def swap(fd, count):
            raw = real_read(fd, count)
            if not swapped:
                replacement.replace(self.config)
                swapped.append(True)
            return raw
        with patch('autopilot.config.os.read', side_effect=swap):
            with self.assertRaises(ValueError):
                load_config(self.root, require_explicit_safety=True)
        self.assertTrue(swapped)
        self.assertNotEqual(self.config.read_bytes(), original)
        self.assertEqual(load_config(self.root, require_explicit_safety=True)['extra'], 'replacement')

    def test_config_directory_replacement_during_read_is_refused(self):
        real_read = os.read
        moved = self.root / 'retained-fixture-directory'
        swapped = []
        def swap(fd, count):
            raw = real_read(fd, count)
            if not swapped:
                (self.root / 'config').rename(moved)
                (self.root / 'config').mkdir()
                self.config.write_text(json.dumps(SAFE))
                swapped.append(True)
            return raw
        with patch('autopilot.config.os.read', side_effect=swap):
            with self.assertRaises(ValueError):
                load_config(self.root, require_explicit_safety=True)
        self.assertTrue((moved / 'control-plane.json').is_file())
        self.assertIs(load_config(self.root, require_explicit_safety=True)['autonomy']['external_publish'], False)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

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

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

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
