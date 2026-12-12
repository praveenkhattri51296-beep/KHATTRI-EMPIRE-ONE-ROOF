"""Tests for the per-video Telegram approval gate (scripts/ch1_telegram_publish_gate.py)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from scripts import ch1_telegram_publish_gate as gate

VIDEO_A = "a" * 64
VIDEO_B = "b" * 64
OWNER_CHAT_ID = "123456789"
STRANGER_CHAT_ID = "999999999"
TOKEN = "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"


def _send_message_result(message_id: int = 1) -> dict:
    return {"ok": True, "result": {"message_id": message_id, "chat": {"id": int(OWNER_CHAT_ID)}}}


def _callback_update(update_id: int, data: str, chat_id: str, callback_id: str = "cb1") -> dict:
    return {
        "update_id": update_id,
        "callback_query": {
            "id": callback_id,
            "data": data,
            "from": {"id": 1},
            "message": {"chat": {"id": int(chat_id)}},
        },
    }


def _owner_open():
    """Open the owner publish lock for cases about the auto-approve switch.

    The switch now yields to the lock (see auto_approve_enabled). The shipped
    LOCKED state is pinned by tests/test_owner_publish_lock.py and by
    test_the_switch_yields_to_the_owner_lock below; without this patch every
    switch test below would stop at the lock instead of testing the switch.
    """
    from scripts import owner_publish_lock
    return mock.patch.object(
        owner_publish_lock, "evaluate",
        return_value={"authorized": True, "state": "OWNER_AUTHORIZED", "reason": None},
    )


class Ch1TelegramPublishGateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = mock.patch.object(gate, "STATE_PATH", Path(self.id().replace(":", "_") + ".state.json"))
        self._tmp.start()
        self.addCleanup(self._tmp.stop)
        self.addCleanup(lambda: gate.STATE_PATH.unlink(missing_ok=True))

    def test_request_approval_sends_inline_buttons_and_records_pending(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()) as sent:
            ok = gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A,
                                        title="Ep 1", description_preview="hook line")
        self.assertTrue(ok)
        call = sent.call_args
        self.assertEqual(call.args[1], "sendMessage")
        payload = call.args[2]
        buttons = payload["reply_markup"]["inline_keyboard"][0]
        self.assertEqual(buttons[0]["callback_data"], f"ch1_approve:{VIDEO_A}")
        self.assertEqual(buttons[1]["callback_data"], f"ch1_reject:{VIDEO_A}")
        state = json.loads(gate.STATE_PATH.read_text())
        self.assertEqual(state["requests"][VIDEO_A]["status"], "pending")
        self.assertFalse(gate.is_approved(VIDEO_A))

    def test_duplicate_request_for_same_hash_does_not_resend(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()) as sent:
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        self.assertEqual(sent.call_count, 1)

    def test_owner_approve_tap_marks_approved_and_unlocks_is_approved(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")

        updates = {"ok": True, "result": [_callback_update(1, f"ch1_approve:{VIDEO_A}", OWNER_CHAT_ID)]}
        with mock.patch.object(gate, "_telegram_call", return_value=updates):
            changed = gate.poll_approvals(TOKEN, OWNER_CHAT_ID)
        self.assertEqual(changed, 1)
        self.assertTrue(gate.is_approved(VIDEO_A))

    def test_owner_reject_tap_keeps_is_approved_false(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        updates = {"ok": True, "result": [_callback_update(1, f"ch1_reject:{VIDEO_A}", OWNER_CHAT_ID)]}
        with mock.patch.object(gate, "_telegram_call", return_value=updates):
            gate.poll_approvals(TOKEN, OWNER_CHAT_ID)
        self.assertFalse(gate.is_approved(VIDEO_A))

    def test_tap_from_a_different_chat_is_ignored(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        updates = {"ok": True, "result": [_callback_update(1, f"ch1_approve:{VIDEO_A}", STRANGER_CHAT_ID)]}
        with mock.patch.object(gate, "_telegram_call", return_value=updates):
            changed = gate.poll_approvals(TOKEN, OWNER_CHAT_ID)
        self.assertEqual(changed, 0)
        self.assertFalse(gate.is_approved(VIDEO_A))

    def test_approval_for_one_video_never_approves_a_different_video(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        updates = {"ok": True, "result": [_callback_update(1, f"ch1_approve:{VIDEO_A}", OWNER_CHAT_ID)]}
        with mock.patch.object(gate, "_telegram_call", return_value=updates):
            gate.poll_approvals(TOKEN, OWNER_CHAT_ID)
        self.assertTrue(gate.is_approved(VIDEO_A))
        self.assertFalse(gate.is_approved(VIDEO_B))

    def test_consumed_approval_cannot_be_reused(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        updates = {"ok": True, "result": [_callback_update(1, f"ch1_approve:{VIDEO_A}", OWNER_CHAT_ID)]}
        with mock.patch.object(gate, "_telegram_call", return_value=updates):
            gate.poll_approvals(TOKEN, OWNER_CHAT_ID)
        self.assertTrue(gate.is_approved(VIDEO_A))
        gate.mark_consumed(VIDEO_A)
        self.assertFalse(gate.is_approved(VIDEO_A))

    def test_expired_pending_request_cannot_be_approved_late(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        state = json.loads(gate.STATE_PATH.read_text())
        state["requests"][VIDEO_A]["requested_at"] = 0  # far in the past
        gate.STATE_PATH.write_text(json.dumps(state))
        updates = {"ok": True, "result": [_callback_update(1, f"ch1_approve:{VIDEO_A}", OWNER_CHAT_ID)]}
        with mock.patch.object(gate, "_telegram_call", return_value=updates):
            gate.poll_approvals(TOKEN, OWNER_CHAT_ID)
        self.assertFalse(gate.is_approved(VIDEO_A))

    def test_malformed_callback_data_is_ignored(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        updates = {"ok": True, "result": [_callback_update(1, "not_a_real_action:" + VIDEO_A, OWNER_CHAT_ID)]}
        with mock.patch.object(gate, "_telegram_call", return_value=updates):
            changed = gate.poll_approvals(TOKEN, OWNER_CHAT_ID)
        self.assertEqual(changed, 0)

    def test_is_approved_rejects_non_hash_input(self):
        self.assertFalse(gate.is_approved("not-a-sha256"))
        self.assertFalse(gate.is_approved(""))

    def test_pending_video_is_not_approved_without_the_auto_approve_switch(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        self.assertFalse(gate.is_approved(VIDEO_A))

    def test_auto_approve_switch_off_by_default_even_with_garbage_value(self):
        with mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: "nope"}, clear=False):
            with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
                gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
            self.assertFalse(gate.is_approved(VIDEO_A))

    def test_auto_approve_switch_on_approves_a_pending_video_without_a_tap(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        with _owner_open(), mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: "true"}, clear=False):
            self.assertTrue(gate.is_approved(VIDEO_A))
        state = json.loads(gate.STATE_PATH.read_text())
        self.assertEqual(state["requests"][VIDEO_A]["status"], "approved")
        self.assertTrue(state["requests"][VIDEO_A]["auto_approved"])

    def test_auto_approve_switch_still_respects_consumed_and_unknown_hashes(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        with _owner_open(), mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: "true"}, clear=False):
            self.assertTrue(gate.is_approved(VIDEO_A))
            gate.mark_consumed(VIDEO_A)
            self.assertFalse(gate.is_approved(VIDEO_A))  # already used once
            self.assertFalse(gate.is_approved(VIDEO_B))  # never requested at all

    def test_auto_approve_enabled_is_a_public_function_other_modules_can_call(self):
        """ch1_daily_autopilot.publish_approved() calls this directly (not
        only indirectly through is_approved()) so a separate GitHub Actions
        job that restored only the producer's manifest/video artifact --
        and never that producer job's own local approval-gate state file --
        can still correctly auto-publish when the owner's switch is on."""
        with mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: ""}, clear=False):
            self.assertFalse(gate.auto_approve_enabled())
        with _owner_open(), mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: "true"}, clear=False):
            self.assertTrue(gate.auto_approve_enabled())

    def test_the_switch_yields_to_the_owner_lock(self):
        """Switch on + lock LOCKED is not an approval.

        The switch is a GitHub Actions variable with no reviewable record, and it
        was confirmed live as AUTOAPPROVE=true while the owner had said no public
        publishing. The lock is the reviewed decision, so it wins.
        """
        with mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: "true"}, clear=False):
            self.assertFalse(gate.auto_approve_enabled())

    def test_an_unreadable_lock_is_not_an_approval(self):
        from scripts import owner_publish_lock
        with _owner_open(), mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: "true"}, clear=False), \
                mock.patch.object(owner_publish_lock, "evaluate", side_effect=RuntimeError("boom")):
            self.assertFalse(gate.auto_approve_enabled())

    def test_notify_sends_a_plain_message_with_no_buttons(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()) as sent:
            gate.notify(TOKEN, OWNER_CHAT_ID, "Published: Ep 1")
        call = sent.call_args
        self.assertEqual(call.args[1], "sendMessage")
        self.assertNotIn("reply_markup", call.args[2])
        self.assertEqual(call.args[2]["text"], "Published: Ep 1")

    def test_network_failure_on_request_returns_false_and_records_nothing(self):
        with mock.patch.object(gate, "_telegram_call", return_value=None):
            ok = gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        self.assertFalse(ok)
        self.assertFalse(gate.STATE_PATH.exists())

    def test_resend_stale_pending_does_nothing_for_fresh_request(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()) as sent:
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
            sent.reset_mock()
            resent = gate.resend_stale_pending(TOKEN, OWNER_CHAT_ID)
        self.assertEqual(resent, 0)
        self.assertEqual(sent.call_count, 0)

    def test_resend_stale_pending_resends_and_resets_clock_for_owner_who_forgot(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result(message_id=1)):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="hook")
        state = json.loads(gate.STATE_PATH.read_text())
        state["requests"][VIDEO_A]["requested_at"] = 0  # owner went quiet long ago
        gate.STATE_PATH.write_text(json.dumps(state))

        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result(message_id=2)) as sent:
            resent = gate.resend_stale_pending(TOKEN, OWNER_CHAT_ID)
        self.assertEqual(resent, 1)
        self.assertEqual(sent.call_count, 1)
        payload = sent.call_args.args[2]
        buttons = payload["reply_markup"]["inline_keyboard"][0]
        self.assertEqual(buttons[0]["callback_data"], f"ch1_approve:{VIDEO_A}")

        state = json.loads(gate.STATE_PATH.read_text())
        record = state["requests"][VIDEO_A]
        self.assertEqual(record["status"], "pending")  # still just an ask, not an approval
        self.assertGreater(record["requested_at"], 0)
        self.assertEqual(record["message_id"], 2)

    def test_resend_then_late_owner_tap_now_approves_instead_of_expiring(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result(message_id=1)):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        state = json.loads(gate.STATE_PATH.read_text())
        state["requests"][VIDEO_A]["requested_at"] = 0
        gate.STATE_PATH.write_text(json.dumps(state))

        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result(message_id=2)):
            resent = gate.resend_stale_pending(TOKEN, OWNER_CHAT_ID)
        self.assertEqual(resent, 1)

        updates = {"ok": True, "result": [_callback_update(1, f"ch1_approve:{VIDEO_A}", OWNER_CHAT_ID)]}
        with mock.patch.object(gate, "_telegram_call", return_value=updates):
            gate.poll_approvals(TOKEN, OWNER_CHAT_ID)
        self.assertTrue(gate.is_approved(VIDEO_A))

    def test_resend_stale_pending_ignores_approved_and_rejected_records(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        updates = {"ok": True, "result": [_callback_update(1, f"ch1_approve:{VIDEO_A}", OWNER_CHAT_ID)]}
        with mock.patch.object(gate, "_telegram_call", return_value=updates):
            gate.poll_approvals(TOKEN, OWNER_CHAT_ID)
        state = json.loads(gate.STATE_PATH.read_text())
        state["requests"][VIDEO_A]["requested_at"] = 0
        gate.STATE_PATH.write_text(json.dumps(state))

        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()) as sent:
            resent = gate.resend_stale_pending(TOKEN, OWNER_CHAT_ID)
        self.assertEqual(resent, 0)
        self.assertEqual(sent.call_count, 0)

    # --- record_auto_approval(): the Owner's switch, recorded cross-runner ---
    # (runbook section 11.2 -- the ch1-publish-approved.yml poller restores the
    # producer's video+manifest artifact but never the producer's local approval
    # state, so the orchestrator records the standing auto-approve decision for
    # the exact sha it is about to publish instead of letting the publisher's
    # untouched is_approved() chokepoint refuse every restored video.)

    def test_is_approved_still_refuses_a_hash_with_no_record_even_with_the_switch_on(self):
        """The chokepoint itself never blanket-approves unknown hashes -- only
        record_auto_approval() (called for the exact manifest sha about to be
        published) may create the record, and only with the switch on."""
        with _owner_open(), mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: "true"}, clear=False):
            self.assertFalse(gate.is_approved(VIDEO_A))
        self.assertFalse(gate.STATE_PATH.exists())

    def test_record_auto_approval_is_a_noop_while_the_switch_is_off(self):
        with mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: ""}, clear=False):
            self.assertFalse(gate.record_auto_approval(VIDEO_A, "Ep 1"))
        self.assertFalse(gate.STATE_PATH.exists())
        self.assertFalse(gate.is_approved(VIDEO_A))

    def test_record_auto_approval_records_a_single_use_approval_for_a_hash_with_no_record(self):
        with _owner_open(), mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: "true"}, clear=False):
            self.assertTrue(gate.record_auto_approval(VIDEO_A, "Ep 1"))
        self.assertTrue(gate.is_approved(VIDEO_A))
        state = json.loads(gate.STATE_PATH.read_text())
        record = state["requests"][VIDEO_A]
        self.assertEqual(record["status"], "approved")
        self.assertTrue(record["auto_approved"])
        self.assertFalse(record["consumed"])
        gate.mark_consumed(VIDEO_A)
        self.assertFalse(gate.is_approved(VIDEO_A))  # single-use still holds

    def test_record_auto_approval_rejects_non_hash_input(self):
        with _owner_open(), mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: "true"}, clear=False):
            self.assertFalse(gate.record_auto_approval("not-a-sha256", "Ep 1"))
            self.assertFalse(gate.record_auto_approval("", "Ep 1"))
        self.assertFalse(gate.STATE_PATH.exists())

    def test_record_auto_approval_never_overrides_a_rejected_decision(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        state = json.loads(gate.STATE_PATH.read_text())
        state["requests"][VIDEO_A]["status"] = "rejected"
        gate.STATE_PATH.write_text(json.dumps(state))
        with _owner_open(), mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: "true"}, clear=False):
            self.assertFalse(gate.record_auto_approval(VIDEO_A, "Ep 1"))
            self.assertFalse(gate.is_approved(VIDEO_A))
        state = json.loads(gate.STATE_PATH.read_text())
        self.assertEqual(state["requests"][VIDEO_A]["status"], "rejected")

    def test_record_auto_approval_never_resurrects_a_consumed_approval(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_B, title="Ep 2", description_preview="x")
        with _owner_open(), mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: "true"}, clear=False):
            self.assertTrue(gate.is_approved(VIDEO_B))
            gate.mark_consumed(VIDEO_B)
            self.assertFalse(gate.record_auto_approval(VIDEO_B, "Ep 2"))
        state = json.loads(gate.STATE_PATH.read_text())
        self.assertTrue(state["requests"][VIDEO_B]["consumed"])
        self.assertFalse(gate.is_approved(VIDEO_B))

    def test_record_auto_approval_leaves_a_real_owner_tap_record_alone(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        updates = {"ok": True, "result": [_callback_update(1, f"ch1_approve:{VIDEO_A}", OWNER_CHAT_ID)]}
        with mock.patch.object(gate, "_telegram_call", return_value=updates):
            gate.poll_approvals(TOKEN, OWNER_CHAT_ID)
        before = json.loads(gate.STATE_PATH.read_text())["requests"][VIDEO_A]
        with _owner_open(), mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: "true"}, clear=False):
            self.assertTrue(gate.record_auto_approval(VIDEO_A, "Ep 1"))
        after = json.loads(gate.STATE_PATH.read_text())["requests"][VIDEO_A]
        self.assertNotIn("auto_approved", after)  # the tap's record is untouched
        self.assertEqual(after, before)
        self.assertTrue(gate.is_approved(VIDEO_A))

    def test_record_auto_approval_promotes_a_stale_pending_request(self):
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        with _owner_open(), mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: "true"}, clear=False):
            self.assertTrue(gate.record_auto_approval(VIDEO_A, "Ep 1"))
        state = json.loads(gate.STATE_PATH.read_text())
        self.assertEqual(state["requests"][VIDEO_A]["status"], "approved")
        self.assertTrue(state["requests"][VIDEO_A]["auto_approved"])
        self.assertTrue(gate.is_approved(VIDEO_A))

    def test_is_published_reads_the_consumed_ledger(self):
        """Runbook section 11.2 cross-run dedup: a consumed record means an
        earlier run already uploaded these exact bytes; is_published() is the
        ledger query the poller checks before re-attempting anything."""
        self.assertFalse(gate.is_published(VIDEO_A))  # no record at all
        self.assertFalse(gate.is_published("not-a-sha256"))
        with mock.patch.object(gate, "_telegram_call", return_value=_send_message_result()):
            gate.request_approval(TOKEN, OWNER_CHAT_ID, video_sha256=VIDEO_A, title="Ep 1", description_preview="x")
        self.assertFalse(gate.is_published(VIDEO_A))  # pending != published
        updates = {"ok": True, "result": [_callback_update(1, f"ch1_approve:{VIDEO_A}", OWNER_CHAT_ID)]}
        with mock.patch.object(gate, "_telegram_call", return_value=updates):
            gate.poll_approvals(TOKEN, OWNER_CHAT_ID)
        self.assertFalse(gate.is_published(VIDEO_A))  # approved but not uploaded yet
        gate.mark_consumed(VIDEO_A)
        self.assertTrue(gate.is_published(VIDEO_A))   # consumed == already out
        # the ledger is switch-independent
        with mock.patch.dict("os.environ", {gate.AUTO_APPROVE_ENV: ""}, clear=False):
            self.assertTrue(gate.is_published(VIDEO_A))


if __name__ == "__main__":
    unittest.main()
