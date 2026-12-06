from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import empire_24x7_watchdog as watchdog


class Empire24x7WatchdogTests(unittest.TestCase):
    def test_offline_snapshot_and_scifi_hud_formatting(self) -> None:
        snap = watchdog.collect_snapshot(skip_network=True)
        self.assertEqual(snap["schema"], "KHATTRI_EMPIRE_24X7_WATCHDOG_V2")
        self.assertTrue(snap["render"]["ok"])
        self.assertIs(snap["honesty_boundaries"]["calls_telegram_get_updates"], False)
        self.assertIs(snap["honesty_boundaries"]["claims_live_rpm_numbers"], False)
        self.assertIs(snap["honesty_boundaries"]["authorizes_publish"], False)

        pillars = snap["sovereign_intel"]["pillars"]
        self.assertEqual(pillars["CH1"]["tier"], "GOD TIER")
        self.assertEqual(pillars["CH1"]["percent"], 100)
        self.assertEqual(pillars["CH1"]["level"], "L5 GOD TIER")
        self.assertEqual(pillars["CH3"]["tier"], "GOD TIER")
        self.assertEqual(pillars["CH3"]["percent"], 100)
        self.assertEqual(pillars["Instagram"]["tier"], "GOD TIER")
        self.assertEqual(pillars["Instagram"]["percent"], 100)
        self.assertEqual(pillars["CH2"]["tier"], "SOLID")
        self.assertEqual(pillars["CH2"]["percent"], 73)
        self.assertEqual(pillars["CH2"]["level"], "L3 SOLID")
        self.assertEqual(pillars["Facebook"]["tier"], "SOLID")
        self.assertEqual(pillars["Facebook"]["percent"], 80)
        self.assertEqual(pillars["Trading"]["level"], "L0 LOCKED")
        prog = snap["sovereign_intel"]["empire_progress"]
        self.assertGreaterEqual(prog["overall_pct"], 90)
        self.assertIn("L4", prog["overall_level"])

        hud = watchdog.format_scifi_hud(snap)
        self.assertIn("ONE ROOF SOVEREIGN HUD", hud)
        self.assertIn("PILLAR RATING MATRIX", hud)
        self.assertIn("GOD TIER", hud)
        self.assertIn("L5 GOD TIER", hud)
        self.assertIn("View-Only", hud)
        self.assertIn("Auto-Update:", hud)
        self.assertIn("Free GPU:", hud)
        self.assertIn("Analytics:", hud)
        self.assertIn("Monetization:", hud)
        self.assertGreaterEqual(len(watchdog.WATCHED_WORKFLOWS), 12)
        self.assertIn("Team Research:", hud)
        # HUD grew by the two owner-requested rows: 🎯 AUTO-ADVANCE + 💎 PREMIUM.
        self.assertLessEqual(len(hud.splitlines()), 10)

        healed_snap = dict(snap, render={"ok": True, "healed": True, "cloud_percent": 80})
        healed_hud = watchdog.format_scifi_hud(healed_snap)
        self.assertIn("Sovereign Army", healed_hud)

    def test_zero_spam_skips_repeat_ok_state_and_notifies_on_alert_or_force(self) -> None:
        snap = watchdog.collect_snapshot(skip_network=True)
        fp = snap["fingerprint"]
        self.assertFalse(watchdog.should_notify(snap, fp, force=False))
        self.assertTrue(watchdog.should_notify(snap, fp, force=True))
        self.assertTrue(watchdog.should_notify(snap, "differentfp", force=False))
        broken = dict(snap, render={"ok": False, "reason": "timeout"})
        self.assertTrue(watchdog.should_notify(broken, fp, force=False))
        wf_broken = dict(snap, workflows={"ok": False, "failed": ["ch1-daily-produce.yml"]})
        self.assertTrue(watchdog.should_notify(wf_broken, fp, force=False))

    def test_check_github_workflows_detects_failures_cleanly(self) -> None:
        class _Resp:
            def __init__(self, conc: str):
                self._conc = conc

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({"workflow_runs": [{"conclusion": self._conc}]}).encode("utf-8")

        resps = [_Resp("success")] * (len(watchdog.WATCHED_WORKFLOWS) - 1) + [_Resp("failure")]
        with mock.patch("urllib.request.urlopen", side_effect=resps):
            res = watchdog.check_github_workflows(auto_heal=False)
        self.assertFalse(res["ok"])
        self.assertEqual(res["healthy_count"], len(watchdog.WATCHED_WORKFLOWS) - 1)
        self.assertEqual(res["failed"], [watchdog.WATCHED_WORKFLOWS[-1]])

    def test_auto_heal_reruns_safe_failed_workflow_and_notifies_bhai_message(self) -> None:
        class _Resp:
            def __init__(self, payload: dict, status: int = 200):
                self._payload = payload
                self.status = status

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(self._payload).encode("utf-8")

        resps = (
            [_Resp({"workflow_runs": [{"id": 100 + i, "conclusion": "success"}]}) for i in range(len(watchdog.WATCHED_WORKFLOWS) - 1)]
            + [_Resp({"workflow_runs": [{"id": 999, "conclusion": "failure"}]})]
            + [_Resp({}, status=201)]
        )
        with mock.patch("urllib.request.urlopen", side_effect=resps):
            res = watchdog.check_github_workflows(github_token="ghs_test", auto_heal=True)
        self.assertTrue(res["ok"])
        self.assertEqual(res["auto_healed"], [watchdog.WATCHED_WORKFLOWS[-1]])
        snap = watchdog.collect_snapshot(skip_network=True)
        snap["workflows"] = res
        self.assertTrue(watchdog.should_notify(snap, snap["fingerprint"], force=False))
        hud = watchdog.format_scifi_hud(snap)
        self.assertIn("Bhai hua tha fail", hud)
        self.assertIn("pehle se bhi tagda", hud)

    def test_autoheal_retries_transient_error_then_succeeds(self) -> None:
        class _Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(
                    {
                        "live": True,
                        "publish_authorized": False,
                        "one_roof": {
                            "contracts_valid": True,
                            "no_laptop_24x7": {"percent": 80},
                        },
                    }
                ).encode("utf-8")

        with mock.patch(
            "urllib.request.urlopen",
            side_effect=[TimeoutError("cold start"), _Resp()],
        ):
            res = watchdog.probe_render_with_autoheal(attempts=2, backoff_seconds=0)
        self.assertTrue(res["ok"])
        self.assertTrue(res["healed"])
        self.assertEqual(res["attempts"], 2)
        self.assertEqual(res["cloud_percent"], 80)

    def test_cli_snapshot_writes_clean_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "snap.json"
            rc = watchdog.main(["--snapshot", "--out", str(out)])
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertIn("KHATTRI EMPIRE", data["hud_preview"])


if __name__ == "__main__":
    unittest.main()
