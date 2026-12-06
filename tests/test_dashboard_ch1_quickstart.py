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

    def test_release_renderer_rejects_reduced_or_duplicate_checkpoint_denominator(self):
        import shutil
        import subprocess
        from scripts import v1_release_evidence as meter
        node = shutil.which('node')
        if not node:
            self.skipTest('Node is required for real renderer execution')
        original = meter.review(ROOT)
        reduced = copy.deepcopy(original)
        reduced['checkpoints'] = [reduced['checkpoints'][0], reduced['checkpoints'][-1]]
        reduced['total'] = 2
        reduced['deployment_precheck']['required'] = 1
        reduced['measurement'].update(required=2, not_verified=2)
        duplicate = copy.deepcopy(original)
        duplicate['checkpoints'][1]['id'] = duplicate['checkpoints'][0]['id']
        phases = copy.deepcopy(original)
        phases['checkpoints'][1]['phase'] = 'post_cutover'
        phases['deployment_precheck']['required'] = 6
        unknown = copy.deepcopy(original)
        unknown['checkpoints'][0]['id'] = 'unrelated_check'
        swapped = copy.deepcopy(original)
        swapped['checkpoints'][0]['phase'], swapped['checkpoints'][-1]['phase'] = (
            swapped['checkpoints'][-1]['phase'], swapped['checkpoints'][0]['phase'])
        legacy = copy.deepcopy(original); legacy.pop('measurement')
        reordered = copy.deepcopy(original); reordered['checkpoints'].reverse()
        page = DASHBOARD.read_text(encoding='utf-8')
        code = page[page.index('  function hideRelease()'):page.index('  const text =')]
        harness = '''
const fs = require('fs');
const release = {hidden:true}, releaseScore = {}, deploymentPrecheck = {};
const releaseChecks = {replaceChildren(){}};
const document = {createElement(){return {};}};
''' + code + '''
const inputs = JSON.parse(fs.readFileSync(0, 'utf8'));
console.log(JSON.stringify(inputs.map(e => {renderRelease(e); return release.hidden;})));
'''
        result = subprocess.run([node, '-e', harness],
                                input=json.dumps([original, reduced, duplicate, phases, unknown, swapped, legacy, reordered]),
                                capture_output=True, text=True, timeout=10, check=True)
        self.assertEqual(json.loads(result.stdout), [False, True, True, True, True, True, False, False])

    def test_status_refresh_clears_stale_score_and_recovers_without_bypassing_lock(self):
        import shutil
        import subprocess
        node = shutil.which('node')
        if not node:
            self.skipTest('Node is required for real refresh execution')
        page = DASHBOARD.read_text(encoding='utf-8')
        code = page[page.index('  function showUnavailable('):page.index("  refresh.addEventListener('click'")]
        harness = '''
const assert = require('assert');
const release = {hidden:true}, releaseScore = {textContent:''};
const grid = {replaceChildren(){}, append(){}};
const errorEl = {}, statusEl = {}, timeEl = {}, refresh = {};
const extraElements = new Map();
const document = {
 createElement(){return {};},
 getElementById(id){
  if(!extraElements.has(id)) extraElements.set(id,{hidden:false,textContent:'',replaceChildren(){}});
  return extraElements.get(id);
 }
};
const window = {dashboardAccess:{hasToken:()=>true, headers:()=>({})}};
const refreshMs = 30000;
let timer=null, active=null, refreshAfter=false, locked=false, mode='ok', calls=0;
let schedules=0;
const setTimeout = (fn, ms) => {if(ms===refreshMs)schedules++; return 1;};
const clearTimeout = () => {};
function hideRelease(){release.hidden=true; releaseScore.textContent='';}
function render(){release.hidden=false; releaseScore.textContent='current score';}
async function fetch(url, options){
 calls++;
 assert.equal(options.cache,'no-store');
 assert.equal(options.credentials,'same-origin');
 if(mode==='network')throw new Error('synthetic network failure');
 return {status:mode==='locked'?403:200, ok:mode!=='locked', json:async()=>({})};
}
''' + code + '''
(async()=>{
 await refreshLivePanel(); assert.equal(release.hidden,false);
 mode='network'; await refreshLivePanel();
 assert.equal(release.hidden,true); assert.equal(releaseScore.textContent,'');
 assert.equal(statusEl.textContent,'UNAVAILABLE'); assert.equal(active,null);
 assert.equal(refresh.disabled,false); assert.equal(schedules,2);
 mode='ok'; await refreshLivePanel(); assert.equal(release.hidden,false);
 mode='locked'; await refreshLivePanel();
 assert.equal(release.hidden,true); assert.equal(statusEl.textContent,'LOCKED');
 const before=calls, scheduled=schedules;
 mode='ok'; await refreshLivePanel();
 assert.equal(calls,before); assert.equal(schedules,scheduled);
 assert.equal(release.hidden,true);
 console.log('PASS');
})().catch(e=>{console.error(e); process.exitCode=1;});
'''
        result = subprocess.run([node, '-e', harness], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'PASS')

    def test_release_score_consumes_explicit_measurement_without_inventing_completion(self):
        page = DASHBOARD.read_text(encoding='utf-8')
        self.assertIn('const measurement = evidence.measurement;', page)
        self.assertIn("measurement.id !== 'v1_release_evidence_coverage'", page)
        self.assertIn('measurement.percent !== 100 * verified / total', page)
        self.assertIn('measurement.required !== total', page)
        self.assertIn('measurement.verified !== verified', page)
        self.assertIn('measurement.not_verified !== total - verified', page)
        self.assertIn('measurement.functionality_completion_percent !== null', page)
        self.assertIn('measurement === undefined', page)
        self.assertIn('measuredPercent === null', page)
        self.assertIn('release-evidence coverage', page)

    def test_owner_inbox_malformed_shapes_never_crash_or_request_approval(self):
        from autopilot.server import Dashboard
        with tempfile.TemporaryDirectory() as td:
            app = object.__new__(Dashboard); app.root = Path(td)
            relatives = ('config/owner-operator-charter.json',
                         'toonbaazi/production/episodes/tb-s01e01/review-status.json',
                         'reports/production-gate.json', 'state/laptop-installation-status.json')
            for relative in relatives:
                path = app.root / relative; path.parent.mkdir(parents=True, exist_ok=True)
                for value in ([], 'malformed', 1, None, {'checks': []}):
                    with self.subTest(relative=relative, value=value):
                        path.write_text(json.dumps(value))
                        inbox = app.owner_approval_inbox()
                        self.assertEqual(inbox['action_now_count'], 0)
                        self.assertIs(inbox['contract_valid'], False)
                        self.assertIs(inbox['external_publish_authorized'], False)
                path.write_text('{}')
            charter = app.root / relatives[0]
            for document in ({'version': 1, 'boundaries': ['bad']},
                             {'version': 1, 'boundaries': {'publish': False}, 'approval_inbox_policy': ['bad']},
                             {'version': True, 'boundaries': {'publish': False}, 'approval_inbox_policy': {
                                 'show_only_decisions_requiring_owner_authority': True,
                                 'do_not_interrupt_owner_for_delegated_work': True,
                                 'blocked_items_are_not_actionable': True}}):
                with self.subTest(document=document):
                    charter.write_text(json.dumps(document))
                    inbox = app.owner_approval_inbox()
                    self.assertIs(inbox['contract_valid'], False)
                    self.assertEqual(inbox['action_now_count'], 0)

    def test_owner_inbox_rejects_ambiguous_or_oversized_contract(self):
        from autopilot.server import Dashboard
        with tempfile.TemporaryDirectory() as td:
            app = object.__new__(Dashboard); app.root = Path(td)
            path = app.root / 'config/owner-operator-charter.json'; path.parent.mkdir()
            valid = {'version': 1, 'boundaries': {'publish': False}, 'approval_inbox_policy': {
                'show_only_decisions_requiring_owner_authority': True,
                'do_not_interrupt_owner_for_delegated_work': True, 'blocked_items_are_not_actionable': True}}
            raw_valid = json.dumps(valid).encode()
            for raw in (raw_valid.replace(b'"version": 1', b'"version": 0, "version": 1'),
                        json.dumps({**valid, 'unused': 'x' * 128000}).encode(),
                        b'{"x":' + b'[' * 2000 + b'0' + b']' * 2000 + b'}'):
                with self.subTest(size=len(raw)):
                    path.write_bytes(raw)
                    inbox = app.owner_approval_inbox()
                    self.assertIs(inbox['contract_valid'], False)
                    self.assertEqual(inbox['action_now_count'], 0)
                    self.assertEqual(path.read_bytes(), raw)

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

    def test_dashboard_one_roof_status_and_authenticated_api_route(self):
        import socket
        import threading
        import urllib.error
        import urllib.request
        from http.server import HTTPServer
        from autopilot.server import Dashboard

        app = Dashboard(ROOT)
        roof = app.one_roof_status()
        self.assertIs(roof["ok"], True)
        self.assertIs(roof["contracts_valid"], True)
        self.assertIs(roof["publish_authorized"], False)
        self.assertIs(roof["trading_unlocked"], False)
        self.assertTrue(all(roof["runtime_24x7_templates"].values()))
        self.assertEqual(roof["no_laptop_24x7"]["schema"], "NO_LAPTOP_24X7_READINESS_V1")
        self.assertEqual(roof["no_laptop_24x7"]["total"], 10)

        html = (ROOT / "dashboard/index.html").read_text(encoding="utf-8")
        self.assertIn("oneRoofPanel", html)
        self.assertIn("renderOneRoof", html)
        self.assertIn("no_laptop_24x7", html)

        # Verify /api/one-roof refuses unauthenticated calls and succeeds with token
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        captured_server = []
        orig_init = HTTPServer.__init__

        def capturing_init(srv_self, *a, **kw):
            orig_init(srv_self, *a, **kw)
            captured_server.append(srv_self)

        with unittest.mock.patch("http.server.HTTPServer.__init__", capturing_init):
            t = threading.Thread(target=app.serve, args=("127.0.0.1", port), daemon=True)
            t.start()
            for _ in range(50):
                if captured_server:
                    break
                import time
                time.sleep(0.02)
        try:
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/one-roof", timeout=5)
            self.assertEqual(ctx.exception.code, 403)

            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/one-roof",
                headers={"X-Control-Token": app.token},
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                payload = json.loads(resp.read().decode("utf-8"))
            self.assertIs(payload["ok"], True)
            self.assertIs(payload["publish_authorized"], False)
        finally:
            if captured_server:
                captured_server[0].shutdown()
                captured_server[0].server_close()

    def test_main_cli_one_roof_command_runs_read_only(self):
        import subprocess
        import sys
        proc = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), "one-roof", "--json"],
            capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertIs(doc["contracts_valid"], True)
        self.assertIs(doc["publish_authorized"], False)
        self.assertIs(doc["trading_unlocked"], False)
        self.assertEqual(doc["external_network_calls"], 0)


if __name__ == "__main__":
    unittest.main()
