import copy
import hashlib
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import ch1_continuity as ch1

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)


def dropbox_hash(data):
    outer = hashlib.sha256()
    for offset in range(0, len(data), ch1.BLOCK_BYTES):
        outer.update(hashlib.sha256(data[offset:offset + ch1.BLOCK_BYTES]).digest())
    return outer.hexdigest()


def json_bytes(value):
    return json.dumps(value).encode("utf-8")


def fixture_assets(directory):
    assets = {}
    for index, key in enumerate(ch1.ASSET_KEYS):
        data = (f"fixture {key} {index}").encode()
        name = key + ".bin"
        (directory / name).write_bytes(data)
        assets[key] = {"key": key, "name": name, "bytes": len(data),
                       "sha256": hashlib.sha256(data).hexdigest(),
                       "dropbox_content_hash": dropbox_hash(data)}
    return assets


@unittest.skipUnless(ch1.HAS_SAFE_DIR_FD and os.name == "posix", "secure dir-fd reads required")
class SelectionPinTests(unittest.TestCase):
    def test_baseline_has_the_six_owner_selected_pairs(self):
        pins = ch1.load_pins()
        expected = {
            "A_video": "f64814843b65e560ade481db3b00d1f9688c3cf2db91f94dd3176cb4c94f0641",
            "A_voice": "0751f5016061732f614945352b4e3d52c658581b20707cf3a601256c995a17c9",
            "B_video": "e1d618a748ac32fcd545b5a2f925e49340bf2519cfef8e617a2d5e6ccdfa7bd3",
            "B_voice": "5220247f70716f7168779cfc0aed5d6811901b26944d441839a99d2b7e2260ab",
            "C_video": "a49e12dea5b5a09a67b365cee0cd3fbe554c3e72229d01fed353ceb18403b3e2",
            "C_voice": "d47e8ca7a6c368bb50ab8f1ebc729675da68e9fa63d51f50dc1db9c71007f572",
        }
        self.assertEqual({key: pins[key]["sha256"] for key in ch1.ASSET_KEYS}, expected)
        self.assertEqual(pins["B_video"]["bytes"], 4534550)  # spans two Dropbox blocks

    def test_changed_baseline_is_rejected_before_use(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "config").mkdir()
            raw = (ROOT / "config/ch1-selected-assets.json").read_bytes()
            (root / "config/ch1-selected-assets.json").write_bytes(raw + b" ")
            with self.assertRaises(ch1.UnsafeInput):
                ch1.load_pins(root)
            event = ch1.probe(root, root=root, now=NOW)
            self.assertEqual((event["pins"], event["status"]), ("BLOCKED", "BLOCKED"))
            self.assertTrue(all(value == "UNAVAILABLE" for value in event["assets"].values()))

    def test_symlinked_baseline_and_parent_are_not_followed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "config").mkdir()
            (root / "config/ch1-selected-assets.json").symlink_to(ROOT / "config/ch1-selected-assets.json")
            with self.assertRaises((ch1.UnsafeInput, OSError)):
                ch1.load_pins(root)
            link_root = root / "linked-root"
            link_root.symlink_to(ROOT, target_is_directory=True)
            with self.assertRaises((ch1.UnsafeInput, OSError)):
                ch1.load_pins(link_root)

    def test_json_duplicate_and_nonfinite_values_are_rejected(self):
        for raw in (b'{"a": 1, "a": 2}', b'{"a": NaN}', b'{"a": Infinity}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                ch1._parse_json(raw)


@unittest.skipUnless(ch1.HAS_SAFE_DIR_FD and os.name == "posix", "secure dir-fd reads required")
class LocalIntegrityTests(unittest.TestCase):
    def test_dropbox_hash_empty_single_and_multiple_blocks(self):
        for data in (b"", b"one block", b"a" * ch1.BLOCK_BYTES,
                     b"b" * ch1.BLOCK_BYTES + b"last block"):
            with self.subTest(size=len(data)), tempfile.TemporaryFile() as f:
                f.write(data)
                f.flush()
                f.seek(0)
                raw, dropbox, length = ch1._asset_hashes(f.fileno(), len(data))
                self.assertEqual(raw, hashlib.sha256(data).hexdigest())
                self.assertEqual(dropbox, dropbox_hash(data))
                self.assertEqual(length, len(data))

    def test_short_reads_still_respect_four_mebibyte_block_boundaries(self):
        data = b"q" * (ch1.BLOCK_BYTES + 113)
        with tempfile.TemporaryFile() as f:
            f.write(data)
            f.flush()
            f.seek(0)
            real_read = os.read
            with patch.object(ch1.os, "read", side_effect=lambda fd, n: real_read(fd, min(n, 100_003))):
                raw, dropbox, length = ch1._asset_hashes(f.fileno(), len(data))
        self.assertEqual((raw, dropbox, length), (hashlib.sha256(data).hexdigest(), dropbox_hash(data), len(data)))

    def test_match_missing_same_size_drift_and_size_drift(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            pins = fixture_assets(directory)
            parent = ch1._open_directory(directory)
            try:
                asset = pins["A_video"]
                path = directory / asset["name"]
                original = path.read_bytes()
                self.assertEqual(ch1._check_asset(parent, asset), "MATCH")
                path.write_bytes(b"x" * len(original))
                self.assertEqual(ch1._check_asset(parent, asset), "DRIFT")
                path.write_bytes(original + b"x")
                self.assertEqual(ch1._check_asset(parent, asset), "DRIFT")
                path.unlink()
                self.assertEqual(ch1._check_asset(parent, asset), "MISSING")
            finally:
                os.close(parent)

    def test_symlink_and_fifo_are_unsafe_and_never_read(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            pins = fixture_assets(directory)
            asset = pins["A_video"]
            path = directory / asset["name"]
            outside = directory / "not-an-asset"
            outside.write_bytes(b"do not read")
            path.unlink()
            path.symlink_to(outside)
            parent = ch1._open_directory(directory)
            try:
                self.assertEqual(ch1._check_asset(parent, asset), "UNSAFE")
                path.unlink()
                os.mkfifo(path)
                self.assertEqual(ch1._check_asset(parent, asset), "UNSAFE")
            finally:
                os.close(parent)

    def test_replacement_during_read_is_not_reported_as_match(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            pins = fixture_assets(directory)
            asset = pins["A_video"]
            path = directory / asset["name"]
            replacement = directory / "replacement"
            replacement.write_bytes(path.read_bytes())
            parent = ch1._open_directory(directory)
            original_hashes = ch1._asset_hashes

            def replace_after_read(fd, size):
                result = original_hashes(fd, size)
                os.replace(replacement, path)
                return result

            try:
                with patch.object(ch1, "_asset_hashes", side_effect=replace_after_read):
                    self.assertEqual(ch1._check_asset(parent, asset), "UNSAFE")
            finally:
                os.close(parent)

    def test_probe_checks_only_six_pinned_names_and_never_writes(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            pins = fixture_assets(directory)
            unrelated = directory / "unrelated-private-file"
            unrelated.write_bytes(b"not needed")
            before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in directory.iterdir()}
            real_open = os.open
            opened = []

            def record_open(path, *args, **kwargs):
                opened.append(path)
                return real_open(path, *args, **kwargs)

            with patch.object(ch1, "load_pins", return_value=pins), patch.object(ch1.os, "open", side_effect=record_open):
                event = ch1.probe(directory, now=NOW)
            after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in directory.iterdir()}
        self.assertEqual(event["status"], "MATCH")
        self.assertEqual(event["scope"], ch1.SCOPE)
        self.assertEqual(event["assets"], {key: "MATCH" for key in ch1.ASSET_KEYS})
        self.assertNotIn("unrelated-private-file", opened)
        self.assertEqual(before, after)

    def test_missing_and_linked_directories_are_attention_not_cloud_absence(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            pins = fixture_assets(directory)
            linked = directory.parent / (directory.name + "-link")
            linked.symlink_to(directory, target_is_directory=True)
            try:
                with patch.object(ch1, "load_pins", return_value=pins):
                    for path in (directory / "missing", linked):
                        event = ch1.probe(path, now=NOW)
                        self.assertEqual(event["status"], "ATTENTION")
                        self.assertNotIn("MATCH", event["assets"].values())
            finally:
                linked.unlink()

    def test_unsupported_safe_read_platform_is_fail_closed(self):
        with patch.object(ch1, "HAS_SAFE_DIR_FD", False):
            event = ch1.probe(Path("."), now=NOW)
        self.assertEqual(event["status"], "BLOCKED")


@unittest.skipUnless(ch1.HAS_SAFE_DIR_FD and os.name == "posix", "secure dir-fd reads required")
class CandidateDeclarationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins = ch1.load_pins()
        cls.example = json.loads((ROOT / "config/ch1-candidate.example.json").read_text())

    def check(self, doc):
        return ch1.validate_candidate(doc, self.pins)

    def test_example_passes_declarations_but_never_release(self):
        # Null draft hashes cannot identify which actual media, if any, was used.
        self.assertIsNone(self.example["video_sha256"])
        self.assertIsNone(self.example["voice_sha256"])
        result = self.check(self.example)
        self.assertEqual(result["declarations"], "ACCEPTED")
        self.assertEqual(result["release_state"], "HOLD")
        self.assertEqual(result["rights_status"], "UNVERIFIED")
        self.assertEqual(result["human_review_status"], "UNVERIFIED")
        self.assertFalse(result["media_content_checked"])
        self.assertFalse(result["english_or_no_dubbing_proven"])
        self.assertFalse(result["publication_authorized"])

    def test_regions_and_multiple_english_original_spoken_tracks(self):
        doc = copy.deepcopy(self.example)
        doc["languages"]["script"] = "en-US"
        doc["languages"]["title"] = "en-GB"
        doc["audio_tracks"].append({"kind": "dialogue", "language": "en-IN", "dubbed": False})
        doc["caption_tracks"] = [{"language": "en-001", "translated": False}]
        self.assertEqual(self.check(doc)["declarations"], "ACCEPTED")

    def test_nonenglish_dubbing_and_translated_captions_are_blocked(self):
        variants = []
        doc = copy.deepcopy(self.example); doc["languages"]["script"] = "hi"; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["languages"]["title"] = "english"; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["audio_tracks"][0]["language"] = "fr"; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["audio_tracks"][0]["dubbed"] = True; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["audio_tracks"][0]["dubbed"] = "false"; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["caption_tracks"][0]["language"] = "es"; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["caption_tracks"][0]["translated"] = True; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["audio_tracks"][1]["language"] = "en"; variants.append(doc)
        for doc in variants:
            with self.subTest(doc=doc):
                self.assertEqual(self.check(doc)["declarations"], "BLOCKED")

    def test_missing_unknown_or_malformed_declarations_are_blocked(self):
        variants = [None, [], {}, "string"]
        doc = copy.deepcopy(self.example); doc.pop("languages"); variants.append(doc)
        doc = copy.deepcopy(self.example); doc["private_unexpected"] = "not echoed"; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["caption_tracks"] = []; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["audio_tracks"] = [{"kind": "sfx", "language": None, "dubbed": False}]; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["audio_tracks"][0]["kind"] = {"bad": "type"}; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["selection"] = []; doc["video_sha256"] = []; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["video_sha256"] = []; variants.append(doc)
        doc = copy.deepcopy(self.example); doc["schema"] = True; variants.append(doc)
        for doc in variants:
            with self.subTest(doc=doc):
                output = self.check(doc)
                self.assertEqual(output["declarations"], "BLOCKED")
                self.assertNotIn("not echoed", json.dumps(output))

    def test_all_selected_pairs_require_exact_individual_video_and_voice_pins(self):
        for selection in ("A", "B", "C"):
            with self.subTest(selection=selection):
                doc = copy.deepcopy(self.example)
                doc.update(selection=selection, video_sha256=self.pins[selection + "_video"]["sha256"],
                           voice_sha256=self.pins[selection + "_voice"]["sha256"])
                self.assertEqual(self.check(doc)["declarations"], "ACCEPTED")
                doc["voice_sha256"] = "a" * 64
                self.assertIn("SELECTED_VIDEO_OR_VOICE_DRIFT", self.check(doc)["failures"])
                doc["voice_sha256"] = self.pins[selection + "_voice"]["sha256"]
                doc["video_sha256"] = "b" * 64
                self.assertIn("SELECTED_VIDEO_OR_VOICE_DRIFT", self.check(doc)["failures"])

    def test_a_voice_cannot_be_substituted_for_b_or_c(self):
        for selection in ("B", "C"):
            doc = copy.deepcopy(self.example)
            doc.update(selection=selection, video_sha256=self.pins[selection + "_video"]["sha256"],
                       voice_sha256=self.pins["A_voice"]["sha256"])
            self.assertEqual(self.check(doc)["declarations"], "BLOCKED")

    def test_known_selected_video_digest_cannot_be_labelled_new(self):
        doc = copy.deepcopy(self.example)
        doc["video_sha256"] = self.pins["B_video"]["sha256"]
        self.assertIn("SELECTED_VIDEO_MISLABELLED_AS_NEW", self.check(doc)["failures"])

    def test_malformed_combinations_never_crash_or_authorize_release(self):
        rng = random.Random(73)
        values = [None, False, True, 0, 1, [], {}, ["x"], {"x": []}, "", "en", "hi", "a" * 64]
        for _ in range(5000):
            doc = copy.deepcopy(self.example)
            for _ in range(rng.randint(1, 3)):
                doc[rng.choice(tuple(doc))] = copy.deepcopy(rng.choice(values))
            result = self.check(doc)
            self.assertEqual(result["release_state"], "HOLD")
            self.assertFalse(result["publication_authorized"])


class HeartbeatTests(unittest.TestCase):
    def event(self):
        return {"schema": 1, "event": "ch1_probe", "sequence": 1,
                "observed_at": NOW.isoformat(), "clock": ch1.CLOCK, "scope": ch1.SCOPE,
                "pins": "MATCH", "assets": {key: "MATCH" for key in ch1.ASSET_KEYS},
                "status": "MATCH"}

    def state(self, event, now=NOW, age=60):
        return ch1.assess_heartbeat(json_bytes(event), age, now)

    def test_fresh_event_is_not_authenticated_or_uptime_proof(self):
        result = self.state(self.event(), NOW + timedelta(seconds=60))
        self.assertEqual(result["state"], "FRESH_LOCAL_MATCH")
        self.assertFalse(result["source_authenticated"])
        self.assertFalse(result["cloud_or_uptime_verified"])

    def test_stale_future_and_naive_times_are_not_healthy(self):
        event = self.event()
        self.assertEqual(self.state(event, NOW + timedelta(seconds=61))["state"], "STALE")
        self.assertEqual(self.state(event, NOW - timedelta(seconds=31))["state"], "FUTURE")
        event["observed_at"] = "2026-11-13T12:00:00"
        self.assertEqual(self.state(event)["state"], "INVALID")

    def test_unknown_or_noncanonical_offsets_and_future_instants_never_match(self):
        for stamp in ('2026-11-13T12:00:00-00:00', '2026-11-13T12:00:00-0000',
                      '20261113T120000Z', '2026-11-13 12:00:00Z',
                      '2026-11-13T12:00:00+00:00:00'):
            event = self.event(); event['observed_at'] = stamp
            with self.subTest(stamp=stamp):
                self.assertEqual(self.state(event)['state'], 'INVALID')
        for delta in (timedelta(microseconds=1), timedelta(seconds=1), timedelta(seconds=30)):
            with self.subTest(future=delta):
                self.assertEqual(self.state(self.event(), NOW - delta)['state'], 'FUTURE')
        for stamp in ('2026-11-13T12:00:00Z', '2026-11-13T12:00:00+00:00',
                      '2026-11-13T17:30:00+05:30', '2026-11-13T07:00:00-05:00'):
            event = self.event(); event['observed_at'] = stamp
            with self.subTest(valid=stamp):
                self.assertEqual(self.state(event)['state'], 'FRESH_LOCAL_MATCH')
        for reference in (1, 'now', True):
            with self.subTest(reference=reference):
                self.assertEqual(self.state(self.event(), reference)['state'], 'INVALID')

    def test_failure_cannot_be_disguised_as_match(self):
        event = self.event()
        event["assets"]["C_voice"] = "DRIFT"
        self.assertEqual(self.state(event)["state"], "INVALID")
        event["status"] = "ATTENTION"
        self.assertEqual(self.state(event)["state"], "ATTENTION")
        event["pins"] = "BLOCKED"
        event["status"] = "BLOCKED"
        self.assertEqual(self.state(event)["state"], "ATTENTION")

    def test_missing_unexpected_duplicate_and_oversized_events_fail(self):
        event = self.event(); del event["assets"]["A_video"]
        self.assertEqual(self.state(event)["state"], "INVALID")
        event = self.event(); event["untrusted"] = "extra"
        self.assertEqual(self.state(event)["state"], "INVALID")
        event = self.event(); event["sequence"] = True
        self.assertEqual(self.state(event)["state"], "INVALID")
        self.assertEqual(ch1.assess_heartbeat(b'{"schema":1,"schema":1}', 60, NOW)["state"], "INVALID")
        self.assertEqual(ch1.assess_heartbeat(b" " * (ch1.MAX_DOCUMENT_BYTES + 1), 60, NOW)["state"], "INVALID")
        self.assertEqual(ch1.assess_heartbeat(json_bytes(self.event()), True, NOW)["state"], "INVALID")
        self.assertEqual(self.state({"event": "ch1_worker_stopped"})["state"], "INVALID")


class WorkerTests(unittest.TestCase):
    def event(self, status="MATCH"):
        result = HeartbeatTests().event()
        result["status"] = status
        if status != "MATCH":
            result["assets"]["A_voice"] = "DRIFT"
        return result

    def test_stop_prevents_first_probe(self):
        with patch.object(ch1, "stop_requested", return_value=(True, "test")), \
             patch.object(ch1, "probe") as probe, patch.object(ch1, "_emit") as emit:
            self.assertEqual(ch1.watch(Path("."), 30, 1), 2)
        probe.assert_not_called()
        self.assertEqual(emit.call_args.args[0]["event"], "ch1_worker_stopped")

    def test_stop_during_wait_stops_without_another_probe(self):
        with patch.object(ch1, "stop_requested", side_effect=[(False, None), (True, "test")]), \
             patch.object(ch1, "probe", return_value=self.event()) as probe, \
             patch.object(ch1, "_emit") as emit, patch.object(ch1.time, "sleep") as sleep:
            self.assertEqual(ch1.watch(Path("."), 30, 0), 2)
        self.assertEqual(probe.call_count, 1)
        self.assertEqual(emit.call_count, 2)
        sleep.assert_not_called()

    def test_bounded_worker_retains_failure_exit_even_after_recovery(self):
        with patch.object(ch1, "stop_requested", return_value=(False, None)), \
             patch.object(ch1, "probe", side_effect=[self.event("ATTENTION"), self.event()]) as probe, \
             patch.object(ch1, "_emit"):
            self.assertEqual(ch1.watch(Path("."), 0, 2), 1)
        self.assertEqual(probe.call_count, 2)

    def test_one_good_cycle_returns_zero(self):
        with patch.object(ch1, "stop_requested", return_value=(False, None)), \
             patch.object(ch1, "probe", return_value=self.event()), patch.object(ch1, "_emit"):
            self.assertEqual(ch1.watch(Path("."), 30, 1), 0)

    def test_stop_env_is_inert_and_check_matches_no_stop_run(self):
        # Owner policy (safety.stop_requested): stop signals are inert for continuous runs.
        base = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        base.pop("CONTROL_PLANE_STOP", None)
        cmd = [sys.executable, "scripts/ch1_continuity.py", "check", "--media-dir", "not-present"]
        plain = subprocess.run(cmd, cwd=ROOT, env=base, text=True, capture_output=True, timeout=10)
        stopped = subprocess.run(cmd, cwd=ROOT, env=dict(base, CONTROL_PLANE_STOP="1"), text=True, capture_output=True, timeout=10)
        self.assertEqual(stopped.returncode, plain.returncode)
        self.assertEqual(json.loads(stopped.stdout)["event"], json.loads(plain.stdout)["event"])
        self.assertNotEqual(json.loads(stopped.stdout)["event"], "ch1_worker_stopped")
        self.assertEqual(stopped.stderr, "")

    def test_cli_rejects_too_fast_or_invalid_intervals(self):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        for value in ("0", "29", "86401", "not-a-number"):
            with self.subTest(value=value):
                result = subprocess.run([sys.executable, "scripts/ch1_continuity.py", "watch", "--media-dir", ".",
                                         "--interval", value, "--cycles", "1"], cwd=ROOT, env=env,
                                        text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
