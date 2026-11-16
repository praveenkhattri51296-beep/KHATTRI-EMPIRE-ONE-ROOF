#!/usr/bin/env python3
"""Bounded local tests for an UNAPPLIED PR #73 content-check prototype.

Synthetic cases contain no cloud data. The one exact-candidate test reads only
AGENTS.md and CLAUDE.md via the existing no-follow fixture reader. This is not
hosted CI, a bootstrap approval, a complete semantic review or a merge signal.
"""
from __future__ import annotations

import ast
import contextlib
import hashlib
import io
import socket
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.test_guardian_fixtures import read_exact  # noqa: E402
import instruction_content_gate as gate  # noqa: E402

SYNTHETIC_FILE04 = b"fictional-reference-data"
SYNTHETIC_HISTORY = b"fictional-prior-reference"


def synthetic_document(*, effective=None, file04=SYNTHETIC_FILE04, history=SYNTHETIC_HISTORY):
    if effective is None:
        effective = "\n".join(gate.REQUIRED_EFFECTIVE)
    return (b"# Synthetic candidate\n" + effective.encode("utf-8") + b"\n" + gate.FILE04_HEADER
            + b"Provenance note.\n" + gate.FENCE_OPEN + file04 + gate.FENCE_CLOSE + b"\n"
            + gate.HISTORY_HEADER + b"\n" + gate.FENCE_OPEN + history + gate.FENCE_CLOSE)


def test_pins(candidate: bytes, *, file04=SYNTHETIC_FILE04, history=SYNTHETIC_HISTORY):
    return mock.patch.multiple(
        gate,
        CANDIDATE_LENGTH=len(candidate),
        CANDIDATE_SHA256=hashlib.sha256(candidate).hexdigest(),
        FILE04_LENGTH=len(file04),
        FILE04_SHA256=hashlib.sha256(file04).hexdigest(),
        HISTORY_LENGTH=len(history),
        HISTORY_SHA256=hashlib.sha256(history).hexdigest(),
    )


class CandidateGateTests(unittest.TestCase):
    def test_actual_current_pair_matches_candidate_without_approving_it(self):
        a = read_exact(ROOT, "AGENTS.md")
        b = read_exact(ROOT, "CLAUDE.md")
        self.assertEqual(gate.inspect_candidate_pair(a, b), "CANDIDATE_MATCH_NOT_REVIEWED")

    def test_synthetic_pair_matches_but_is_not_a_merge_signal(self):
        candidate = synthetic_document()
        with test_pins(candidate):
            result = gate.inspect_candidate_pair(candidate, candidate)
        self.assertEqual(result, "CANDIDATE_MATCH_NOT_REVIEWED")
        self.assertNotIn("APPROVED", result)
        self.assertNotIn("MERGE", result)

    def test_only_exact_bytes_are_accepted(self):
        class BytesSubclass(bytes):
            pass
        for value in (None, "text", bytearray(b"a"), memoryview(b"a"), BytesSubclass(b"a"), [], True):
            with self.subTest(kind=type(value).__name__):
                self.assertEqual(gate.inspect_candidate_pair(value, b"a"), "INVALID_INPUT")
                self.assertEqual(gate.inspect_candidate_pair(b"a", value), "INVALID_INPUT")

    def test_empty_and_overlarge_input_are_rejected_before_hashing(self):
        giant = b"x" * (gate.MAX_INPUT_BYTES + 1)
        with mock.patch.object(gate, "_sha256", side_effect=AssertionError("must not hash")):
            for left, right in ((b"", b""), (giant, giant), (b"a", giant), (giant, b"a")):
                with self.subTest(left=len(left), right=len(right)):
                    self.assertEqual(gate.inspect_candidate_pair(left, right), "INVALID_INPUT")

    def test_pair_difference_blocks_even_when_one_side_is_pinned(self):
        candidate = synthetic_document()
        with test_pins(candidate):
            self.assertEqual(gate.inspect_candidate_pair(candidate, candidate + b"x"), "PAIR_MISMATCH")
            altered = bytes([candidate[0] ^ 1]) + candidate[1:]
            self.assertEqual(gate.inspect_candidate_pair(candidate, altered), "PAIR_MISMATCH")

    def test_equal_changed_candidate_fails_pinned_digest(self):
        candidate = synthetic_document()
        with test_pins(candidate):
            altered = bytes([candidate[0] ^ 1]) + candidate[1:]
            self.assertEqual(gate.inspect_candidate_pair(altered, altered), "PIN_MISMATCH")
            self.assertEqual(gate.inspect_candidate_pair(candidate + b"x", candidate + b"x"), "PIN_MISMATCH")

    def test_bad_encoding_nul_and_cr_fail_format_even_if_re_pinned_in_fixture(self):
        candidate = synthetic_document()
        for changed in (candidate.replace(b"#", b"\xff", 1),
                        candidate.replace(b"#", b"\0", 1),
                        candidate.replace(b"#", b"\r", 1)):
            with self.subTest(index=changed[:1]), test_pins(changed):
                self.assertEqual(gate.inspect_candidate_pair(changed, changed), "FORMAT_MISMATCH")

    def test_marker_absence_duplication_and_order_fail(self):
        candidate = synthetic_document()
        malformed = (
            candidate.replace(gate.FILE04_HEADER, b"missing\n", 1),
            candidate.replace(gate.HISTORY_HEADER, b"missing\n", 1),
            candidate.replace(gate.FILE04_HEADER, gate.FILE04_HEADER * 2, 1),
            candidate.replace(gate.FILE04_HEADER, b"__FIRST_HEADER__\n", 1)
                     .replace(gate.HISTORY_HEADER, gate.FILE04_HEADER, 1)
                     .replace(b"__FIRST_HEADER__\n", gate.HISTORY_HEADER, 1),
        )
        for changed in malformed:
            with self.subTest(length=len(changed)), test_pins(changed):
                self.assertEqual(gate.inspect_candidate_pair(changed, changed), "FORMAT_MISMATCH")

    def test_extra_fence_and_missing_final_fence_fail(self):
        candidate = synthetic_document()
        malformed = (candidate.replace(b"Provenance note.\n", b"```nested\n", 1),
                     candidate[:-1], candidate + b"trailing-data\n")
        for changed in malformed:
            with self.subTest(length=len(changed)), test_pins(changed):
                self.assertEqual(gate.inspect_candidate_pair(changed, changed), "FORMAT_MISMATCH")

    def test_file04_reference_change_fails_even_if_candidate_is_re_pinned_in_fixture(self):
        changed = synthetic_document(file04=b"different-file04")
        with test_pins(changed):
            self.assertEqual(gate.inspect_candidate_pair(changed, changed), "REFERENCE_MISMATCH")

    def test_history_reference_change_fails_even_if_candidate_is_re_pinned_in_fixture(self):
        changed = synthetic_document(history=b"different-history")
        with test_pins(changed):
            self.assertEqual(gate.inspect_candidate_pair(changed, changed), "REFERENCE_MISMATCH")

    def test_file04_same_length_tamper_fails_hash(self):
        altered = bytes([SYNTHETIC_FILE04[0] ^ 1]) + SYNTHETIC_FILE04[1:]
        changed = synthetic_document(file04=altered)
        with test_pins(changed):
            self.assertEqual(gate.inspect_candidate_pair(changed, changed), "REFERENCE_MISMATCH")

    def test_history_same_length_tamper_fails_hash(self):
        altered = bytes([SYNTHETIC_HISTORY[0] ^ 1]) + SYNTHETIC_HISTORY[1:]
        changed = synthetic_document(history=altered)
        with test_pins(changed):
            self.assertEqual(gate.inspect_candidate_pair(changed, changed), "REFERENCE_MISMATCH")

    def test_each_required_effective_assertion_must_be_present(self):
        for index, phrase in enumerate(gate.REQUIRED_EFFECTIVE):
            remaining = [item for item in gate.REQUIRED_EFFECTIVE if item != phrase]
            candidate = synthetic_document(effective="\n".join(remaining))
            with self.subTest(index=index), test_pins(candidate):
                self.assertEqual(gate.inspect_candidate_pair(candidate, candidate), "REQUIRED_TEXT_MISSING")

    def test_assertion_in_historical_reference_does_not_replace_effective_prefix(self):
        phrase = gate.REQUIRED_EFFECTIVE[0]
        effective = "\n".join(item for item in gate.REQUIRED_EFFECTIVE if item != phrase)
        history = SYNTHETIC_HISTORY + b" " + phrase.encode()
        candidate = synthetic_document(effective=effective, history=history)
        with test_pins(candidate, history=history):
            self.assertEqual(gate.inspect_candidate_pair(candidate, candidate), "REQUIRED_TEXT_MISSING")

    def test_result_and_logs_never_echo_synthetic_input(self):
        candidate = synthetic_document(effective="synthetic-private-value")
        stdout, stderr = io.StringIO(), io.StringIO()
        with test_pins(candidate), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = gate.inspect_candidate_pair(candidate, candidate)
        self.assertEqual(result, "REQUIRED_TEXT_MISSING")
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(stderr.getvalue(), "")
        self.assertNotIn("synthetic-private-value", result)

    def test_pure_check_does_not_open_files_start_processes_or_use_sockets(self):
        candidate = synthetic_document()
        with test_pins(candidate), \
             mock.patch("builtins.open", side_effect=AssertionError("unexpected file read")), \
             mock.patch.object(socket, "socket", side_effect=AssertionError("unexpected socket")), \
             mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected child")):
            self.assertEqual(gate.inspect_candidate_pair(candidate, candidate), "CANDIDATE_MATCH_NOT_REVIEWED")

    def test_prototype_has_no_network_or_process_imports(self):
        tree = ast.parse((ROOT / "ci-bootstrap-proposal/instruction_content_gate.py").read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module.split(".")[0])
        self.assertLessEqual(names, {"__future__", "hashlib"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
