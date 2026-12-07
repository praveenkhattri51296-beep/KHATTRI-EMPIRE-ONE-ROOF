from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from scripts import youtube_unlist_executor as unlist

VIDEO_A = "UwPbacH_t4g"
VIDEO_B = "F0A3hMI4J60"
CHANNEL = "UC" + "a" * 22
PHRASE_A = "UNLIST-CONFIRM-" + VIDEO_A
PHRASE_B = "UNLIST-CONFIRM-" + VIDEO_B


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


class FakeApproval:
    def __init__(self, approved: bool = True):
        self.approved = approved
        self.calls: list[tuple] = []

    def approve(self, item, channel_id, digest, *, timeout):
        self.calls.append((item.video_id, channel_id, digest, timeout))
        return self.approved


class YouTubeUnlistExecutorTests(unittest.TestCase):
    def test_default_plan_is_network_free_and_lists_no_publish_or_delete(self):
        plan = unlist.dry_run_plan(VIDEO_A)
        self.assertEqual(plan["mode"], "DRY_RUN")
        self.assertEqual(plan["network_calls"], 0)
        self.assertIs(plan["writes"], False)
        self.assertEqual(plan["transition"], "public -> unlisted")
        self.assertIs(plan["telegram_sha256_owner_tap_required"], True)

    def test_only_the_two_owner_approved_ids_are_accepted(self):
        for video_id in ("not-a-video", "abcdefghijk", "UwPbacH_t4gX"):
            with self.subTest(video_id=video_id), self.assertRaises(unlist.UnlistRefused):
                unlist.dry_run_plan(video_id)
        self.assertEqual(unlist.dry_run_plan(VIDEO_B)["video_id"], VIDEO_B)

    def test_sha_digest_binds_each_requested_video_channel_etag_and_title(self):
        first = unlist._request_digest(VIDEO_A, CHANNEL, "Quiet boundaries", '"etag-v1"')
        self.assertEqual(len(first), 64)
        self.assertNotEqual(first, unlist._request_digest(VIDEO_B, CHANNEL, "Quiet boundaries", '"etag-v1"'))
        self.assertNotEqual(first, unlist._request_digest(VIDEO_A, "UC" + "b" * 22, "Quiet boundaries", '"etag-v1"'))
        self.assertNotEqual(first, unlist._request_digest(VIDEO_A, CHANNEL, "Different title", '"etag-v1"'))
        self.assertNotEqual(first, unlist._request_digest(VIDEO_A, CHANNEL, "Quiet boundaries", '"etag-v2"'))
        callback = unlist._callback_code(first)
        self.assertLessEqual(len(callback.encode("utf-8")), 64)
        self.assertTrue(callback.startswith("unlist:"))

    def test_telegram_callback_must_match_sha_owner_chat_and_exact_message(self):
        digest = unlist._request_digest(VIDEO_A, CHANNEL, "Quiet boundaries", '"etag-v1"')
        code = unlist._callback_code(digest)

        def update(*, sender=12345, chat=12345, message=77, data=code):
            return {"callback_query": {"from": {"id": sender},
                    "message": {"message_id": message, "chat": {"id": chat}}, "data": data}}

        self.assertEqual(unlist._telegram_callback_action(update(), 12345, 77, code), "approve")
        self.assertEqual(unlist._telegram_callback_action(
            update(data="reject:" + code.removeprefix("unlist:")), 12345, 77, code), "reject")
        self.assertIsNone(unlist._telegram_callback_action(update(sender=12346), 12345, 77, code))
        self.assertIsNone(unlist._telegram_callback_action(update(chat=12346), 12345, 77, code))
        self.assertIsNone(unlist._telegram_callback_action(update(message=78), 12345, 77, code))
        self.assertIsNone(unlist._telegram_callback_action(update(data="unlist:" + "A" * 43), 12345, 77, code))

    def test_owner_approved_public_video_is_unlisted_and_read_back(self):
        api, approval = FakeYouTube(snapshot()), FakeApproval()
        result = unlist.execute_unlist(VIDEO_A, api, approval, expected_channel_id=CHANNEL, timeout=30, confirm_phrase=PHRASE_A)
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "unlisted")
        self.assertEqual(result["privacy_before"], "public")
        self.assertEqual(result["privacy_after"], "unlisted")
        self.assertEqual(result["writes"], 1)
        self.assertEqual(api.current.privacy_status, "unlisted")
        self.assertEqual([call[0] for call in api.calls], [
            "channel_id_for_handle", "get_video", "get_video", "update_unlisted", "get_video",
        ])
        self.assertEqual(len(approval.calls), 1)
        self.assertEqual(approval.calls[0][0], VIDEO_A)
        self.assertEqual(approval.calls[0][1], CHANNEL)
        self.assertEqual(approval.calls[0][2], result["request_sha256"])
        self.assertEqual(approval.calls[0][3], 30)
        update = next(call for call in api.calls if call[0] == "update_unlisted")
        self.assertEqual(update[2], '"etag-v1"')
        self.assertEqual(update[3]["privacyStatus"], "public")

    def test_no_telegram_tap_means_no_write(self):
        api, approval = FakeYouTube(snapshot()), FakeApproval(approved=False)
        result = unlist.execute_unlist(VIDEO_A, api, approval, expected_channel_id=CHANNEL, timeout=5, confirm_phrase=PHRASE_A)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "owner_approval_not_received")
        self.assertEqual(result["writes"], 0)
        self.assertEqual(api.current.privacy_status, "public")
        self.assertNotIn("update_unlisted", [call[0] for call in api.calls])

    def test_channel_handle_and_video_ownership_must_match_exact_channel_id(self):
        api, approval = FakeYouTube(snapshot()), FakeApproval()
        api.channel_id = "UC" + "b" * 22
        with self.assertRaisesRegex(unlist.UnlistRefused, "authenticated_channel_mismatch"):
            unlist.execute_unlist(VIDEO_A, api, approval, expected_channel_id=CHANNEL, confirm_phrase=PHRASE_A)
        self.assertEqual(len(approval.calls), 0)

        api = FakeYouTube(snapshot(channel="UC" + "b" * 22))
        with self.assertRaisesRegex(unlist.UnlistRefused, "video_owned_by_different_channel"):
            unlist.execute_unlist(VIDEO_A, api, approval, expected_channel_id=CHANNEL, confirm_phrase=PHRASE_A)
        self.assertEqual(len(approval.calls), 0)

    def test_private_video_is_never_changed_and_already_unlisted_is_idempotent(self):
        api, approval = FakeYouTube(snapshot(privacy="private")), FakeApproval()
        with self.assertRaisesRegex(unlist.UnlistRefused, "video_not_public"):
            unlist.execute_unlist(VIDEO_A, api, approval, expected_channel_id=CHANNEL, confirm_phrase=PHRASE_A)
        self.assertNotIn("update_unlisted", [call[0] for call in api.calls])
        self.assertEqual(len(approval.calls), 0)

        api = FakeYouTube(snapshot(privacy="unlisted"))
        result = unlist.execute_unlist(VIDEO_A, api, approval, expected_channel_id=CHANNEL, confirm_phrase=PHRASE_A)
        self.assertEqual(result["status"], "already_unlisted")
        self.assertEqual(result["writes"], 0)
        self.assertEqual(len(approval.calls), 0)

    def test_changed_video_after_approval_requires_a_new_sha_bound_tap(self):
        api, approval = FakeYouTube(snapshot()), FakeApproval()
        api.change_before_second_read = True
        with self.assertRaisesRegex(unlist.UnlistRefused, "video_changed_after_approval"):
            unlist.execute_unlist(VIDEO_A, api, approval, expected_channel_id=CHANNEL, confirm_phrase=PHRASE_A)
        self.assertNotIn("update_unlisted", [call[0] for call in api.calls])

    def test_executor_update_uses_only_status_part_and_preserves_status_fields(self):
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

    def test_authenticated_youtube_account_must_own_resolved_handle(self):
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
        with self.assertRaisesRegex(unlist.UnlistRefused, "api_operation_not_allowed"):
            api._call("DELETE", "videos", {"id": VIDEO_A})
        with self.assertRaisesRegex(unlist.UnlistRefused, "api_operation_not_allowed"):
            api._call("POST", "videos", {"part": "snippet"}, {"id": VIDEO_A})

    def test_confirm_phrase_is_video_bound_and_aborts_before_any_call(self):
        for bad in (None, "", "UNLIST-CONFIRM", "unlist-confirm-" + VIDEO_A,
                    "UNLIST-CONFIRM-" + "abcdefghijk", PHRASE_B):
            with self.subTest(bad=bad):
                api, approval = FakeYouTube(snapshot()), FakeApproval()
                with self.assertRaisesRegex(unlist.UnlistRefused, "confirm_phrase_mismatch"):
                    unlist.execute_unlist(VIDEO_A, api, approval, expected_channel_id=CHANNEL,
                                          confirm_phrase=bad)
                # Aborted before any read, any owner ping and any write.
                self.assertEqual(api.calls, [])
                self.assertEqual(api.current.privacy_status, "public")
                self.assertEqual(len(approval.calls), 0)
        self.assertEqual(unlist.expected_confirm_phrase(VIDEO_A), PHRASE_A)
        self.assertEqual(unlist.dry_run_plan(VIDEO_B)["required_confirm_phrase"], PHRASE_B)
        with self.assertRaisesRegex(unlist.UnlistRefused, "video_not_allowlisted"):
            unlist.expected_confirm_phrase("abcdefghijk")

    def test_privacy_state_changes_only_after_tap_and_is_never_deleted(self):
        api = FakeYouTube(snapshot())
        observed = []

        class SpyApproval(FakeApproval):
            def approve(self, item, channel_id, digest, *, timeout):
                observed.append(("before", api.current.privacy_status))
                return super().approve(item, channel_id, digest, timeout=timeout)

        result = unlist.execute_unlist(VIDEO_A, api, SpyApproval(), expected_channel_id=CHANNEL,
                                       confirm_phrase=PHRASE_A)
        observed.append(("after", api.current.privacy_status))
        self.assertEqual(observed, [("before", "public"), ("after", "unlisted")])
        self.assertEqual(result["privacy_before"], "public")
        self.assertEqual(result["privacy_after"], "unlisted")
        self.assertNotIn("delete", json.dumps(result).lower())

    def test_no_tap_reports_unchanged_privacy_before_after(self):
        api, approval = FakeYouTube(snapshot()), FakeApproval(approved=False)
        result = unlist.execute_unlist(VIDEO_A, api, approval, expected_channel_id=CHANNEL,
                                       confirm_phrase=PHRASE_A, timeout=5)
        self.assertFalse(result["ok"])
        self.assertEqual(result["privacy_before"], "public")
        self.assertEqual(result["privacy_after"], "public")
        self.assertEqual(result["writes"], 0)

    def test_cli_requires_confirmation_phrase_before_execute(self):
        with patch.object(unlist, "_refresh_access_token",
                          side_effect=AssertionError("network/credential step reached")):
            with patch("sys.stderr", new_callable=__import__("io").StringIO):
                code = unlist.main([VIDEO_A, "--execute"])
        self.assertEqual(code, 2)
        with patch.object(unlist, "_refresh_access_token",
                          side_effect=AssertionError("network/credential step reached")):
            with patch("sys.stderr", new_callable=__import__("io").StringIO):
                code = unlist.main([VIDEO_A, "--execute", "--confirm", PHRASE_B])
        self.assertEqual(code, 2)
        self.assertEqual(unlist.main([VIDEO_A]), 0)
        self.assertEqual(unlist.main([VIDEO_B]), 0)

    def test_private_chat_and_credentials_fail_closed(self):
        with self.assertRaisesRegex(unlist.UnlistRefused, "telegram_private_owner_chat_required"):
            unlist.TelegramOwnerApproval("123456:Abcdef_123", "-100123")
        with self.assertRaisesRegex(unlist.UnlistRefused, "telegram_credentials_missing"):
            unlist.TelegramOwnerApproval("", "12345")
        with self.assertRaisesRegex(unlist.UnlistRefused, "expected_channel_id_invalid"):
            unlist.execute_unlist(VIDEO_A, FakeYouTube(snapshot()), FakeApproval(), expected_channel_id="bad", confirm_phrase=PHRASE_A)


if __name__ == "__main__":
    unittest.main()
