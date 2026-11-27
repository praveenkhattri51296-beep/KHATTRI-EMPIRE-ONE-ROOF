"""Source-only checks: historical packages are not read or opened."""
import copy
import json
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard/index.html"


class DownloadControls(HTMLParser):
    def __init__(self):
        super().__init__()
        self.controls = {}
        self.links = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "a" and "href" in values:
            self.links.append(values["href"])
        if values.get("id") in {"downloadCh1V10", "downloadOwnerSafeArchive", "floatingCh1Download"}:
            self.controls.setdefault(values["id"], []).append((tag, values))


class DashboardCh1QuickStartTests(unittest.TestCase):
    def test_historical_download_controls_are_visibly_held_not_clickable(self):
        page = DASHBOARD.read_text(encoding="utf-8")
        self.assertTrue('id="ch1QuickStart"' in page, "quickstart section absent")
        self.assertTrue("PACKAGE DOWNLOAD HOLD" in page, "hold label absent")
        self.assertTrue("historical package downloads are held" in page, "hold explanation absent")
        parser = DownloadControls()
        parser.feed(page)
        self.assertEqual(set(parser.controls), {"downloadCh1V10", "downloadOwnerSafeArchive", "floatingCh1Download"})
        for name, controls in parser.controls.items():
            with self.subTest(name=name):
                self.assertEqual(len(controls), 1)
                tag, attrs = controls[0]
                self.assertEqual(tag, "span")
                self.assertEqual(attrs.get("aria-disabled"), "true")
                self.assertNotIn("href", attrs)
        blocked = {"/downloads/ch1-verifier-v10.zip", "/downloads/owner-safe-archive-v1.zip"}
        self.assertTrue(all(urlsplit(link).path not in blocked for link in parser.links), "package download link is active")

    def test_server_holds_both_explicit_historical_downloads(self):
        source = (ROOT / "autopilot/server.py").read_text(encoding="utf-8")
        self.assertIn('"/downloads/ch1-verifier-v10.zip"', source)
        self.assertIn('"/downloads/owner-safe-archive-v1.zip"', source)
        self.assertIn('return self.send_json({"error": "package download held"}, 403)', source)
        self.assertNotIn("safe_downloads = {", source)

    def test_old_quickstart_details_are_labeled_historical_not_instructions_to_run(self):
        page = DASHBOARD.read_text(encoding="utf-8")
        self.assertTrue("Historical instructions — reference only, do not run" in page, "history label absent")
        self.assertTrue("youtube.readonly" in page, "historical context absent")
        self.assertTrue("27de0bf9c83b6d72f2f3073781ada46140e4d9f78c6c13edb7ad611dfeea4860" in page, "historical hash absent")
        self.assertTrue("Historical hash is not proof of package safety" in page, "hash warning absent")
        self.assertFalse("file://" in page, "local file URL present")

    def test_live_systems_panel_refreshes_authenticated_json_and_fails_honestly(self):
        page = DASHBOARD.read_text(encoding="utf-8")
        self.assertIn('id="refreshLivePanel"', page)
        self.assertIn("/api/status?refresh=${Date.now()}", page)
        self.assertIn("cache: 'no-store'", page)
        self.assertIn("Cannot confirm the dashboard status service. Retrying automatically.", page)
        self.assertIn("LOCKED — enter the current dashboard process token.", page)
        self.assertIn('id="releaseEvidenceScore"', page)
        self.assertIn('id="deploymentPrecheck"', page)
        self.assertIn('Cutover and 24×7 operation are checked after rollout.', page)
        self.assertIn('data.v1_release_evidence', page)
        self.assertIn('setTimeout(refreshLivePanel, refreshMs)', page)
        self.assertIn("window.addEventListener('online', refreshLivePanel)", page)
        self.assertIn("if (active) return; // Never overlap requests.", page)
        self.assertEqual(page.count('/api/status?refresh='), 1)
        self.assertIn("Not reported", page)
        self.assertIn("LOCAL API RESPONSE · SNAPSHOTS", page)
        self.assertIn("local configuration or stored snapshots—not live Drive/Dropbox connections", page)
        self.assertNotIn("http://127.0.0.1:8090", page)
        self.assertNotIn("LIVE — :8090", page)
        self.assertNotIn("CONNECTED · FRESH RESPONSE", page)
        for category, icon in (("Security", "🛡️"), ("Bridges", "⚡"),
                               ("Core", "💪🏻"), ("YouTube", "🎬"),
                               ("Trading", "📈"), ("Standby", "⏳")):
            with self.subTest(category=category):
                self.assertIn(f"{category}: ['{icon}'", page)

    def test_pillar_snapshot_names_sources_and_locked_states_honestly(self):
        from autopilot.server import Dashboard

        app = object.__new__(Dashboard)
        app.root = ROOT
        snapshot = app.pillar_status_snapshot({"status": "ok", "created_at": "2026-11-24T00:00:00Z"})
        self.assertTrue(snapshot["read_only"])
        self.assertFalse(snapshot["cloud_connectors_refreshed"])
        self.assertFalse(snapshot["trading_connected"])
        rows = {row["name"]: row for row in snapshot["pillars"]}
        self.assertEqual(rows["Control-plane run"]["status"], "ok")
        self.assertEqual(rows["CH1 scheduled slots"]["status"], "HELD_NO_AUTHORIZED_SLOT")
        self.assertEqual(rows["CH2 Toonbaazi standby"]["status"], "PRE_STAGED_NOT_AUTHORIZED")
        self.assertEqual(rows["Instagram standby"]["status"], "PRE_STAGED_NOT_AUTHORIZED")
        self.assertEqual(rows["Facebook standby"]["status"], "PRE_STAGED_NOT_AUTHORIZED")
        self.assertEqual(rows["Trading status"]["status"], "NOT_CONNECTED_BY_POLICY")
        self.assertIn("stored local snapshot", rows["Security & storage snapshot"]["source"])
        self.assertIn("not a live connector refresh", snapshot["stored_cloud_snapshot"]["note"])


    def test_static_claims_and_mismatches_stay_held_not_owner_requests(self):
        from autopilot.server import Dashboard

        baseline = json.loads((ROOT / "config/ch1-youtube-launch-schedule.json").read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            app = object.__new__(Dashboard)
            app.root = Path(tmp)
            config = app.root / "config"
            config.mkdir()
            (config / "owner-operator-charter.json").write_text(json.dumps({
                "version": 1,
                "boundaries": {"operator_can_publish_externally": False},
                "approval_inbox_policy": {
                    "show_only_decisions_requiring_owner_authority": True,
                    "do_not_interrupt_owner_for_delegated_work": True,
                    "blocked_items_are_not_actionable": True,
                },
            }), encoding="utf-8")
            schedule = config / "ch1-youtube-launch-schedule.json"
            for case in ("raw_flags", "staging_safety", "invalid_schedule"):
                with self.subTest(case=case):
                    fixture = copy.deepcopy(baseline)
                    expected = {
                        "CH1 scheduled slots": "HELD_NO_AUTHORIZED_SLOT",
                        "CH2 Toonbaazi standby": "PRE_STAGED_NOT_AUTHORIZED",
                        "Instagram standby": "PRE_STAGED_NOT_AUTHORIZED",
                        "Facebook standby": "PRE_STAGED_NOT_AUTHORIZED",
                    }
                    if case == "raw_flags":
                        fixture["slots"][0]["publish_authorized"] = True
                        platform = fixture["cross_platform_staging"]["platforms"]
                        platform["CH2"]["queue_status"] = "OWNER_OFFLINE_PUBLISH_AUTHORIZED"
                        platform["Instagram"]["auto_upload_enabled"] = True
                        platform["Facebook"]["time_slot"]["publish_authorized"] = True
                        expected = dict.fromkeys(expected, "HELD_UNVERIFIED_PUBLISH_CLAIM")
                    elif case == "staging_safety":
                        fixture["cross_platform_staging"]["safety"]["scheduler_active"] = True
                        expected.update({key: "HELD_UNVERIFIED_PUBLISH_CLAIM" for key in expected
                                         if key != "CH1 scheduled slots"})
                    else:
                        fixture = []
                        expected = dict.fromkeys(expected, "NOT_REPORTED")
                        expected["CH1 scheduled slots"] = "HELD_SCHEDULE_UNAVAILABLE"
                    schedule.write_text(json.dumps(fixture), encoding="utf-8")
                    snapshot = app.pillar_status_snapshot()
                    rows = {row["name"]: row for row in snapshot["pillars"]}
                    for name, state in expected.items():
                        self.assertEqual(rows[name]["status"], state)
                    self.assertEqual(rows["CH1 scheduled slots"]["authorized_slots"], 0)
                    self.assertFalse(snapshot["publish_authority_verified"])
                    inbox = app.owner_approval_inbox()
                    self.assertTrue(inbox["contract_valid"])
                    self.assertEqual(inbox["action_now"], [])
                    self.assertFalse(inbox["external_publish_authorized"])


if __name__ == "__main__":
    unittest.main()
