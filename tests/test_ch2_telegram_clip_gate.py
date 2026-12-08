"""The clip gate must never send without a token and must fail closed."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_telegram_clip_gate as gate  # noqa: E402


class ClipGateTests(unittest.TestCase):
    def test_a_telegram_call_without_a_token_returns_none(self):
        self.assertIsNone(gate._telegram_call("", "sendVideo", {}))

    def test_a_telegram_call_with_a_bad_token_returns_none(self):
        with mock.patch.object(gate.urllib.request, "urlopen",
                               side_effect=OSError("blocked")):
            self.assertIsNone(gate._telegram_call("bad", "sendVideo", {}))

    def test_load_state_on_a_missing_file_is_a_dict(self):
        with mock.patch.object(gate, "STATE_PATH", ROOT / "no-state.json"):
            self.assertIsInstance(gate._load_state(), dict)

    def test_sample_preview_loop_is_off_by_default(self):
        with mock.patch.dict(gate.os.environ, {}, clear=False):
            gate.os.environ.pop("CH2_SAMPLE_PREVIEW_LOOP", None)
            self.assertFalse(gate.sample_preview_loop_enabled())

    def test_it_never_hardcodes_a_chat_id(self):
        source = Path(gate.__file__).read_text(encoding="utf-8")
        self.assertNotIn("TELEGRAM_CHAT_ID = \"", source)


if __name__ == "__main__":
    unittest.main()
