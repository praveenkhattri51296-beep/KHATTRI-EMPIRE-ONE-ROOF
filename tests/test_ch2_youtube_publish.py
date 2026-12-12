"""Refusal tests for the one script that may call YouTube's upload endpoint.

The value of these tests is not that publishing works. It is that every path
which should refuse, refuses *before any network call happens*.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_youtube_publish as pub  # noqa: E402


def _no_network():
    """Any attempt to reach the network is a test failure, not a flake."""
    return mock.patch.object(pub.urllib.request, "urlopen",
                             side_effect=AssertionError("network call attempted"))


def _owner_open():
    """Open the owner lock for cases about other gates.

    The shipped LOCKED state is pinned by tests/test_owner_publish_lock.py; the
    lock itself is pinned here by test_the_owner_lock_refuses_first.
    """
    from scripts import owner_publish_lock
    return mock.patch.object(
        owner_publish_lock, "evaluate",
        return_value={"authorized": True, "state": "OWNER_AUTHORIZED", "reason": None},
    )


class PublishRefusesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.video = Path(self._tmp.name) / "v.mp4"
        self.video.write_bytes(b"not really a video")

    def tearDown(self):
        self._tmp.cleanup()

    def _lock_open(self):
        patcher = _owner_open()
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_owner_lock_refuses_first(self):
        """With the shipped lock, CH2 refuses before it reads the file."""
        with _no_network():
            with self.assertRaises(pub.PublishRefused) as caught:
                pub.publish(self.video, title="t", description="", tags=[],
                            privacy_status="private")
        self.assertIn("owner publish lock refuses CH2", str(caught.exception))

    def _refused(self, **kw):
        args = dict(title="t", description="", tags=[], privacy_status="private")
        args.update(kw)
        with _no_network():
            with self.assertRaises(pub.PublishRefused):
                pub.publish(self.video, **args)

    def test_missing_file_refuses(self):
        self._lock_open()
        with _no_network():
            with self.assertRaises(pub.PublishRefused):
                pub.publish(Path(self._tmp.name) / "nope.mp4", title="t",
                            description="", tags=[], privacy_status="private")

    def test_empty_title_refuses(self):
        self._lock_open()
        self._refused(title="")

    def test_overlong_title_refuses(self):
        self._lock_open()
        self._refused(title="x" * (pub.MAX_TITLE_LEN + 1))

    def test_overlong_description_refuses(self):
        self._lock_open()
        self._refused(description="x" * (pub.MAX_DESCRIPTION_LEN + 1))

    def test_bad_privacy_status_refuses(self):
        self._lock_open()
        self._refused(privacy_status="everyone")

    def test_closed_control_gate_refuses(self):
        self._lock_open()
        with mock.patch.object(pub.ch2_control_gate, "evaluate",
                               return_value=({"readonly_control_ready": False}, ["closed"])):
            self._refused()

    def test_missing_owner_approval_refuses(self):
        self._lock_open()
        with mock.patch.object(pub.ch2_control_gate, "evaluate",
                               return_value=({"readonly_control_ready": True}, [])), \
             mock.patch.object(pub.approval_gate, "is_approved", return_value=False):
            self._refused()

    def test_missing_credentials_refuses(self):
        self._lock_open()
        with mock.patch.object(pub.ch2_control_gate, "evaluate",
                               return_value=({"readonly_control_ready": True}, [])), \
             mock.patch.object(pub.approval_gate, "is_approved", return_value=True), \
             mock.patch.dict(os.environ, {"CH2_YT_CREDENTIALS": "", "CH2_YT_TOKENS_MAIN": ""}, clear=False):
            self._refused()

    def test_cli_refusal_returns_exit_2_and_prints_json(self):
        self._lock_open()
        with mock.patch.object(pub, "publish", side_effect=pub.PublishRefused("nope")), \
             mock.patch("builtins.print") as printed:
            code = pub.main([str(self.video), "--title", "t"])
        self.assertEqual(code, 2)
        self.assertTrue(printed.called)

    def test_cli_success_returns_zero(self):
        self._lock_open()
        with mock.patch.object(pub, "publish",
                               return_value={"ok": True, "video_id": "abc"}), \
             mock.patch("builtins.print"):
            code = pub.main([str(self.video), "--title", "t"])
        self.assertEqual(code, 0)

    def test_approval_is_never_consumed_on_refusal(self):
        self._lock_open()
        """A refused publish must leave the approval replayable."""
        with mock.patch.object(pub.ch2_control_gate, "evaluate",
                               return_value=({"readonly_control_ready": False}, ["closed"])), \
             mock.patch.object(pub.approval_gate, "mark_consumed") as consumed:
            with self.assertRaises(pub.PublishRefused):
                pub.publish(self.video, title="t", description="", tags=[],
                            privacy_status="private")
        consumed.assert_not_called()


if __name__ == "__main__":
    unittest.main()
