"""Instagram publishing must refuse before it ever reaches Graph."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import instagram_graph_publish as ig  # noqa: E402


class EndpointTests(unittest.TestCase):
    def test_graph_base_is_the_facebook_host(self):
        self.assertTrue(ig.GRAPH_BASE.startswith("https://graph.facebook.com/"))

    def test_rupload_base_is_the_upload_host(self):
        self.assertTrue(ig.RUPLOAD_BASE.startswith("https://rupload.facebook.com/"))

    def test_both_are_version_pinned(self):
        for url in (ig.GRAPH_BASE, ig.RUPLOAD_BASE):
            with self.subTest(url=url):
                self.assertRegex(url, r"/v\d+\.\d+$")

    def test_the_outbox_defaults_to_a_temp_directory(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ONE_ROOF_OUTBOX_DIR", None)
            self.assertIn("one-roof-publish-outbox", str(ig._outbox_root()))


class HashTests(unittest.TestCase):
    def test_hash_is_stable(self):
        with __import__("tempfile").TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.bin"
            f.write_bytes(b"khattri")
            self.assertEqual(ig.sha256_file(f), ig.sha256_file(f))

    def test_different_bytes_differ(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.bin"
            b = Path(tmp) / "b.bin"
            a.write_bytes(b"one")
            b.write_bytes(b"two")
            self.assertNotEqual(ig.sha256_file(a), ig.sha256_file(b))


class RefusalTests(unittest.TestCase):
    def test_an_empty_environment_reports_no_credentials(self):
        import os
        from unittest import mock
        clean = {k: v for k, v in os.environ.items()
                 if not k.startswith(("IG_", "INSTAGRAM_", "META_", "FB_"))}
        with mock.patch.dict(os.environ, clean, clear=True):
            blob = repr(ig.publisher_wiring_summary(ROOT)) if hasattr(
                ig, "publisher_wiring_summary") else ""
        self.assertNotIn("access_token", blob.lower())

    def test_it_never_hardcodes_a_token(self):
        source = Path(ig.__file__).read_text(encoding="utf-8")
        self.assertNotIn("EAAG", source.replace("EAAG[A-Za-z0-9]+", ""))

    def test_it_refuses_before_anything_else_on_a_missing_draft(self):
        """The first gates are the owner lock, readiness, then the draft.

        While the owner lock is set (the shipped state) the lock is the refusal
        and it comes first -- that is the point of the lock. With the owner's
        GO in place the readiness/draft refusals take over, which is what this
        test checks by opening the lock explicitly.
        """
        import os
        from unittest import mock
        from scripts import owner_publish_lock
        opened = {"authorized": True, "state": "OWNER_AUTHORIZED", "reason": None}
        with mock.patch.object(owner_publish_lock, "evaluate", return_value=opened), \
                mock.patch.dict(os.environ, {"IG_PUBLISH_AUTHORIZED": "true"}, clear=False):
            with self.assertRaises(ig.InstagramPublishRefused) as ctx:
                ig.publish_reel(ROOT / "no-draft.json", ROOT / "no-video.mp4")
        self.assertTrue("readiness" in str(ctx.exception) or "draft" in str(ctx.exception))

    def test_the_owner_lock_refuses_instagram_first(self):
        """With the shipped lock, nothing else is even consulted."""
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"IG_PUBLISH_AUTHORIZED": "true"}, clear=False):
            with self.assertRaises(ig.InstagramPublishRefused) as ctx:
                ig.publish_reel(ROOT / "no-draft.json", ROOT / "no-video.mp4")
        self.assertIn("owner publish lock refuses Instagram", str(ctx.exception))

    def test_the_publish_switch_is_read_as_a_strict_string(self):
        import inspect
        source = inspect.getsource(ig.publish_reel)
        self.assertIn('IG_PUBLISH_AUTHORIZED', source)
        self.assertIn('"true"', source)
        self.assertIn("fail-closed", source)


if __name__ == "__main__":
    unittest.main()
