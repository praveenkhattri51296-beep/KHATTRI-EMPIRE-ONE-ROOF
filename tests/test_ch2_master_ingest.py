#!/usr/bin/env python3
"""The ingest must measure the master, never assume it."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_master_ingest as ingest  # noqa: E402


class MasterIngestTests(unittest.TestCase):
    def _result(self, **kw):
        base = {"ok": True, "bytes": ingest.KNOWN_EP01_BYTES, "sha256": "a" * 64,
                "declared_bytes": ingest.KNOWN_EP01_BYTES}
        base.update(kw)
        return base

    def _facts(self, **kw):
        base = {"ffprobe": True, "duration_seconds": 449.666, "width": 1920,
                "height": 1080, "has_audio": True, "audio_codec": "aac"}
        base.update(kw)
        return base

    def test_real_master_passes_every_check(self):
        receipt = ingest.build_receipt(file_id=ingest.KNOWN_EP01_FILE_ID,
                                       result=self._result(), facts=self._facts(),
                                       source="google_drive")
        self.assertTrue(receipt["ready_for_release_gate"])
        self.assertEqual(receipt["bytes"], ingest.KNOWN_EP01_BYTES)
        self.assertAlmostEqual(receipt["mib"], 598.8, places=1)

    def test_silent_video_is_not_release_ready(self):
        receipt = ingest.build_receipt(file_id="x", result=self._result(),
                                       facts=self._facts(has_audio=False), source="drive")
        self.assertFalse(receipt["checks"]["has_audio"])
        self.assertFalse(receipt["ready_for_release_gate"])

    def test_short_video_is_not_release_ready(self):
        receipt = ingest.build_receipt(file_id="x", result=self._result(),
                                       facts=self._facts(duration_seconds=61.0), source="drive")
        self.assertFalse(receipt["checks"]["duration_in_7_to_8_minutes"])
        self.assertFalse(receipt["ready_for_release_gate"])

    def test_missing_ffprobe_is_recorded_not_guessed(self):
        receipt = ingest.build_receipt(file_id="x", result=self._result(),
                                       facts={"ffprobe": False, "reason": "ffprobe_not_installed"},
                                       source="drive")
        self.assertFalse(receipt["ready_for_release_gate"])
        self.assertEqual(receipt["facts"]["reason"], "ffprobe_not_installed")

    def test_wrong_size_is_caught(self):
        receipt = ingest.build_receipt(file_id="x", result=self._result(bytes=1234),
                                       facts=self._facts(), source="drive")
        self.assertFalse(receipt["checks"]["size_matches_known_master"])

    def test_receipt_never_claims_publishing_or_flag_change(self):
        receipt = ingest.build_receipt(file_id="x", result=self._result(),
                                       facts=self._facts(), source="drive")
        self.assertIs(receipt["publishing_performed"], False)
        self.assertIs(receipt["external_publish_authorized_unchanged"], True)
        self.assertIs(receipt["paid_service_used"], False)

    def test_tokens_are_redacted(self):
        self.assertNotIn("ya29.", ingest.redact("Bearer ya29.abcdefghijklmnopqrstuvwx"))
        self.assertNotIn("1//", ingest.redact("refresh 1//abcdefghijklmnopqrstuvwxyz"))

    def test_dry_run_without_token_refuses_honestly(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with tempfile.TemporaryDirectory() as tmp:
                code = ingest.main(["--dry-run", "--receipt", str(Path(tmp) / "r.json")])
        self.assertEqual(code, 1)

    def test_download_refuses_oversized_declared_file(self):
        class FakeResponse:
            status = 200
            headers = {"Content-Length": str(ingest.MAX_DOWNLOAD_BYTES + 1)}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(ingest.urllib.request, "urlopen", return_value=FakeResponse()):
                result = ingest.download("id", Path(tmp) / "x.mp4", "tok")
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "file_larger_than_cap")


if __name__ == "__main__":
    unittest.main()
