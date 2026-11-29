"""v11.40 hard core proof: fast sidecars, tight supervision, manifest, paper gates."""
import json
import tempfile
import unittest
from pathlib import Path

from deployment.ch1_ch2_worker import worker

ROOT = Path(__file__).resolve().parents[1]


class ExtremeCoreTests(unittest.TestCase):
    def test_sidecars_and_supervisor_use_fast_proven_cadence(self):
        table = {title: tail for title, _rel, tail in worker.FAST_SIDECAR_TABLE}
        self.assertIn("--interval", table["KHATTRI-DRIVE-MIRROR"])
        self.assertEqual(table["KHATTRI-DRIVE-MIRROR"][table["KHATTRI-DRIVE-MIRROR"].index("--interval") + 1], "5")
        self.assertEqual(table["KHATTRI-AUTO-UPDATER"][table["KHATTRI-AUTO-UPDATER"].index("--interval") + 1], "10")
        self.assertEqual(table["KHATTRI-KEEP-AWAKE"][table["KHATTRI-KEEP-AWAKE"].index("--interval") + 1], "30")
        self.assertIn("--tick", table["KHATTRI-SCHEDULER"])
        stale = {title: (stale_after, cooldown)
                 for title, _p, _k, stale_after, cooldown in worker.FAST_SUPERVISE_TABLE}
        self.assertLessEqual(stale["KHATTRI-DRIVE-MIRROR"][0], 60)
        self.assertLessEqual(stale["KHATTRI-AUTO-UPDATER"][0], 120)
        self.assertLessEqual(stale["KHATTRI-SCHEDULER"][0], 30)

        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp)
            (kit / "VERSION.json").write_text('{"version":"11.23.0"}', encoding="utf-8")
            self.assertIs(worker._active_sidecar_table(kit), worker.SIDECAR_TABLE)
            self.assertIs(worker._active_supervise_table(kit), worker.SUPERVISE_TABLE)
            (kit / "VERSION.json").write_text('{"version":"11.40.0"}', encoding="utf-8")
            self.assertIs(worker._active_sidecar_table(kit), worker.FAST_SIDECAR_TABLE)
            self.assertIs(worker._active_supervise_table(kit), worker.FAST_SUPERVISE_TABLE)

    def test_manifest_is_written_without_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "kit"
            runtime = root / "runtime"
            runtime.mkdir(parents=True)
            (root / "VERSION.json").write_text('{"version":"11.40.0"}', encoding="utf-8")
            (runtime / "heartbeat.json").write_text(
                json.dumps({"ok": True, "updated_at_utc": "2026-11-25T02:30:00Z",
                            "api_key": "MUST_NOT_COPY"}), encoding="utf-8")
            self.assertTrue(worker._write_system_manifest(root, runtime))
            doc = json.loads((runtime / "SYSTEM-MANIFEST.json").read_text(encoding="utf-8"))
            self.assertEqual(doc["system"]["kit_version"], "11.40.0")
            self.assertTrue(doc["health"]["heartbeat_ok"])
            self.assertNotIn("MUST_NOT_COPY", json.dumps(doc))
            link = runtime / "manifest-link.json"
            try:
                link.symlink_to(runtime / "SYSTEM-MANIFEST.json")
                self.assertFalse(worker._write_system_manifest(root, link))
            except (OSError, NotImplementedError):
                pass

    def test_paper_gates_never_grant_real_money(self):
        base = {
            "checked_at_utc": "2026-11-25T02:30:00Z",
            "ok": True, "cycle": 3, "publish_authorized": False,
            "auto_upload_enabled": False, "wipe_authorized": False,
            "delete_existing_videos": False, "trading_finance_access": False,
            "owner_signature_bound": False, "bridge_contract_verified": False,
            "pool_drives": [], "pool_drive_count": 0, "alert_hook": {},
            "stage1_ops": {}, "stage1_feeders": {}, "trading_paper": {
                "schema": worker.TRADING_PAPER_SCHEMA, "mode": "paper", "reported": True,
                "state": "reported", "paper_only": True,
                "fields": {
                    "updated_utc": "2026-11-25T02:29:00Z",
                    "feed_health": "LIVE", "paper_simulation_state": "DISABLED",
                    "paper_entries_enabled": "False", "paper_ledger_state": "MISSING_OR_INVALID",
                    "paper_pnl": None, "tests_passed": None, "drawdown_pct": None,
                    "readiness_pct": "0", "live_orders": "0",
                },
            },
        }
        readiness = worker._build_live_readiness(base, 3, ROOT)
        gates = readiness["trading_paper"]["gates"]
        self.assertFalse(gates["evidence_ready"])
        self.assertIn("simulation_enabled", gates["missing"])
        self.assertEqual(readiness["trading_paper"]["real_money_authorization"],
                         "OWNER_ONLY_NOT_GRANTED")

        perfect = dict(base)
        perfect["trading_paper"] = {
            "schema": worker.TRADING_PAPER_SCHEMA, "mode": "paper", "reported": True,
            "state": "reported", "paper_only": True,
            "fields": dict(base["trading_paper"]["fields"], **{
                "paper_simulation_state": "ENABLED", "paper_entries_enabled": "True",
                "paper_ledger_state": "VERIFIED", "paper_pnl": "123.45",
                "tests_passed": "192", "drawdown_pct": "2.5", "readiness_pct": "100",
            }),
        }
        gates2 = worker._build_live_readiness(perfect, 3, ROOT)["trading_paper"]["gates"]
        self.assertTrue(gates2["evidence_ready"])
        self.assertEqual(gates2["missing"], [])

    def test_phone_shows_paper_readiness_and_owner_lock(self):
        html = (ROOT / "live-status.html").read_text(encoding="utf-8")
        self.assertIn('id="paper_ready"', html)
        self.assertIn('id="real_money"', html)
        self.assertIn("LOCKED BY POLICY", html)
        self.assertIn("pg.evidence_ready", html)


if __name__ == "__main__":
    unittest.main()


class PaperEvidenceReadinessTests(unittest.TestCase):
    def report(self):
        return dict(checked_at_utc='2026-11-25T02:30:00Z',trading_paper=dict(
            schema=worker.TRADING_PAPER_SCHEMA,state='reported',reported=True,mode='paper',paper_only=True,
            fields=dict(updated_utc='2026-11-25T02:29:00Z',feed_health='LIVE',
                        paper_simulation_state='ENABLED',paper_entries_enabled=True,paper_ledger_state='VERIFIED',
                        paper_pnl=1,tests_passed=10,drawdown_pct=2,readiness_pct=100,live_orders=0)))

    def gates(self,report):
        result=worker._build_live_readiness(report,1,ROOT)
        self.assertEqual(result['trading_paper']['real_money_authorization'],'OWNER_ONLY_NOT_GRANTED')
        self.assertFalse(result['trading_finance_access'])
        return result['trading_paper']

    def test_positive_fields_require_confirmed_paper_quote(self):
        for changes in ({'mode':'live'},{'paper_only':'true'},{'reported':False},
                        {'schema':'wrong'},{'state':'report_invalid'}):
            report=self.report();report['trading_paper'].update(changes)
            with self.subTest(changes=changes):
                row=self.gates(report);self.assertFalse(row['gates']['evidence_ready'])
                self.assertIn('paper_report_confirmed',row['gates']['missing']);self.assertEqual(row['pct'],0)

    def test_stale_future_missing_and_malformed_source_times_hold(self):
        for source in (None,'2026-11-25T02:26:59Z','2026-11-25T02:30:01Z',
                       '2026-11-25T02:29:00','2026-11-25T02:29:00-00:00','2026-11-25T02:29:00+00:99'):
            report=self.report();report['trading_paper']['fields']['updated_utc']=source
            with self.subTest(source=source):
                row=self.gates(report);self.assertFalse(row['gates']['evidence_ready'])
                self.assertIn('report_current',row['gates']['missing']);self.assertEqual(row['pct'],0)
        report=self.report();report.pop('checked_at_utc');self.assertFalse(self.gates(report)['gates']['evidence_ready'])

    def test_nonfinite_huge_and_out_of_range_metrics_do_not_become_green_or_crash(self):
        for key in ('paper_pnl','readiness_pct','tests_passed','drawdown_pct'):
            for value in ('inf',float('nan'),10**1000):
                report=self.report();report['trading_paper']['fields'][key]=value
                with self.subTest(key=key,kind=type(value).__name__):
                    self.assertFalse(self.gates(report)['gates']['evidence_ready'])
        report=self.report();report['trading_paper']['fields']['readiness_pct']=101
        self.assertFalse(self.gates(report)['gates']['evidence_ready'])

    def test_valid_current_quote_and_bad_container_shapes_stay_non_authorizing(self):
        row=self.gates(self.report());self.assertTrue(row['gates']['evidence_ready'])
        self.assertEqual(row['pct_scope'],'current_paper_report_presence_not_strategy_readiness')
        for malformed in ([],True,'reported'):
            report=self.report();report['trading_paper']=malformed
            self.assertFalse(self.gates(report)['gates']['evidence_ready'])
        report=self.report();report['trading_paper']['fields']=[]
        self.assertFalse(self.gates(report)['gates']['evidence_ready'])

    def test_synthetic_quote_to_readiness_integration_never_promotes_ambiguous_source(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'paper-fixture.json';report=self.report()
            path.write_text(json.dumps(dict(report['trading_paper']['fields'],mode='paper')))
            report['trading_paper']=worker.read_trading_paper_status(_path=path)
            self.assertTrue(self.gates(report)['gates']['evidence_ready'])
            raw=b'{"mode":"live","mode":"paper"}';path.write_bytes(raw)
            report['trading_paper']=worker.read_trading_paper_status(_path=path)
            self.assertFalse(self.gates(report)['gates']['evidence_ready'])
            self.assertEqual(path.read_bytes(),raw)


class WorkerManifestConsolidationTests(unittest.TestCase):
    def fixture(self,root):
        runtime=root/'runtime';runtime.mkdir();(root/'VERSION.json').write_text('{"version":"11.40.0"}')
        return runtime

    def test_only_typed_public_labels_escape_source_reports(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=self.fixture(root);sentinel='synthetic-private-not-a-public-label'
            for name,doc in (('heartbeat.json',{'ok':sentinel,'updated_at_utc':sentinel,'utc':'2026-11-25T00:00:00Z'}),
                             ('nightly-status.json',{'health':{'state':sentinel,'nested':sentinel}}),
                             ('scheduler-status.json',{'tick_utc':sentinel}),
                             ('auto-updater-status.json',{'current_version':sentinel})):
                (runtime/name).write_text(json.dumps(doc))
            self.assertTrue(worker._write_system_manifest(root,runtime))
            doc=json.loads((runtime/'SYSTEM-MANIFEST.json').read_bytes())
            self.assertNotIn(sentinel,json.dumps(doc));self.assertTrue(all(v is None for v in doc['health'].values()))
            self.assertFalse(doc['system']['publish_authorized'])

    def test_valid_typed_sources_and_nested_health_project_only_state(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=self.fixture(root);stamp='2026-11-25T00:00:00Z'
            (runtime/'heartbeat.json').write_text(json.dumps({'ok':False,'updated_at_utc':stamp}))
            (runtime/'nightly-status.json').write_text('{"health":{"state":"degraded","extra":"do-not-copy"}}')
            self.assertTrue(worker._write_system_manifest(root,runtime))
            doc=json.loads((runtime/'SYSTEM-MANIFEST.json').read_bytes())
            self.assertEqual(doc['health']['heartbeat_utc'],stamp);self.assertIs(doc['health']['heartbeat_ok'],False)
            self.assertEqual(doc['health']['nightly_health'],'degraded');self.assertNotIn('do-not-copy',json.dumps(doc))

    def test_predictable_scratch_link_is_untouched_and_output_links_refused(self):
        import os
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=self.fixture(root);other=root/'unrelated';other.write_bytes(b'preserve')
            legacy=runtime/'.SYSTEM-MANIFEST.json.tmp';legacy.symlink_to(other)
            self.assertTrue(worker._write_system_manifest(root,runtime));self.assertEqual(other.read_bytes(),b'preserve')
            target=runtime/'SYSTEM-MANIFEST.json';target.unlink();os.link(other,target)
            self.assertFalse(worker._write_system_manifest(root,runtime));self.assertEqual(other.read_bytes(),b'preserve')
            self.assertTrue(legacy.is_symlink())

    def test_sync_failure_preserves_old_manifest_and_cleans_owned_scratch(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=self.fixture(root);target=runtime/'SYSTEM-MANIFEST.json';target.write_bytes(b'original')
            with mock.patch.object(worker.os,'fsync',side_effect=OSError('fixture')):
                self.assertFalse(worker._write_system_manifest(root,runtime))
            self.assertEqual(target.read_bytes(),b'original');self.assertEqual(list(runtime.glob('.SYSTEM-MANIFEST-*.tmp')),[])

    def test_invalid_json_extensions_do_not_yield_green_heartbeat(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=self.fixture(root)
            for raw in (b'{"ok":false,"ok":true}',b'{"ok":true,"extra":NaN}',b'{"ok":true,"extra":1e9999}'):
                (runtime/'heartbeat.json').write_bytes(raw)
                self.assertTrue(worker._write_system_manifest(root,runtime))
                doc=json.loads((runtime/'SYSTEM-MANIFEST.json').read_bytes());self.assertIsNone(doc['health']['heartbeat_ok'])
                self.assertEqual((runtime/'heartbeat.json').read_bytes(),raw)

    def test_replaced_scratch_is_preserved_without_overwriting_prior_manifest(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=self.fixture(root);target=runtime/'SYSTEM-MANIFEST.json';target.write_bytes(b'original')
            real=worker.os.fsync
            def replace_scratch(fd):
                real(fd);scratch=next(runtime.glob('.SYSTEM-MANIFEST-*.tmp'))
                scratch.rename(root/'parked');scratch.write_bytes(b'foreign')
            with mock.patch.object(worker.os,'fsync',side_effect=replace_scratch):
                self.assertFalse(worker._write_system_manifest(root,runtime))
            self.assertEqual(target.read_bytes(),b'original')
            self.assertEqual(next(runtime.glob('.SYSTEM-MANIFEST-*.tmp')).read_bytes(),b'foreign')

    def test_linked_runtime_parent_refused_before_source_reads(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);real=root/'real';real.mkdir();runtime=self.fixture(real)
            alias=root/'alias';alias.symlink_to(real,target_is_directory=True)
            with mock.patch.object(worker,'_read_bounded_json',side_effect=AssertionError('no linked reads')):
                self.assertFalse(worker._write_system_manifest(alias,alias/'runtime'))
            self.assertEqual(list(runtime.iterdir()),[])


class StableWorkerSidecarReaderTests(unittest.TestCase):
    def test_hardlink_and_parent_link_refused_before_open(self):
        import os
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);folder=root/'real';folder.mkdir();path=folder/'sidecar.json';path.write_bytes(b'{"state":"healthy"}')
            hard=root/'hard.json';os.link(path,hard);alias=root/'alias';alias.symlink_to(folder,target_is_directory=True)
            for candidate in (hard,alias/path.name):
                with mock.patch.object(worker.os,'open',side_effect=AssertionError('no unsafe read')):
                    self.assertIsNone(worker._read_bounded_json(candidate))
            self.assertEqual(path.read_bytes(),b'{"state":"healthy"}')

    def test_replacement_after_open_invalidates_even_identical_bytes(self):
        from unittest import mock
        for kind in ('file','parent'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as td:
                root=Path(td);folder=root/'real';folder.mkdir();path=folder/'sidecar.json';path.write_bytes(b'{"state":"healthy"}')
                real=worker.os.open
                def swap(name,flags,*args,**kwargs):
                    fd=real(name,flags,*args,**kwargs)
                    if Path(name)==path:
                        if kind=='file':path.rename(root/'parked');path.write_bytes(b'{"state":"healthy"}')
                        else:
                            folder.rename(root/'parked');folder.mkdir();(root/'parked'/path.name).rename(path)
                    return fd
                with mock.patch.object(worker.os,'open',side_effect=swap):self.assertIsNone(worker._read_bounded_json(path))
                self.assertEqual(path.read_bytes(),b'{"state":"healthy"}')

    def test_invalid_limits_and_oversize_refused_before_open_but_normal_report_preserved(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'sidecar.json';path.write_bytes(b'{"state":"healthy"}')
            for limit in (True,0,-1,2):
                with mock.patch.object(worker.os,'open',side_effect=AssertionError('no invalid read')):
                    self.assertIsNone(worker._read_bounded_json(path,limit))
            self.assertEqual(worker._read_bounded_json(path),{'state':'healthy'})

    def test_manifest_projection_cannot_accept_a_substituted_healthy_sidecar(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir();path=runtime/'heartbeat.json'
            path.write_bytes(b'{"ok":true}');real=worker.os.open
            def swap(name,flags,*args,**kwargs):
                fd=real(name,flags,*args,**kwargs)
                if Path(name)==path:
                    path.rename(root/'parked');path.write_bytes(b'{"ok":true}')
                return fd
            with mock.patch.object(worker.os,'open',side_effect=swap):
                self.assertTrue(worker._write_system_manifest(root,runtime))
            doc=json.loads((runtime/'SYSTEM-MANIFEST.json').read_bytes())
            self.assertIsNone(doc['health']['heartbeat_ok']);self.assertFalse(doc['system']['publish_authorized'])
