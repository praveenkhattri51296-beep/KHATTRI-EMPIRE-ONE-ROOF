from __future__ import annotations

import ast
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import one_roof_publish_outbox as outbox  # noqa: E402

SHA_A = "a" * 64
SHA_B = "b" * 64
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


class PublishOutboxTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name).resolve()
        self.root = base / "ledger"
        self.outside = base

    def _intent(self, pillar: str = "CH2", target: str = "youtube", sha: str = SHA_A):
        return outbox.record_intent(self.root, pillar, target, sha, now=NOW)

    def _state(self, pillar: str = "CH2", target: str = "youtube", sha: str = SHA_A) -> str:
        document = json.loads((self.root / f"{pillar}.json").read_text(encoding="utf-8"))
        return document["intents"][outbox.intent_id_for(pillar, target, sha)]["state"]

    def test_intent_is_persisted_before_side_effect_and_blocks_duplicate_in_flight(self) -> None:
        entry = self._intent()
        self.assertEqual(entry["state"], outbox.INTENT_RECORDED)
        self.assertEqual(entry["attempts"], 1)
        with self.assertRaises(outbox.DuplicateIntentError) as caught:
            self._intent()
        self.assertEqual(caught.exception.state, outbox.INTENT_RECORDED)

    def test_completed_intent_is_terminal_and_blocks_retry(self) -> None:
        self._intent()
        done = outbox.mark_completed(self.root, "CH2", "youtube", SHA_A, "op:123", now=NOW)
        self.assertEqual(done["state"], outbox.COMPLETED)
        self.assertEqual(done["provider_ref"], "op:123")
        with self.assertRaises(outbox.DuplicateIntentError):
            self._intent()
        with self.assertRaises(outbox.OutboxError):
            outbox.mark_completed(self.root, "CH2", "youtube", SHA_A, "op:999", now=NOW)

    def test_uncertain_outcome_is_held_and_never_retried_without_reconciliation(self) -> None:
        self._intent()
        held = outbox.mark_uncertain(self.root, "CH2", "youtube", SHA_A, "timeout after send", now=NOW)
        self.assertEqual(held["state"], outbox.RECONCILIATION_REQUIRED)
        with self.assertRaises(outbox.DuplicateIntentError):
            self._intent()

    def test_crash_before_outcome_leaves_intent_held_not_silently_retryable(self) -> None:
        # Simulates a process that persisted intent and died before recording any outcome.
        self._intent()
        with self.assertRaises(outbox.DuplicateIntentError):
            self._intent()
        self.assertEqual(self._state(), outbox.INTENT_RECORDED)

    def test_definitive_failure_allows_a_new_attempt_with_incremented_count(self) -> None:
        self._intent()
        outbox.mark_definitive_failure(self.root, "CH2", "youtube", SHA_A, "provider rejected 400", now=NOW)
        retry = self._intent()
        self.assertEqual(retry["state"], outbox.INTENT_RECORDED)
        self.assertEqual(retry["attempts"], 2)

    def test_reconciliation_resolves_held_outcomes_in_either_direction(self) -> None:
        self._intent()
        outbox.mark_uncertain(self.root, "CH2", "youtube", SHA_A, "lost ack", now=NOW)
        with self.assertRaises(outbox.OutboxError):
            outbox.mark_completed(self.root, "CH2", "youtube", SHA_A, "op:1", now=NOW)
        resolved = outbox.reconcile_not_landed(
            self.root, "CH2", "youtube", SHA_A, "provider search: no matching artifact", now=NOW,
        )
        self.assertEqual(resolved["state"], outbox.FAILED_DEFINITIVE)
        self.assertEqual(self._intent()["attempts"], 2)

        self._intent("CH2", "youtube", SHA_B)
        outbox.mark_uncertain(self.root, "CH2", "youtube", SHA_B, "lost ack", now=NOW)
        landed = outbox.reconcile_completed(
            self.root, "CH2", "youtube", SHA_B, "op:77", "provider lookup matched artifact hash", now=NOW,
        )
        self.assertEqual(landed["state"], outbox.COMPLETED)
        with self.assertRaises(outbox.DuplicateIntentError):
            outbox.record_intent(self.root, "CH2", "youtube", SHA_B, now=NOW)

    def test_illegal_transitions_fail_closed(self) -> None:
        with self.assertRaises(outbox.OutboxError):
            outbox.mark_completed(self.root, "CH2", "youtube", SHA_A, "op:1", now=NOW)
        self._intent()
        with self.assertRaises(outbox.OutboxError):
            outbox.reconcile_completed(self.root, "CH2", "youtube", SHA_A, "op:1", "evidence", now=NOW)
        with self.assertRaises(outbox.OutboxError):
            outbox.reconcile_not_landed(self.root, "CH2", "youtube", SHA_A, "evidence", now=NOW)

    def test_pillars_outside_the_allowlist_are_rejected(self) -> None:
        for pillar in ("CH1", "TRADING", "ch2", "OTHER"):
            with self.subTest(pillar=pillar):
                with self.assertRaises(outbox.OutboxError):
                    outbox.record_intent(self.root, pillar, "youtube", SHA_A, now=NOW)
                with self.assertRaises(outbox.OutboxError):
                    outbox.summarize(self.root, pillar)
        self.assertFalse(self.root.exists())

    def test_invalid_target_hash_reference_and_evidence_are_rejected(self) -> None:
        bad_targets = ("", "Has Space", "../escape", "x" * 65)
        for target in bad_targets:
            with self.subTest(target=target):
                with self.assertRaises(outbox.OutboxError):
                    outbox.record_intent(self.root, "CH2", target, SHA_A, now=NOW)
        for sha in ("", "A" * 64, "a" * 63, "g" * 64):
            with self.subTest(sha=sha):
                with self.assertRaises(outbox.OutboxError):
                    outbox.record_intent(self.root, "CH2", "youtube", sha, now=NOW)
        self._intent()
        with self.assertRaises(outbox.OutboxError):
            outbox.mark_completed(self.root, "CH2", "youtube", SHA_A, "bad ref;rm", now=NOW)
        outbox.mark_uncertain(self.root, "CH2", "youtube", SHA_A, "held", now=NOW)
        with self.assertRaises(outbox.OutboxError):
            outbox.reconcile_not_landed(self.root, "CH2", "youtube", SHA_A, "   ", now=NOW)
        with self.assertRaises(outbox.OutboxError):
            outbox.reconcile_not_landed(self.root, "CH2", "youtube", SHA_A, "x" * 301, now=NOW)

    def test_naive_clock_is_rejected(self) -> None:
        with self.assertRaises(outbox.OutboxError):
            outbox.record_intent(self.root, "CH2", "youtube", SHA_A, now=datetime(2026, 1, 1))

    def test_timestamps_are_utc_and_monotonic_fields_update(self) -> None:
        self._intent()
        later = NOW + timedelta(minutes=5)
        entry = outbox.mark_uncertain(self.root, "CH2", "youtube", SHA_A, "held", now=later)
        self.assertEqual(entry["created_at"], "2026-11-30T12:00:00Z")
        self.assertEqual(entry["updated_at"], "2026-11-30T12:05:00Z")

    def test_intent_identity_is_deterministic_and_bound_to_all_fields(self) -> None:
        base = outbox.intent_id_for("CH2", "youtube", SHA_A)
        self.assertEqual(base, outbox.intent_id_for("CH2", "youtube", SHA_A))
        self.assertNotEqual(base, outbox.intent_id_for("FACEBOOK", "youtube", SHA_A))
        self.assertNotEqual(base, outbox.intent_id_for("CH2", "facebook", SHA_A))
        self.assertNotEqual(base, outbox.intent_id_for("CH2", "youtube", SHA_B))

    def test_corrupt_or_tampered_ledger_fails_closed(self) -> None:
        self.root.mkdir(parents=True)
        path = self.root / "CH2.json"
        path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(outbox.OutboxError):
            self._intent()
        path.unlink()

        self._intent()
        document = json.loads(path.read_text(encoding="utf-8"))
        key = next(iter(document["intents"]))
        document["intents"][key]["artifact_sha256"] = SHA_B
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaises(outbox.OutboxError):
            outbox.summarize(self.root, "CH2")

        document["intents"][key]["artifact_sha256"] = SHA_A
        document["intents"][key]["state"] = "PUBLISHED_FOR_SURE"
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaises(outbox.OutboxError):
            outbox.summarize(self.root, "CH2")

        document["pillar"] = "FACEBOOK"
        document["intents"][key]["state"] = outbox.INTENT_RECORDED
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaises(outbox.OutboxError):
            outbox.summarize(self.root, "CH2")

    def test_ledger_root_inside_repository_is_refused(self) -> None:
        inside = ROOT / f".outbox-guard-{os.getpid()}"
        with self.assertRaises(outbox.OutboxError):
            outbox.record_intent(inside, "CH2", "youtube", SHA_A, now=NOW)
        self.assertFalse(inside.exists())

    def test_symlinked_ledger_root_into_repository_is_refused(self) -> None:
        link = self.outside / "link-root"
        try:
            link.symlink_to(ROOT, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        with self.assertRaises(outbox.OutboxError):
            outbox.record_intent(link / "ledger", "CH2", "youtube", SHA_A, now=NOW)
        self.assertFalse((ROOT / "ledger").exists())

    def test_symlinked_ledger_file_is_refused(self) -> None:
        self.root.mkdir(parents=True)
        target = self.outside / "elsewhere.json"
        target.write_text("{}", encoding="utf-8")
        try:
            (self.root / "CH2.json").symlink_to(target)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        with self.assertRaises(outbox.OutboxError):
            self._intent()
        self.assertEqual(target.read_text(encoding="utf-8"), "{}")

    def test_summarize_creates_nothing_and_reports_counts(self) -> None:
        empty = outbox.summarize(self.root, "CH2")
        self.assertEqual(empty["state"], "NO_LEDGER")
        self.assertFalse(self.root.exists())
        self._intent()
        outbox.mark_uncertain(self.root, "CH2", "youtube", SHA_A, "held", now=NOW)
        self._intent("CH2", "youtube", SHA_B)
        report = outbox.summarize(self.root, "CH2")
        self.assertEqual(report["counts"][outbox.RECONCILIATION_REQUIRED], 1)
        self.assertEqual(report["counts"][outbox.INTENT_RECORDED], 1)
        self.assertEqual(report["retry_blocked_count"], 2)
        self.assertFalse(report["publisher_invoked"])

    def test_no_temporary_files_remain_after_writes(self) -> None:
        self._intent()
        outbox.mark_completed(self.root, "CH2", "youtube", SHA_A, "op:1", now=NOW)
        names = sorted(path.name for path in self.root.iterdir())
        self.assertEqual(names, ["CH2.json", "CH2.lock"])

    def test_cli_summarize_is_read_only_and_refuses_repository_roots(self) -> None:
        import contextlib
        import io

        def run(argv: list[str]) -> tuple[int, dict]:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = outbox.main(argv)
            return code, json.loads(out.getvalue())

        code, report = run(["summarize", "--root", str(self.root), "--pillar", "CH2"])
        self.assertEqual(code, 0)
        self.assertEqual(report["state"], "NO_LEDGER")
        self.assertFalse(self.root.exists())

        self._intent()
        code, report = run(["summarize", "--root", str(self.root), "--pillar", "CH2"])
        self.assertEqual(code, 0)
        self.assertEqual(report["counts"][outbox.INTENT_RECORDED], 1)
        self.assertEqual(report["retry_blocked_count"], 1)

        guard = ROOT / f".outbox-cli-guard-{os.getpid()}"
        code, report = run(["summarize", "--root", str(guard), "--pillar", "CH2"])
        self.assertEqual(code, 1)
        self.assertEqual(report["state"], "REFUSED")
        self.assertFalse(guard.exists())

    def test_module_has_no_network_process_or_publisher_imports(self) -> None:
        tree = ast.parse((ROOT / "scripts/one_roof_publish_outbox.py").read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                imported.add(node.module.split(".")[0])
        allowed = {
            "__future__", "argparse", "fcntl", "hashlib", "json", "os", "re", "sys", "tempfile",
            "contextlib", "datetime", "pathlib", "typing", "one_roof_safe_paths",
        }
        self.assertLessEqual(imported, allowed)


if __name__ == "__main__":
    unittest.main()
