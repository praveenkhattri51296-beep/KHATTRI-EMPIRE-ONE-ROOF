"""CH3 publishing shares the CH1/ch2 refusal shape: no token, no upload."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch3_youtube_publish as pub  # noqa: E402


class EndpointTests(unittest.TestCase):
    def test_the_upload_endpoint_is_the_real_one(self):
        self.assertEqual(pub.UPLOAD_ENDPOINT,
                         "https://www.googleapis.com/upload/youtube/v3/videos")

    def test_the_token_endpoint_is_https(self):
        self.assertTrue(pub.TOKEN_ENDPOINT.startswith("https://"))

    def test_the_outbox_defaults_to_a_temp_directory(self):
        """The publish outbox is a staging area, not repository content."""
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ONE_ROOF_OUTBOX_DIR", None)
            out = str(pub._outbox_root())
        self.assertIn("one-roof-publish-outbox", out)

    def test_a_custom_outbox_is_honoured(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"ONE_ROOF_OUTBOX_DIR": "/tmp/custom-out"}, clear=False):
            self.assertEqual(str(pub._outbox_root()), "/tmp/custom-out")


class OAuthTests(unittest.TestCase):
    def test_missing_oauth_env_refuses_with_its_own_exception(self):
        import os
        from unittest import mock
        clean = {k: v for k, v in os.environ.items() if "CH3" not in k}
        with mock.patch.dict(os.environ, clean, clear=True):
            with self.assertRaises(pub.Ch3PublishRefused) as ctx:
                pub._parse_oauth_env()
        self.assertIn("CH3_YT_CREDENTIALS", str(ctx.exception))

    def test_a_malformed_json_env_refuses(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"CH3_YT_CREDENTIALS": "{not json",
                                          "CH3_YT_TOKENS_MAIN": "{}"}, clear=False):
            with self.assertRaises(pub.Ch3PublishRefused):
                pub._parse_oauth_env()


class GuardTests(unittest.TestCase):
    def test_the_upload_endpoint_is_used_only_inside_the_publish_function(self):
        import inspect
        source = inspect.getsource(pub)
        # Defined once at module level; referenced only from publish_video.
        self.assertEqual(source.count("UPLOAD_ENDPOINT"), 2)
        self.assertIn("def publish_video", source)

    def test_hash_is_stable(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.bin"
            f.write_bytes(b"ch3")
            self.assertEqual(pub.sha256_file(f), pub.sha256_file(f))


if __name__ == "__main__":
    unittest.main()
