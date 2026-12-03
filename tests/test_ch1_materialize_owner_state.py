from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ch1_materialize_owner_state as mat  # noqa: E402


class Ch1MaterializeOwnerStateTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_missing_secrets_write_nothing(self) -> None:
        result = mat.materialize(self.root, "", "")
        self.assertEqual(result["state"], "SECRETS_NOT_SET")
        self.assertIs(result["files_written"], False)
        self.assertFalse((self.root / mat.RECEIPT_REL).exists())
        self.assertFalse((self.root / mat.PIN_REL).exists())

    def test_non_json_and_non_object_are_rejected(self) -> None:
        self.assertEqual(mat.materialize(self.root, "not json", "{}")["state"], "SECRETS_INVALID")
        self.assertEqual(mat.materialize(self.root, "[1, 2]", "{}")["state"], "SECRETS_INVALID")
        self.assertFalse((self.root / mat.RECEIPT_REL).exists())

    def test_oversized_payload_is_rejected(self) -> None:
        big = json.dumps({"x": "a" * (mat.MAX_JSON_BYTES + 1)})
        result = mat.materialize(self.root, big, "{}")
        self.assertIn("CH1_OWNER_RECEIPT_JSON_TOO_LARGE", result["problems"])

    def test_failing_gate_removes_written_files(self) -> None:
        # A bare temp root has no CH1 contract, so the gates cannot go green.
        receipt = json.dumps({"schema": 2, "handle": "@wrong"})
        pin = json.dumps({"schema": 1, "handle": "@wrong", "channel_id": "UCxxxxxxxxxxxxxxxxxxxxxx"})
        result = mat.materialize(self.root, receipt, pin)
        self.assertIs(result["ok"], False)
        self.assertIs(result["files_written"], False)
        self.assertFalse((self.root / mat.RECEIPT_REL).exists())
        self.assertFalse((self.root / mat.PIN_REL).exists())

    def test_publishing_is_never_performed(self) -> None:
        result = mat.materialize(self.root, "", "")
        self.assertIs(result["publishing_performed"], False)

    def test_written_files_are_private(self) -> None:
        path = self.root / mat.RECEIPT_REL
        mat._write_private(path, {"schema": 2})
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"schema": 2})


if __name__ == "__main__":
    unittest.main()
