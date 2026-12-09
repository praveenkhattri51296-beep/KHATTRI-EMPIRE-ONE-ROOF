"""Tests for scripts/ch1_script_writer.py -- zero network, deterministic."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import ch1_script_writer as writer


SAMPLE_TOPIC = {
    "id": "sample-topic",
    "title": "Sample Topic",
    "hook": "A hook sentence.",
    "core_concept": "A core concept sentence.",
    "mechanism_points": [
        "First mechanism point.",
        "Second mechanism point.",
        "Third mechanism point.",
    ],
    "real_world_cue": "A real world cue sentence.",
    "cta_line": "A call to action sentence.",
}


def _base_only(root: Path):
    """Isolate the fixture root: these tests are about the bank file, not the
    built-in expansion table (which is covered by TopicExpansionTests)."""
    from unittest import mock
    return mock.patch.object(writer, "TOPIC_EXPANSION", ())


def _write_bank(root: Path, topics: list[dict]) -> None:
    bank_path = root / writer.TOPIC_BANK_REL
    bank_path.parent.mkdir(parents=True, exist_ok=True)
    bank_path.write_text(json.dumps({"topics": topics}), encoding="utf-8")


class TopicBankLoadingTests(unittest.TestCase):
    def test_loads_valid_topic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_bank(root, [SAMPLE_TOPIC])
            with _base_only(root):
                topics = writer._load_topic_bank(root)
            self.assertEqual(len(topics), 1)
            self.assertEqual(topics[0]["id"], "sample-topic")

    def test_rejects_topic_missing_required_field(self):
        broken = dict(SAMPLE_TOPIC)
        del broken["cta_line"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_bank(root, [broken])
            with _base_only(root):
                topics = writer._load_topic_bank(root)
            self.assertEqual(topics, [])

    def test_rejects_topic_with_empty_mechanism_points(self):
        broken = dict(SAMPLE_TOPIC)
        broken["mechanism_points"] = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_bank(root, [broken])
            with _base_only(root):
                topics = writer._load_topic_bank(root)
            self.assertEqual(topics, [])

    def test_missing_bank_file_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with _base_only(root):
                topics = writer._load_topic_bank(root)
            self.assertEqual(topics, [])


class RotationTests(unittest.TestCase):
    def test_picks_first_unused_topic(self):
        topics = [dict(SAMPLE_TOPIC, id="a"), dict(SAMPLE_TOPIC, id="b")]
        state = {"used_topic_ids": ["a"]}
        chosen = writer.pick_next_topic(topics, state)
        self.assertEqual(chosen["id"], "b")

    def test_wraps_to_first_topic_once_all_used(self):
        topics = [dict(SAMPLE_TOPIC, id="a"), dict(SAMPLE_TOPIC, id="b")]
        state = {"used_topic_ids": ["a", "b"]}
        chosen = writer.pick_next_topic(topics, state)
        self.assertEqual(chosen["id"], "a")

    def test_exhausted_bank_wraps_to_least_recently_used_not_topic_zero(self):
        """A fully-rotated bank must not pin forever on topics[0].

        Live state was used_topic_ids 30/30, and the old fallback was
        `return topics[0]`. Because _save_rotation_state re-appends a re-used id
        (recency order), the oldest entry is index 0 of used_topic_ids -- which
        is NOT topics[0] once the bank has wrapped. The old code therefore
        re-rendered the same topic every cycle while the premium audit kept
        reporting PREMIUM_100: green, expensive, and idle.
        """
        ids = [f"t{i}" for i in range(30)]
        topics = [dict(SAMPLE_TOPIC, id=i) for i in ids]
        # every topic consumed, recency order deliberately != bank order
        used_order = ["t9"] + [i for i in ids if i != "t9"]
        state = {"used_topic_ids": used_order}
        chosen = writer.pick_next_topic(topics, state)
        self.assertEqual(chosen["id"], "t9",
                         "exhausted bank must wrap to the least recently used topic, not topics[0]")
        self.assertNotEqual(chosen["id"], topics[0]["id"])

    def test_exhausted_bank_advances_on_each_cycle(self):
        """Consecutive cycles over an exhausted bank must not repeat one topic."""
        ids = [f"t{i}" for i in range(5)]
        topics = [dict(SAMPLE_TOPIC, id=i) for i in ids]
        state = {"used_topic_ids": ["t3", "t4", "t0", "t1", "t2"]}
        picks = []
        for _ in range(5):
            chosen = writer.pick_next_topic(topics, state)
            picks.append(chosen["id"])
            # mirror _save_rotation_state: move to the end of rotation
            order = [t for t in state["used_topic_ids"] if t != chosen["id"]]
            state["used_topic_ids"] = order + [chosen["id"]]
        self.assertEqual(len(set(picks)), 5, f"rotation stuck: {picks}")
        self.assertEqual(picks, ["t3", "t4", "t0", "t1", "t2"])

    def test_forced_topic_id_overrides_rotation(self):
        topics = [dict(SAMPLE_TOPIC, id="a"), dict(SAMPLE_TOPIC, id="b")]
        state = {"used_topic_ids": []}
        chosen = writer.pick_next_topic(topics, state, forced_id="b")
        self.assertEqual(chosen["id"], "b")

    def test_forced_unknown_topic_id_returns_none(self):
        topics = [dict(SAMPLE_TOPIC, id="a")]
        chosen = writer.pick_next_topic(topics, {"used_topic_ids": []}, forced_id="nope")
        self.assertIsNone(chosen)

    def test_empty_bank_returns_none(self):
        chosen = writer.pick_next_topic([], {"used_topic_ids": []})
        self.assertIsNone(chosen)


class ScriptContentHonestyTests(unittest.TestCase):
    """The writer must never introduce text absent from the topic bank
    (beyond fixed connective/outro phrasing)."""

    def test_long_script_contains_every_mechanism_point_verbatim(self):
        result = writer.build_long_script(SAMPLE_TOPIC)
        for point in SAMPLE_TOPIC["mechanism_points"]:
            self.assertIn(point, result["narration_text"])

    def test_long_script_contains_hook_and_concept_verbatim(self):
        result = writer.build_long_script(SAMPLE_TOPIC)
        self.assertIn(SAMPLE_TOPIC["hook"], result["narration_text"])
        self.assertIn(SAMPLE_TOPIC["core_concept"], result["narration_text"])

    def test_short_script_contains_given_mechanism_point_verbatim(self):
        result = writer.build_short_script(SAMPLE_TOPIC, SAMPLE_TOPIC["mechanism_points"][0], 0)
        self.assertIn(SAMPLE_TOPIC["mechanism_points"][0], result["narration_text"])

    def test_shorts_use_different_mechanism_points(self):
        bundle = writer.build_scripts_for_topic(SAMPLE_TOPIC)
        texts = [s["narration_text"] for s in bundle["shorts"]]
        self.assertNotEqual(texts[0], texts[1])

    def test_single_mechanism_point_topic_does_not_crash(self):
        topic = dict(SAMPLE_TOPIC, mechanism_points=["Only point."])
        bundle = writer.build_scripts_for_topic(topic)
        self.assertEqual(len(bundle["shorts"]), 2)


class EndToEndRunTests(unittest.TestCase):
    def test_run_writes_output_file_and_rotation_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_bank(root, [dict(SAMPLE_TOPIC, id="a"), dict(SAMPLE_TOPIC, id="b")])
            result = writer.run(root, "runtime/out.json", None)
            self.assertTrue(result["ok"])
            out_path = root / "runtime/out.json"
            self.assertTrue(out_path.exists())
            state_path = root / writer.ROTATION_STATE_REL
            self.assertTrue(state_path.exists())
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["used_topic_ids"], ["a"])

    def test_run_rotates_on_second_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_bank(root, [dict(SAMPLE_TOPIC, id="a"), dict(SAMPLE_TOPIC, id="b")])
            first = writer.run(root, "runtime/out.json", None)
            second = writer.run(root, "runtime/out.json", None)
            self.assertNotEqual(first["topic_id"], second["topic_id"])

    def test_run_with_empty_bank_reports_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_bank(root, [])
            with _base_only(root):
                result = writer.run(root, "runtime/out.json", None)
            self.assertFalse(result["ok"])

    def test_run_with_forced_unknown_topic_reports_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_bank(root, [SAMPLE_TOPIC])
            result = writer.run(root, "runtime/out.json", "does-not-exist")
            self.assertFalse(result["ok"])

    def test_real_repo_topic_bank_loads_and_produces_scripts(self):
        """The actual shipped config/ch1-topic-bank.json must itself be valid."""
        topics = writer._load_topic_bank(writer.ROOT)
        self.assertGreaterEqual(len(topics), 10)
        bundle = writer.build_scripts_for_topic(topics[0])
        self.assertTrue(bundle["long"]["narration_text"])
        self.assertEqual(len(bundle["shorts"]), 2)


if __name__ == "__main__":
    unittest.main()


class TopicExpansionTests(unittest.TestCase):
    """The bank must keep producing NEW subjects, not silently wrap forever."""

    def test_expansion_topics_are_present_and_valid(self):
        from scripts import ch1_script_writer as writer

        rows = writer._load_topic_bank(writer.ROOT)
        ids = [row["id"] for row in rows]
        self.assertEqual(len(ids), len(set(ids)), "duplicate topic id across banks")
        # the original 30 plus a real expansion
        self.assertGreater(len(rows), 30)
        for row in rows:
            for field in writer.REQUIRED_TOPIC_FIELDS:
                self.assertTrue(row.get(field), f"{row['id']} missing {field}")

    def test_the_expansion_never_reinvents_a_base_topic(self):
        from scripts import ch1_script_writer as writer

        base_ids = {row["id"] for row in writer._valid_topics(
            json.loads((writer.ROOT / writer.TOPIC_BANK_REL).read_text(encoding="utf-8"))["topics"]
        )}
        expansion_ids = {row["id"] for row in writer._valid_topics(list(writer.TOPIC_EXPANSION))}
        self.assertGreaterEqual(len(expansion_ids), 40)
        self.assertEqual(base_ids & expansion_ids, set())

    def test_every_expansion_topic_satisfies_the_same_schema(self):
        from scripts import ch1_script_writer as writer

        self.assertEqual(len(writer._valid_topics(list(writer.TOPIC_EXPANSION))), len(writer.TOPIC_EXPANSION))

    def test_a_used_topic_is_never_picked_while_a_fresh_one_exists(self):
        from scripts import ch1_script_writer as writer

        topics = writer._load_topic_bank(writer.ROOT)
        used = [row["id"] for row in topics[:-1]]
        pick = writer.pick_next_topic(topics, {"used_topic_ids": used})
        self.assertEqual(pick["id"], topics[-1]["id"])
