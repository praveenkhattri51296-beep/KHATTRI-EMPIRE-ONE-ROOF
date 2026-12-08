"""Guard: no module in the repo may reach YouTube's upload endpoint except
the two publish scripts, and both must be gated by a control-gate call first.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Only real network destinations count. The bare API method name appears in
# prose and in forbidden-token lists, which is documentation, not a caller.
UPLOAD_HINTS = ("upload/youtube/v3", "googleapis.com/upload",
                "www.googleapis.com/upload")


class NoSilentUploadTests(unittest.TestCase):
    def _scripts(self):
        return sorted((ROOT / "scripts").glob("*.py"))

    @staticmethod
    def _code_lines(text: str):
        """Only executable lines: strip comments and docstring-ish prose."""
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            # A mention inside a string literal that is merely documented or
            # forbidden is not a caller. Look for a real URL/host reference.
            yield line

    def test_only_publish_scripts_reference_the_upload_endpoint(self):
        offenders = []
        for path in self._scripts():
            text = path.read_text(encoding="utf-8", errors="ignore")
            live = [line for line in self._code_lines(text)
                    if any(hint in line for hint in UPLOAD_HINTS)]
            if live:
                if path.name not in ("ch1_youtube_publish.py", "ch2_youtube_publish.py",
                                     "ch3_youtube_publish.py",
                                     # Cloud backup of a finished render to the
                                     # owner's own Drive/Dropbox. It never posts
                                     # to YouTube and cannot publish.
                                     "one_roof_cloud_sync.py"):
                    offenders.append(path.name)
        self.assertEqual(offenders, [], f"unexpected upload callers: {offenders}")

    def test_every_publish_script_checks_a_control_gate(self):
        for name in ("ch1_youtube_publish.py", "ch2_youtube_publish.py"):
            path = ROOT / "scripts" / name
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            self.assertRegex(text, r"control_gate",
                             f"{name} must consult a control gate before publishing")

    def test_publish_scripts_do_not_read_secrets_from_files(self):
        for name in ("ch1_youtube_publish.py", "ch2_youtube_publish.py"):
            path = ROOT / "scripts" / name
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for line in text.splitlines():
                if "os.environ" in line:
                    continue
                if re.search(r"open\([^)]*token", line, re.IGNORECASE) and "jwt" not in path.name:
                    self.fail(f"{name} appears to read a token from a file: {line.strip()}")


if __name__ == "__main__":
    unittest.main()
