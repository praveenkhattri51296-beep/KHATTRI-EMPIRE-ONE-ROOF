from __future__ import annotations

import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from scripts import youtube_unlist_executor as unlist

VIDEO_A = "UwPbacH_t4g"
VIDEO_B = "F0A3hMI4J60"
CHANNEL = "UC" + "a" * 22


def snapshot(video_id: str = VIDEO_A, *, channel: str = CHANNEL,
             privacy: str = "public", etag: str = '"etag-v1"',
             title: str = "Quiet boundaries") -> unlist.VideoSnapshot:
    return unlist.VideoSnapshot(
        video_id=video_id,
        channel_id=channel,
        title=title,
        privacy_status=privacy,
        etag=etag,
        status={"privacyStatus": privacy, "license": "youtube", "embeddable": True},
    )


class FakeYouTube:
    def __init__(self, initial: unlist.VideoSnapshot):
        self.channel_id = CHANNEL
        self.current = initial
        self.calls: list[tuple] = []
        self.change_before_second_read = False
        self.read_count = 0

    def channel_id_for_handle(self):
        self.calls.append(("channel_id_for_handle",))
        return self.channel_id

    def get_video(self, video_id: str):
        self.calls.append(("get_video", video_id))
        self.read_count += 1
        if self.change_before_second_read and self.read_count == 2:
            self.current = snapshot(video_id, etag='"etag-changed"')
        return self.current

    def update_unlisted(self, before: unlist.VideoSnapshot):
        self.calls.append(("update_unlisted", before.video_id, before.etag, dict(before.status)))
        if before.etag != self.current.etag or before.privacy_status != "public":
            raise unlist.UnlistRefused("fake_conflict")
        self.current = snapshot(before.video_id, privacy="unlisted", etag='"etag-v2"')


class YouTubeUnlistExecutorTests(unittest.TestCase):
    def test_default_plan_is_network_free_and_discloses_exact_phrase(self):
        plan = unlist.dry_run_plan(VIDEO_A)
        self.assertEqual(plan["mode"], "DRY_RUN")
        self.assertEqual(plan["network_calls"], 0)
        self.assertIs(plan["writes"], False)
        self.assertEqual(plan["transition"], "public -> unlisted")
        self.assertIs(plan["confirmation_phrase_required"], True)
        self.assertEqual(plan["required_confirmation_phrase"], f"UNLIST-CONFIRM-{VIDEO_A}")

    def test_only_the_two_authorized_ids_are_accepted(self):
        for video_id in ("not-a-video", "abcdefghijk", "UwPbacH_t4gX"):
            with self.subTest(video_id=video_id), self.assertRaises(unlist.UnlistRefused):
                unlist.dry_run_plan(video_id)
        self.assertEqual(unlist.dry_run_plan(VIDEO_B)["video_id"], VIDEO_B)

    def test_confirmation_phrase_is_exact_and_video_bound(self):
        self.assertEqual(unlist.confirmation_phrase(VIDEO_A), f"UNLIST-CONFIRM-{VIDEO_A}")
        unlist.validate_confirmation_phrase(VIDEO_A, f"UNLIST-CONFIRM-{VIDEO_A}")
        for phrase in (
            f"UNLIST-CONFIRM-{VIDEO_B}",
            f"unlist-confirm-{VIDEO_A}",
            f" UNLIST-CONFIRM-{VIDEO_A}",
            f"UNLIST-CONFIRM-{VIDEO_A} ",
            "UNLIST-CONFIRM-abcdefghijk",
        ):
            with self.subTest(phrase=phrase), self.assertRaisesRegex(
                unlist.UnlistRefused, "confirmation_phrase_mismatch"
            ):
                unlist.validate_confirmation_phrase(VIDEO_A, phrase)

    def test_phrase_mismatch_aborts_before_credentials_or_network(self):
        api = FakeYouTube(snapshot())
        with patch.object(unlist, "_refresh_access_token", side_effect=AssertionError("must not read credentials")):
            with patch.object(unlist, "YouTubeDataApi", return_value=api):
                with patch.dict("os.environ", {"YT_CREDENTIALS": "", "YT_TOKENS_MAIN": ""}):
                    self.assertEqual(unlist.main([
                        VIDEO_A, "--confirm-phrase", f"UNLIST-CONFIRM-{VIDEO_B}", "--run-id", "77",
                    ]), 2)
        self.assertEqual(api.calls, [])

    def test_dry_run_does_not_use_api(self):
        with patch.object(unlist, "YouTubeDataApi", side_effect=AssertionError("no API in dry run")):
            self.assertEqual(unlist.main([VIDEO_A]), 0)

    def test_request_digest_binds_video_channel_etag_and_title(self):
        first = unlist._request_digest(VIDEO_A, CHANNEL, "Quiet boundaries", '"etag-v1"')
        self.assertEqual(len(first), 64)
        self.assertNotEqual(first, unlist._request_digest(VIDEO_B, CHANNEL, "Quiet boundaries", '"etag-v1"'))
        self.assertNotEqual(first, unlist._request_digest(VIDEO_A, "UC" + "b" * 22, "Quiet boundaries", '"etag-v1"'))
        self.assertNotEqual(first, unlist._request_digest(VIDEO_A, CHANNEL, "Different title", '"etag-v1"'))
        self.assertNotEqual(first, unlist._request_digest(VIDEO_A, CHANNEL, "Quiet boundaries", '"etag-v2"'))

    def test_owner_confirmed_public_video_is_unlisted_and_read_back(self):
        api = FakeYouTube(snapshot())
        result = unlist.execute_unlist(
            VIDEO_A, api, expected_channel_id=CHANNEL,
            confirm_phrase=f"UNLIST-CONFIRM-{VIDEO_A}",
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "unlisted")
        self.assertEqual(result["privacy_before"], "public")
        self.assertEqual(result["privacy_after"], "unlisted")
        self.assertEqual(result["writes"], 1)
        self.assertEqual(api.current.privacy_status, "unlisted")
        self.assertEqual([call[0] for call in api.calls], [
            "channel_id_for_handle", "get_video", "get_video", "update_unlisted", "get_video",
        ])
        update = next(call for call in api.calls if call[0] == "update_unlisted")
        self.assertEqual(update[2], '"etag-v1"')
        self.assertEqual(update[3]["privacyStatus"], "public")

    def test_video_change_between_reads_aborts_without_update(self):
        api = FakeYouTube(snapshot())
        api.change_before_second_read = True
        with self.assertRaisesRegex(unlist.UnlistRefused, "video_changed_before_update"):
            unlist.execute_unlist(
                VIDEO_A, api, expected_channel_id=CHANNEL,
                confirm_phrase=f"UNLIST-CONFIRM-{VIDEO_A}",
            )
        self.assertNotIn("update_unlisted", [call[0] for call in api.calls])

    def test_channel_handle_and_video_ownership_must_match_exact_channel_id(self):
        api = FakeYouTube(snapshot())
        api.channel_id = "UC" + "b" * 22
        with self.assertRaisesRegex(unlist.UnlistRefused, "authenticated_channel_mismatch"):
            unlist.execute_unlist(VIDEO_A, api, expected_channel_id=CHANNEL,
                                  confirm_phrase=f"UNLIST-CONFIRM-{VIDEO_A}")
        self.assertEqual(len(api.calls), 1)

        api = FakeYouTube(snapshot(channel="UC" + "b" * 22))
        with self.assertRaisesRegex(unlist.UnlistRefused, "video_owned_by_different_channel"):
            unlist.execute_unlist(VIDEO_A, api, expected_channel_id=CHANNEL,
                                  confirm_phrase=f"UNLIST-CONFIRM-{VIDEO_A}")

    def test_private_video_is_never_changed_and_already_unlisted_is_idempotent(self):
        api = FakeYouTube(snapshot(privacy="private"))
        with self.assertRaisesRegex(unlist.UnlistRefused, "video_not_public"):
            unlist.execute_unlist(VIDEO_A, api, expected_channel_id=CHANNEL,
                                  confirm_phrase=f"UNLIST-CONFIRM-{VIDEO_A}")
        self.assertNotIn("update_unlisted", [call[0] for call in api.calls])

        api = FakeYouTube(snapshot(privacy="unlisted"))
        result = unlist.execute_unlist(VIDEO_A, api, expected_channel_id=CHANNEL,
                                       confirm_phrase=f"UNLIST-CONFIRM-{VIDEO_A}")
        self.assertEqual(result["status"], "already_unlisted")
        self.assertEqual(result["privacy_before"], "unlisted")
        self.assertEqual(result["privacy_after"], "unlisted")
        self.assertEqual(result["writes"], 0)

    def test_receipt_contains_before_after_and_is_confined_under_state(self):
        api = FakeYouTube(snapshot())
        result = unlist.execute_unlist(
            VIDEO_A, api, expected_channel_id=CHANNEL,
            confirm_phrase=f"UNLIST-CONFIRM-{VIDEO_A}",
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = unlist.write_receipt(VIDEO_A, "77", result, root=Path(tmp))
            doc = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(path.relative_to(Path(tmp)).as_posix(),
                             f"state/youtube-unlist-receipts/{VIDEO_A}-77.json")
            self.assertEqual(doc["schema"], "YOUTUBE_UNLIST_RECEIPT_V1")
            self.assertEqual(doc["privacy_before"], "public")
            self.assertEqual(doc["privacy_after"], "unlisted")
            self.assertEqual(doc["request_sha256"], result["request_sha256"])

    def test_receipt_rejects_unproven_result_and_bad_run_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(unlist.UnlistRefused, "receipt_not_proven"):
                unlist.write_receipt(VIDEO_A, "77", {"ok": False}, root=Path(tmp))
            with self.assertRaisesRegex(unlist.UnlistRefused, "receipt_identity_invalid"):
                unlist.write_receipt(VIDEO_A, "../77", {
                    "ok": True, "video_id": VIDEO_A, "privacy_after": "unlisted",
                }, root=Path(tmp))

    def test_api_update_is_limited_to_status_and_preserves_fields(self):
        api = unlist.YouTubeDataApi("synthetic-token-not-real")
        captured = {}

        def fake_call(method, resource, params, body=None, *, etag=None):
            captured.update(method=method, resource=resource, params=params, body=body, etag=etag)
            return {"id": VIDEO_A}

        with patch.object(api, "_call", side_effect=fake_call):
            api.update_unlisted(snapshot())
        self.assertEqual(captured["method"], "PUT")
        self.assertEqual(captured["resource"], "videos")
        self.assertEqual(captured["params"], {"part": "status"})
        self.assertEqual(captured["body"]["id"], VIDEO_A)
        self.assertEqual(captured["body"]["status"]["privacyStatus"], "unlisted")
        self.assertEqual(captured["body"]["status"]["license"], "youtube")
        self.assertEqual(captured["body"]["status"]["embeddable"], True)
        self.assertEqual(captured["etag"], '"etag-v1"')

    def test_authenticated_account_must_own_resolved_handle(self):
        api = unlist.YouTubeDataApi("synthetic-token-not-real")
        calls = []

        def fake_call(method, resource, params, body=None, *, etag=None):
            calls.append((method, resource, params))
            if params.get("forHandle"):
                return {"items": [{"id": CHANNEL}]}
            if params.get("mine") == "true":
                return {"items": [{"id": CHANNEL}]}
            raise AssertionError("unexpected API request")

        with patch.object(api, "_call", side_effect=fake_call):
            self.assertEqual(api.channel_id_for_handle(), CHANNEL)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1][2], {"part": "id", "mine": "true", "maxResults": "50"})

        def wrong_owner(method, resource, params, body=None, *, etag=None):
            return {"items": [{"id": CHANNEL}]} if params.get("forHandle") else {
                "items": [{"id": "UC" + "b" * 22}],
            }

        with patch.object(api, "_call", side_effect=wrong_owner):
            with self.assertRaisesRegex(unlist.UnlistRefused, "authenticated_channel_mismatch"):
                api.channel_id_for_handle()

    def test_youtube_client_has_no_delete_or_upload_operation(self):
        api = unlist.YouTubeDataApi("synthetic-token-not-real")
        for name in ("delete_video", "upload_video", "videos_delete", "videos_insert"):
            self.assertFalse(hasattr(api, name))
        for method in ("DELETE", "POST"):
            with self.assertRaisesRegex(unlist.UnlistRefused, "api_operation_not_allowed"):
                api._call(method, "videos", {"id": VIDEO_A})

    def test_confirmation_mismatch_happens_before_any_api_call(self):
        api = FakeYouTube(snapshot())
        with self.assertRaisesRegex(unlist.UnlistRefused, "confirmation_phrase_mismatch"):
            unlist.execute_unlist(VIDEO_A, api, expected_channel_id=CHANNEL,
                                  confirm_phrase=f"UNLIST-CONFIRM-{VIDEO_B}")
        self.assertEqual(api.calls, [])

    def test_telegram_is_not_present_in_this_executor_lane(self):
        source = Path(unlist.__file__).read_text(encoding="utf-8").lower()
        self.assertNotIn("telegram", source)


class HttpErrorIdentifierTests(unittest.TestCase):
    """api_http_400 alone cannot say WHY YouTube refused; the reason can."""

    @staticmethod
    def _error(code: int, body: bytes) -> urllib.error.HTTPError:
        err = urllib.error.HTTPError(
            "https://www.googleapis.com/youtube/v3/videos", code, "Bad Request", {}, None
        )
        err.read = lambda *_a, **_k: body
        return err

    def test_camel_case_reason_is_carried_into_the_refusal(self):
        body = json.dumps({
            "error": {"code": 403, "message": "The request cannot be completed "
                      "because you have exceeded your quota.",
                      "errors": [{"reason": "quotaExceeded", "domain": "youtube.quota"}]}
        }).encode()
        self.assertEqual(
            unlist._refusal_from_http_error(self._error(403, body)),
            "api_http_403_quotaExceeded",
        )

    def test_unreadable_body_falls_back_to_the_status_code(self):
        self.assertEqual(
            unlist._refusal_from_http_error(self._error(500, b"not json at all")),
            "api_http_500",
        )

    def test_body_without_a_reason_also_falls_back(self):
        body = json.dumps({"error": {"code": 400, "message": "Invalid request"}}).encode()
        self.assertEqual(
            unlist._refusal_from_http_error(self._error(400, body)),
            "api_http_400",
        )

    def test_hostile_reason_identifier_never_reaches_the_refusal(self):
        body = json.dumps({"error": {"errors": [{"reason": "../../etc/passwd"}]}}).encode()
        self.assertEqual(
            unlist._refusal_from_http_error(self._error(403, body)),
            "api_http_403",
        )


if __name__ == "__main__":
    unittest.main()
