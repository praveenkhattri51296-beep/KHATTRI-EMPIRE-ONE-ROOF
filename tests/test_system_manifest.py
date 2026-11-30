from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

MODULE_PATH = (Path(__file__).resolve().parents[1] / "kit-source-v11.23" /
               "app" / "scripts" / "system_manifest.py")
spec = importlib.util.spec_from_file_location("kit_system_manifest", MODULE_PATH)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class SystemManifestTests(unittest.TestCase):
    def test_atomic_snapshot_contains_sources_safety_and_real_health_fields(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            runtime = root / "runtime"
            runtime.mkdir()
            (root / "VERSION.json").write_text(json.dumps({"version": "11.35.0"}))
            (runtime / "heartbeat.json").write_text(json.dumps({"ok": True, "utc": "2026-11-24T00:00:00Z"}))
            (runtime / "scheduler-status.json").write_text(json.dumps({"tick_utc": "now", "jobs": {"integrity": {}}}))
            (runtime / "nightly-status.json").write_text(json.dumps({"health": {"state": "degraded"}}))
            (runtime / "auto-updater-status.json").write_text(json.dumps({"current_version": "11.35.0"}))
            target = module.write_manifest(root, runtime)
            data = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(data["system"]["kit_version"], "11.35.0")
            self.assertEqual(data["system"]["publish_authorized"], False)
            self.assertEqual(data["system"]["bootstrap_pr"], 87)
            self.assertIn("kit_update_source", data["sources"]["google_drive_folder_ids"])
            self.assertEqual(data["health"]["heartbeat_ok"], True)
            self.assertEqual(data["health"]["scheduler_jobs"], ["integrity"])
            self.assertEqual(data["health"]["nightly_health"], "degraded")

    def test_worker_canonical_heartbeat_time_is_exported_without_legacy_override(self):
        worker_source = (MODULE_PATH.parent / 'laptop_24x7_worker.py').read_text()
        self.assertIn('"updated_at_utc": report["checked_at_utc"]', worker_source)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); runtime = root / 'runtime'; runtime.mkdir()
            path = runtime / 'heartbeat.json'
            stamp = '2026-11-24T00:00:00Z'
            for extra in ({}, {'utc': '2000-01-01T00:00:00Z', 'timestamp': '1999-01-01T00:00:00Z'}):
                with self.subTest(extra=extra):
                    path.write_text(json.dumps({'ok': True, 'updated_at_utc': stamp, **extra}))
                    self.assertEqual(module.build_manifest(root, runtime)['health']['heartbeat_utc'], stamp)
            # A malformed canonical observation must not be hidden by an old alias.
            path.write_text(json.dumps({'ok': True, 'updated_at_utc': [], 'utc': stamp}))
            self.assertIsNone(module.build_manifest(root, runtime)['health']['heartbeat_utc'])
            path.write_text(json.dumps({'ok': False, 'timestamp': stamp}))
            payload = module.build_manifest(root, runtime)
            self.assertEqual(payload['health']['heartbeat_utc'], stamp)
            self.assertIs(payload['health']['heartbeat_ok'], False)

    def test_unrecognised_scalar_payloads_are_not_forwarded_as_public_labels(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); runtime = root / 'runtime'; runtime.mkdir()
            sentinel = 'private-fixture-not-a-public-label'
            for relative, payload in (
                ('VERSION.json', {'version': sentinel}),
                ('runtime/heartbeat.json', {'ok': False, 'updated_at_utc': sentinel}),
                ('runtime/scheduler-status.json', {'tick_utc': sentinel}),
                ('runtime/auto-updater-status.json', {'current_version': sentinel}),
                ('runtime/nightly-status.json', {'health': {'state': sentinel}})):
                (root / relative).write_text(json.dumps(payload))
            payload = module.build_manifest(root, runtime)
            self.assertNotIn(sentinel, json.dumps(payload))
            self.assertIsNone(payload['system']['kit_version'])
            for field in ('heartbeat_utc', 'scheduler_tick_utc', 'updater_version', 'nightly_health'):
                self.assertIsNone(payload['health'][field])

    def test_typed_time_labels_accept_offsets_but_not_invalid_or_naive_dates(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); runtime = root / 'runtime'; runtime.mkdir()
            path = runtime / 'heartbeat.json'
            for stamp in ('2026-11-25T12:00:00Z', '2026-11-25T17:30:00+05:30'):
                path.write_text(json.dumps({'updated_at_utc': stamp}))
                self.assertEqual(module.build_manifest(root, runtime)['health']['heartbeat_utc'], stamp)
            for stamp in ('now', '2026-11-25T12:00:00', '2026-02-30T12:00:00Z'):
                path.write_text(json.dumps({'updated_at_utc': stamp, 'utc': '2026-11-25T12:00:00Z'}))
                self.assertIsNone(module.build_manifest(root, runtime)['health']['heartbeat_utc'])

    def test_unknown_or_normalized_invalid_offsets_are_not_exported_as_times(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); runtime = root / 'runtime'; runtime.mkdir()
            heartbeat = runtime / 'heartbeat.json'; scheduler = runtime / 'scheduler-status.json'
            for offset in ('-00:00', '+04:90', '-04:90', '+24:00', '+00:60'):
                stamp = '2026-11-25T12:00:00' + offset
                with self.subTest(offset=offset):
                    raw = json.dumps({'updated_at_utc': stamp, 'utc': '2026-11-25T12:00:00Z'})
                    heartbeat.write_text(raw); scheduler.write_text(json.dumps({'tick_utc': stamp}))
                    payload = module.build_manifest(root, runtime)
                    self.assertIsNone(payload['health']['heartbeat_utc'])
                    self.assertIsNone(payload['health']['scheduler_tick_utc'])
                    self.assertEqual(heartbeat.read_text(), raw)
            for suffix in ('Z', '+00:00', '+05:30', '+05:45', '-04:00'):
                stamp = '2026-11-25T12:00:00' + suffix
                with self.subTest(suffix=suffix):
                    self.assertEqual(module._time_label(stamp), stamp)

    def test_malformed_report_shapes_do_not_crash_or_export_objects(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir()
            (runtime/'scheduler-status.json').write_text(json.dumps({'jobs':['private-fixture']}))
            (runtime/'heartbeat.json').write_text(json.dumps({'ok':{'private':'fixture'},'utc':['private-fixture']}))
            payload=module.build_manifest(root,runtime)
            self.assertEqual(payload['health']['scheduler_jobs'],[])
            self.assertIsNone(payload['health']['heartbeat_ok'])
            self.assertIsNone(payload['health']['heartbeat_utc'])
            self.assertNotIn('private-fixture',json.dumps(payload))

    def test_ambiguous_deep_and_oversized_reports_are_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir();path=runtime/'heartbeat.json'
            for raw in (b'{"ok":false,"ok":true}',b'{"x":'+b'['*5000+b'0'+b']'*5000+b'}',b' '*(256*1024+1)):
                with self.subTest(size=len(raw)):
                    path.write_bytes(raw)
                    self.assertIsNone(module.build_manifest(root,runtime)['health']['heartbeat_ok'])

    def test_linked_report_is_not_read_as_health(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir();source=root/'outside.json'
            source.write_text('{"ok":true}');target=runtime/'heartbeat.json'
            try:target.symlink_to(source)
            except (OSError,NotImplementedError):self.skipTest('symlink unavailable')
            self.assertIsNone(module.build_manifest(root,runtime)['health']['heartbeat_ok'])
            self.assertEqual(source.read_text(),'{"ok":true}')

    def test_release_launchers_lock_canonical_d_root_and_drop_legacy_g_updater_target(self):
        source = MODULE_PATH.parents[2]
        start = (source / "1-START-LIVE-24X7-CORE-V11.cmd").read_text(encoding="utf-8")
        updater = (source / "9-APPLY-PENDING-UPDATE.cmd").read_text(encoding="utf-8")
        supervisor = (source / "app/scripts/core_supervisor.py").read_text(encoding="utf-8")
        self.assertIn(r"D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1", supervisor)
        self.assertIn('core_supervisor.py" --watch', start)
        self.assertIn("exit /b 2", updater)
        self.assertNotIn("auto_updater.py", updater)
        self.assertNotIn(r"G:\My Drive\00-KHATTRI-LAPTOP-24X7-CORE-V11", updater)

    def test_missing_reports_remain_unknown_not_healthy(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "VERSION.json").write_text(json.dumps({"version": "11.35.0"}))
            payload = module.build_manifest(root, root / "runtime")
            self.assertIsNone(payload["health"]["heartbeat_ok"])
            self.assertIsNone(payload["health"]["scheduler_tick_utc"])


if __name__ == "__main__":
    unittest.main()


class ManifestRouteAndPublicationTests(unittest.TestCase):
    def test_linked_ancestor_refused_before_reads_or_directory_creation(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);real=root/'real';real.mkdir();alias=root/'alias';alias.symlink_to(real,target_is_directory=True)
            (real/'heartbeat.json').write_text('{"ok":true}')
            with mock.patch.object(module.os,'open',side_effect=AssertionError('no linked read')):
                self.assertEqual(module._json(alias/'heartbeat.json'),{})
            with self.assertRaises(OSError):module.write_manifest(root,alias/'new-runtime')
            self.assertFalse((real/'new-runtime').exists())

    def test_linked_output_preserves_unrelated_file(self):
        import os
        for kind in ('symbolic','hard'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as td:
                root=Path(td);runtime=root/'runtime';runtime.mkdir();other=root/'unrelated';other.write_bytes(b'preserve')
                target=runtime/'SYSTEM-MANIFEST.json'
                if kind=='symbolic':target.symlink_to(other)
                else:os.link(other,target)
                with self.assertRaises(OSError):module.write_manifest(root,runtime)
                self.assertEqual(other.read_bytes(),b'preserve');self.assertEqual(list(runtime.glob('.SYSTEM-MANIFEST-*.tmp')),[])

    def test_scratch_replacement_is_not_published_or_cleaned_as_owned(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir();target=runtime/'SYSTEM-MANIFEST.json';target.write_bytes(b'original')
            real=module.os.fsync
            def replace(fd):
                real(fd);scratch=next(runtime.glob('.SYSTEM-MANIFEST-*.tmp'))
                scratch.rename(root/'parked');scratch.write_bytes(b'foreign scratch')
            with mock.patch.object(module.os,'fsync',side_effect=replace),self.assertRaises(OSError):
                module.write_manifest(root,runtime)
            self.assertEqual(target.read_bytes(),b'original')
            self.assertEqual(next(runtime.glob('.SYSTEM-MANIFEST-*.tmp')).read_bytes(),b'foreign scratch')

    def test_late_target_creation_is_not_overwritten(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir();target=runtime/'SYSTEM-MANIFEST.json';real=module.os.fsync
            def race(fd):real(fd);target.write_bytes(b'concurrent status')
            with mock.patch.object(module.os,'fsync',side_effect=race),self.assertRaises(OSError):
                module.write_manifest(root,runtime)
            self.assertEqual(target.read_bytes(),b'concurrent status')
            self.assertEqual(list(runtime.glob('.SYSTEM-MANIFEST-*.tmp')),[])

    def test_cli_holds_without_echoing_private_error_and_retry_recovers(self):
        from unittest import mock
        import io
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);args=['--kit-root',str(root),'--runtime','runtime']
            with mock.patch.object(module.os,'fsync',side_effect=OSError('synthetic-private-error')), \
                    mock.patch('sys.stdout',new_callable=io.StringIO) as output:
                self.assertEqual(module.main(args),1)
            self.assertEqual(output.getvalue(),'SYSTEM_MANIFEST_HOLD reason=unsafe_or_unavailable_runtime\n')
            with mock.patch('sys.stdout',new_callable=io.StringIO):self.assertEqual(module.main(args),0)
            doc=json.loads((root/'runtime'/'SYSTEM-MANIFEST.json').read_bytes())
            self.assertFalse(doc['system']['publish_authorized'])


class SuppliedVerificationEvidenceTests(unittest.TestCase):
    def fixture(self):
        import hashlib
        from datetime import datetime, timezone
        release=dict(version='11.99.0',worker_sha256='a'*64,index_sha256='b'*64)
        run='c'*32
        common=dict(run_id=run,index_sha256='b'*64,observed_utc='2026-11-25T00:00:00Z',expires_utc='2026-11-25T00:05:00Z')
        records={area:dict(common) for area in module.EVIDENCE_AREAS}
        records['installed_runtime'].update(version='11.99.0',primary_worker_sha256='a'*64,
            secondary_worker_sha256='a'*64,observed_index_sha256='b'*64)
        for area in ('drive','dropbox'):
            records[area].update(local_sha256='d'*64,provider_modified_utc=common['observed_utc'],route_sha256='e'*64,revision_sha256='f'*64)
        records['drive']['provider_sha256']='d'*64
        records['dropbox'].update(size_bytes=123,content_hash=hashlib.sha256(bytes.fromhex('d'*64)).hexdigest())
        records['telegram'].update(destination_matched=True,destination_sha256='e'*64,message_id=12,event_sequence=1)
        records['reboot'].update(previous_boot_sha256='a'*64,current_boot_sha256='b'*64,
            previous_state_sha256='d'*64,recovered_state_sha256='d'*64,directory_sync_observed=True,owned_supervisor_recovered=True)
        return dict(schema=module.EVIDENCE_SCHEMA,release=release,run_id=run,records=records),release,datetime(2026,11,25,0,1,tzinfo=timezone.utc)

    def test_all_five_correlate_without_authority_or_private_field_forwarding(self):
        doc,version,now=self.fixture();doc['private']='do-not-forward'
        result=module.verification_observation(doc,version,now=now)
        self.assertEqual(set(result['areas'].values()),{'correlated_supplied_record'})
        self.assertFalse(result['execution_authorized']);self.assertFalse(result['independently_verified'])
        self.assertNotIn('do-not-forward',json.dumps(result));self.assertNotIn('a'*64,json.dumps(result))

    def test_release_and_per_record_run_pin_mismatches_refuse(self):
        doc,version,now=self.fixture();doc['release']=dict(doc['release'],worker_sha256='f'*64)
        self.assertEqual(set(module.verification_observation(doc,version,now=now)['areas'].values()),{'invalid'})
        doc,version,now=self.fixture();doc['records']['drive']['run_id']='d'*32
        self.assertEqual(module.verification_observation(doc,version,now=now)['areas']['drive'],'invalid')

    def test_missing_expired_and_unknown_offset_are_explicit(self):
        doc,version,now=self.fixture();del doc['records']['drive']
        doc['records']['dropbox']['expires_utc']='2026-11-25T00:00:30Z'
        doc['records']['telegram']['observed_utc']='2026-11-25T00:00:00-00:00'
        result=module.verification_observation(doc,version,now=now)['areas']
        self.assertEqual(result['drive'],'missing');self.assertEqual(result['dropbox'],'not_current');self.assertEqual(result['telegram'],'invalid')

    def test_hash_reboot_and_boolean_boundary_regressions(self):
        cases=(('dropbox','content_hash','d'*64),('dropbox','size_bytes',True),
               ('drive','provider_sha256','a'*64),('reboot','current_boot_sha256','a'*64),
               ('reboot','directory_sync_observed',1),('telegram','message_id',True),
               ('installed_runtime','secondary_worker_sha256','f'*64))
        for area,key,value in cases:
            doc,version,now=self.fixture();doc['records'][area][key]=value
            with self.subTest(area=area,key=key):self.assertEqual(module.verification_observation(doc,version,now=now)['areas'][area],'invalid')

    def test_existing_manifest_reads_only_bounded_expected_evidence_file(self):
        doc,version,_=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir();(root/'VERSION.json').write_text(json.dumps(version))
            (runtime/module.EVIDENCE_FILE).write_text(json.dumps(doc))
            result=module.build_manifest(root,runtime)
            self.assertEqual(result['verification']['scope'],'supplied_records_only')
            self.assertFalse(result['verification']['independently_verified'])
            (runtime/module.EVIDENCE_FILE).write_text('{"schema":1,"schema":2}')
            self.assertEqual(set(module.build_manifest(root,runtime)['verification']['areas'].values()),{'invalid'})


class VerificationInputClassificationTests(unittest.TestCase):
    def test_absence_differs_from_rejected_empty_duplicate_and_nonobject_records(self):
        with tempfile.TemporaryDirectory() as td:
            runtime=Path(td);path=runtime/module.EVIDENCE_FILE
            self.assertEqual(set(module._verification_file_observation(runtime,{})['areas'].values()),{'missing'})
            for raw in (b'{}',b'[]',b'{"schema":1,"schema":2}',b'\xff',b' '*(module.MAX_REPORT_BYTES+1)):
                path.write_bytes(raw)
                with self.subTest(size=len(raw)):
                    result=module._verification_file_observation(runtime,{})
                    self.assertEqual(set(result['areas'].values()),{'invalid'})
                    self.assertFalse(result['execution_authorized']);self.assertEqual(path.read_bytes(),raw)

    def test_broken_link_and_unsafe_route_never_project_missing(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir();path=runtime/module.EVIDENCE_FILE
            path.symlink_to(root/'absent')
            self.assertEqual(set(module._verification_file_observation(runtime,{})['areas'].values()),{'invalid'})
            alias=root/'alias';alias.symlink_to(runtime,target_is_directory=True)
            self.assertEqual(set(module._verification_file_observation(alias,{})['areas'].values()),{'invalid'})

    def test_bad_pure_inputs_are_deterministic_invalid_not_exceptions(self):
        from datetime import datetime
        fixture=SuppliedVerificationEvidenceTests()
        doc,version,_=fixture.fixture()
        for now in (False,1,'2026-11-25',datetime(2026,11,25)):
            with self.subTest(now=now):
                self.assertEqual(set(module.verification_observation(doc,version,now=now)['areas'].values()),{'invalid'})
        for bad in ({},[],False,'untrusted'):
            self.assertEqual(set(module.verification_observation(bad,version)['areas'].values()),{'invalid'})
        self.assertEqual(set(module.verification_observation(doc,None)['areas'].values()),{'invalid'})


class VerificationReasonCodesTests(unittest.TestCase):
    def fixture(self):
        return SuppliedVerificationEvidenceTests().fixture()

    def test_release_and_record_mismatch_have_redacted_explicit_reasons(self):
        doc,version,now=self.fixture();version=dict(version);doc['release']['version']='99.99.0'
        result=module.verification_observation(doc,version,now=now)
        self.assertEqual(set(result['reasons'].values()),{'release_binding_mismatch'})
        doc,version,now=self.fixture();doc['records']['drive']['run_id']='private-do-not-copy'
        result=module.verification_observation(doc,version,now=now)
        self.assertEqual(result['reasons']['drive'],'record_binding_mismatch')
        self.assertNotIn('private-do-not-copy',json.dumps(result));self.assertFalse(result['execution_authorized'])

    def test_expired_and_future_records_are_distinct_without_changing_status(self):
        from datetime import timedelta
        doc,version,now=self.fixture()
        expired=module.verification_observation(doc,version,now=now+timedelta(hours=1))
        future=module.verification_observation(doc,version,now=now-timedelta(hours=1))
        self.assertEqual(set(expired['areas'].values()),{'not_current'})
        self.assertEqual(set(expired['reasons'].values()),{'expired'})
        self.assertEqual(set(future['reasons'].values()),{'observation_in_future'})

    def test_missing_is_distinct_from_explicit_null_and_incomplete_binding(self):
        doc,version,now=self.fixture();del doc['records']['drive'];doc['records']['dropbox']=None
        del doc['records']['telegram']['run_id']
        result=module.verification_observation(doc,version,now=now)
        self.assertEqual(result['areas']['drive'],'missing');self.assertEqual(result['reasons']['drive'],'not_supplied')
        self.assertEqual(result['areas']['dropbox'],'invalid');self.assertEqual(result['reasons']['dropbox'],'invalid_record')
        self.assertEqual(result['reasons']['telegram'],'binding_fields_missing')

    def test_repeatable_output_does_not_mutate_caller_or_grant_authority(self):
        import copy
        doc,version,now=self.fixture();original=copy.deepcopy(doc)
        first=module.verification_observation(doc,version,now=now)
        self.assertEqual(first,module.verification_observation(doc,version,now=now));self.assertEqual(doc,original)
        self.assertEqual(set(first['reasons'].values()),{'fields_correlated_not_authenticated'})
        self.assertFalse(first['independently_verified']);self.assertFalse(first['execution_authorized'])


class AdvisoryReadinessTests(unittest.TestCase):
    def fixture(self):
        from datetime import datetime, timezone
        now=datetime(2026,11,25,tzinfo=timezone.utc)
        pr=dict(number=218,baseRefName='main',headRefOid='a'*40,observed_utc=now.isoformat(),
                state='OPEN',isDraft=False,mergeable='MERGEABLE',mergeStateStatus='CLEAN',
                statusCheckRollup=[dict(name=name,status='COMPLETED',conclusion='SUCCESS')
                                  for name in ('scoped-pr','scoped-target-metadata','scoped-final')])
        return pr,now

    def test_coverage_not_overall_completion_or_authorization_even_at_100(self):
        observation=dict(areas={k:'correlated_supplied_record' for k in module.EVIDENCE_AREAS})
        pr,now=self.fixture();result=module.readiness_summary(observation,pr,expected_head='a'*40,now=now)
        self.assertEqual(result['supplied_record_coverage_percent'],100)
        self.assertIsNone(result['overall_completion_percent'])
        for key in ('execution_authorized','deployment_authorized','merge_authorized','independently_verified'):
            self.assertFalse(result[key])
        self.assertEqual(result['pr_state'],'snapshot_checks_passed_not_authorization')

    def test_head_draft_conflicts_and_check_failures_are_holds(self):
        for key,value,reason in (('headRefOid','b'*40,'head_mismatch'),('isDraft',True,'draft_or_unknown'),
                                 ('mergeable','CONFLICTING','merge_state_not_clean'),
                                 ('statusCheckRollup',[],'checks_missing_or_not_successful')):
            pr,now=self.fixture();pr[key]=value
            with self.subTest(key=key):
                result=module.readiness_summary({},pr,expected_head='a'*40,now=now)
                self.assertEqual(result['pr_state'],'hold');self.assertIn(reason,result['pr_reasons'])

    def test_stale_future_missing_and_skipped_checks_cannot_clear_hold(self):
        from datetime import timedelta
        for delta,reason in ((timedelta(seconds=301),'snapshot_stale'),(timedelta(seconds=-1),'snapshot_in_future')):
            pr,now=self.fixture();result=module.readiness_summary({},pr,expected_head='a'*40,now=now+delta)
            self.assertIn(reason,result['pr_reasons'])
        pr,now=self.fixture();pr['statusCheckRollup'][0]['conclusion']='SKIPPED'
        self.assertIn('checks_missing_or_not_successful',module.readiness_summary({},pr,expected_head='a'*40,now=now)['pr_reasons'])
        self.assertEqual(module.readiness_summary({})['pr_state'],'missing')

    def test_readonly_cli_never_writes_or_creates_runtime(self):
        from unittest import mock
        import io
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'absent'
            with mock.patch.object(module,'write_manifest',side_effect=AssertionError('no writes')), \
                    mock.patch('sys.stdout',new_callable=io.StringIO) as output:
                self.assertEqual(module.main(['--kit-root',str(root),'--runtime',str(runtime),'--readiness-only']),2)
            result=json.loads(output.getvalue())
            self.assertEqual(result['readiness']['supplied_record_coverage_percent'],0)
            self.assertFalse(runtime.exists());self.assertEqual(list(root.iterdir()),[])


class RecordedSnapshotCollectorTests(unittest.TestCase):
    def fixture(self):
        from datetime import datetime, timezone
        version=dict(version='11.99.0',worker_sha256='a'*64)
        now=datetime(2026,11,25,tzinfo=timezone.utc)
        doc=dict(schema='KHATTRI_TEST_SUMMARY_V1',version='11.99.0',worker_sha256='a'*64,
                 observed_utc=now.isoformat(),run=10,passed=8,failed=0,errors=0,skipped=2,private='never-forward')
        return doc,version,now

    def test_test_percentage_excludes_skips_but_never_grants_readiness(self):
        doc,version,now=self.fixture();result=module.recorded_test_observation(doc,version,now=now)
        self.assertEqual(result['pass_percent'],100);self.assertEqual(result['skipped'],2)
        self.assertNotIn('never-forward',json.dumps(result))
        self.assertEqual(result['scope'],'recorded_summary_only_not_independently_verified')
        doc['passed']=0;doc['skipped']=10
        self.assertIsNone(module.recorded_test_observation(doc,version,now=now)['pass_percent'])

    def test_bad_counts_stale_future_and_worker_mismatch(self):
        from datetime import timedelta
        doc,version,now=self.fixture()
        for key,value in (('run',True),('passed',9),('errors',-1),('skipped',10000001)):
            candidate=dict(doc);candidate[key]=value
            self.assertEqual(module.recorded_test_observation(candidate,version,now=now)['state'],'invalid')
        self.assertEqual(module.recorded_test_observation(doc,version,now=now+timedelta(days=2))['state'],'stale')
        self.assertEqual(module.recorded_test_observation(doc,version,now=now-timedelta(seconds=1))['state'],'future')
        doc['worker_sha256']='b'*64
        self.assertEqual(module.recorded_test_observation(doc,version,now=now)['state'],'mismatch')

    def test_existing_snapshot_writer_records_separate_metrics_without_network(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir()
            with mock.patch('subprocess.Popen',side_effect=AssertionError('no processes')):
                target=module.write_manifest(root,runtime)
            snapshot=json.loads(target.read_text())
            self.assertEqual(snapshot['recorded_tests']['state'],'missing')
            self.assertEqual(snapshot['readiness']['supplied_record_coverage_percent'],0)
            self.assertIsNone(snapshot['readiness']['overall_completion_percent'])
            self.assertFalse(snapshot['readiness']['deployment_authorized'])
            self.assertEqual(sorted(p.name for p in runtime.iterdir()),['SYSTEM-MANIFEST.json'])


class SourceFreshnessSnapshotTests(unittest.TestCase):
    def test_utc_ist_midnight_conversion_and_freshness_states(self):
        from datetime import datetime, timezone
        now=datetime(2026,11,25,20,tzinfo=timezone.utc)
        valid=module.source_observation('2026-11-25T19:59:00Z',now=now,max_age_seconds=180)
        self.assertEqual(valid['state'],'current');self.assertEqual(valid['observed_ist'],'2026-11-26T01:29:00+05:30')
        for raw,state in ((None,'missing'),('private free text','invalid'),('2026-11-25T19:00:00Z','stale'),
                          ('2026-11-25T20:00:01Z','future'),('2026-11-25T20:00:00-00:00','invalid')):
            with self.subTest(raw=raw):
                self.assertEqual(module.source_observation(raw,now=now,max_age_seconds=180)['state'],state)

    def test_new_snapshot_never_refreshes_old_source_or_claims_checkout_verified(self):
        from datetime import datetime, timezone
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir()
            (runtime/'heartbeat.json').write_text(json.dumps(dict(ok=True,updated_at_utc='2026-11-24T00:00:00Z')))
            (root/'VERSION.json').write_text(json.dumps(dict(main_commit='a'*40)))
            result=module.build_manifest(root,runtime,now=datetime(2026,11,25,tzinfo=timezone.utc))
            self.assertEqual(result['source_observations']['worker']['state'],'stale')
            self.assertEqual(result['source_observations']['worker']['observed_utc'],'2026-11-24T00:00:00+00:00')
            self.assertFalse(result['git_provenance']['current_checkout_verified'])
            self.assertEqual(result['git_provenance']['build_commit'],'a'*40)
            self.assertFalse(result['readiness']['deployment_authorized'])

    def test_readonly_snapshot_cli_does_not_create_runtime(self):
        from unittest import mock
        import io
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(module,'write_manifest',side_effect=AssertionError('no writes')),mock.patch('sys.stdout',new_callable=io.StringIO) as output:
                self.assertEqual(module.main(['--kit-root',td,'--snapshot-only']),2)
            result=json.loads(output.getvalue());self.assertIn('generated_ist',result)
            self.assertEqual(list(Path(td).iterdir()),[])


class ChannelPreparationObservationTests(unittest.TestCase):
    def fixture(self):
        from datetime import datetime, timezone
        now=datetime(2026,11,25,tzinfo=timezone.utc)
        report=dict(schema='KHATTRI_NIGHTLY_STATUS_V1',generated_utc=now.isoformat(),stage1=dict(owner_pause=False,security_halt=False,
            suite=dict(generated_utc=now.isoformat()),pillars=[dict(pillar='CH1',state='ready'),
                dict(pillar='CH2',state='pre_go_prepared_report_only'),dict(pillar='Instagram',state='pre_go_prepared_report_only')]))
        return report,now

    def test_lanes_are_separate_and_no_revenue_or_execution_claim(self):
        report,now=self.fixture();result=module.channel_preparation_observation(report,now=now)
        self.assertEqual(result['CH1']['state'],'reported_ready')
        self.assertEqual(result['CH2']['state'],'reported_pre_go_prepared_report_only')
        for name in ('CH3','Facebook','Trading'):self.assertEqual(result[name]['state'],'not_reported')
        for lane in result.values():
            self.assertFalse(lane['execution_authorized']);self.assertFalse(lane['revenue_verified'])

    def test_fresh_nightly_does_not_refresh_old_suite(self):
        report,now=self.fixture();report['stage1']['suite']['generated_utc']='2026-11-24T00:00:00Z'
        result=module.channel_preparation_observation(report,now=now)
        self.assertEqual(result['CH2']['state'],'stale');self.assertEqual(result['Instagram']['state'],'stale')
        self.assertEqual(result['CH1']['state'],'reported_ready')

    def test_duplicate_or_private_state_not_forwarded_and_other_lane_survives(self):
        report,now=self.fixture();report['stage1']['pillars'].append(dict(pillar='CH2',state='private-secret-label'))
        result=module.channel_preparation_observation(report,now=now)
        self.assertEqual(result['CH2']['state'],'invalid');self.assertEqual(result['CH1']['state'],'reported_ready')
        self.assertNotIn('private-secret-label',json.dumps(result))

    def test_reported_hold_is_read_only_not_a_stop_writer(self):
        import copy
        report,now=self.fixture();report['stage1']['owner_pause']=True;original=copy.deepcopy(report)
        result=module.channel_preparation_observation(report,now=now)
        self.assertEqual(result['CH1']['state'],'reported_hold');self.assertEqual(report,original)
        self.assertEqual(result['Trading']['state'],'not_reported')


class ChannelVersionIsolationTests(unittest.TestCase):
    def test_another_lanes_verdict_cannot_be_borrowed(self):
        report,now=ChannelPreparationObservationTests().fixture()
        report['stage1']['pillars']=[dict(pillar='CH2',state='igfb_prep_partial'),
                                    dict(pillar='Instagram',state='ch2_prep_partial'),
                                    dict(pillar='CH3',state='pre_go_prepared_report_only'),
                                    dict(pillar='CH1',state='ready')]
        result=module.channel_preparation_observation(report,now=now)
        for name in ('CH2','Instagram','CH3'):self.assertEqual(result[name]['state'],'invalid')
        self.assertEqual(result['CH1']['state'],'reported_ready');self.assertEqual(result['Trading']['state'],'not_reported')

    def test_old_or_missing_installed_version_never_reports_ready(self):
        report,now=ChannelPreparationObservationTests().fixture()
        report['kit']=dict(version='11.98.0')
        for version in ({'version':'11.99.0'},{}):
            result=module.channel_preparation_observation(report,now=now,version=version)
            self.assertEqual({lane['state'] for lane in result.values()},{'version_unconfirmed_or_mismatched'})
            self.assertTrue(all(lane['execution_authorized'] is False for lane in result.values()))
        result=module.channel_preparation_observation(report,now=now,version={'version':'11.98.0'})
        self.assertEqual(result['CH1']['state'],'reported_ready')

    def test_manifest_wires_release_binding_without_modifying_input(self):
        report,now=ChannelPreparationObservationTests().fixture();report['kit']={'version':'11.98.0'}
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir()
            (root/'VERSION.json').write_text(json.dumps({'version':'11.99.0'}))
            path=runtime/'nightly-status.json';path.write_text(json.dumps(report));original=path.read_bytes()
            result=module.build_manifest(root,runtime,now=now)
            self.assertEqual(result['channel_preparation']['CH1']['state'],'version_unconfirmed_or_mismatched')
            self.assertEqual(path.read_bytes(),original)


class ChannelSchemaHoldBoundaryTests(unittest.TestCase):
    def test_correct_version_cannot_mask_wrong_or_missing_schema(self):
        for schema in (None,'private-untrusted-schema'):
            report,now=ChannelPreparationObservationTests().fixture();report['kit']={'version':'11.99.0'}
            report['schema']=schema
            result=module.channel_preparation_observation(report,now=now,version={'version':'11.99.0'})
            self.assertEqual({lane['state'] for lane in result.values()},{'schema_unconfirmed'})
            self.assertNotIn('private-untrusted-schema',json.dumps(result))

    def test_missing_or_nonboolean_hold_boundary_never_means_false(self):
        for key in ('owner_pause','security_halt'):
            for value in (None,0,'false',[]):
                report,now=ChannelPreparationObservationTests().fixture();report['stage1'][key]=value
                result=module.channel_preparation_observation(report,now=now)
                self.assertEqual({lane['state'] for lane in result.values()},{'hold_boundary_unconfirmed'})
                self.assertTrue(all(lane['execution_authorized'] is False for lane in result.values()))

    def test_real_nightly_shape_can_be_projected_without_process_or_network_calls(self):
        from runpy import run_path
        from unittest import mock
        from datetime import datetime, timezone
        nightly=run_path(str(MODULE_PATH.with_name('nightly_status.py')))
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'VERSION.json').write_text(json.dumps({'version':'11.99.0'}))
            # Replace only heavyweight queue planning; no native process launched.
            with mock.patch.dict(nightly['build_status'].__globals__,{'_queue_plan':lambda _: {'available':False}}):
                report=nightly['build_status'](root,root)
            result=module.channel_preparation_observation(report,now=datetime.now(timezone.utc),version={'version':'11.99.0'})
            self.assertNotIn('schema_unconfirmed',{lane['state'] for lane in result.values()})
            self.assertNotIn('hold_boundary_unconfirmed',{lane['state'] for lane in result.values()})


class NativeNightlyHaltShapeTests(unittest.TestCase):
    def test_nested_halt_marker_is_respected_and_private_reason_withheld(self):
        report,now=ChannelPreparationObservationTests().fixture()
        report['stage1']['security_halt']={'marker_present':True,'reason':'private-do-not-forward'}
        result=module.channel_preparation_observation(report,now=now)
        self.assertEqual(result['CH1']['state'],'reported_hold')
        self.assertNotIn('private-do-not-forward',json.dumps(result))
        report['stage1']['security_halt']={}
        result=module.channel_preparation_observation(report,now=now)
        self.assertEqual(result['CH1']['state'],'hold_boundary_unconfirmed')


class ChannelWrapperFreshnessTests(unittest.TestCase):
    def test_fresh_suite_cannot_mask_stale_future_missing_or_invalid_nightly(self):
        for raw,state in (('2026-11-24T00:00:00Z','nightly_stale'),
                          ('2026-11-25T00:00:01Z','nightly_future'),
                          (None,'nightly_missing'),('private-non-time','nightly_invalid')):
            report,now=ChannelPreparationObservationTests().fixture();report['generated_utc']=raw
            result=module.channel_preparation_observation(report,now=now)
            self.assertEqual({lane['state'] for lane in result.values()},{state})
            self.assertTrue(all(lane['execution_authorized'] is False for lane in result.values()))
            self.assertNotIn('private-non-time',json.dumps(result))

    def test_equivalent_utc_ist_and_freshness_boundary_are_deterministic(self):
        report,now=ChannelPreparationObservationTests().fixture()
        report['generated_utc']='2026-11-25T05:30:00+05:30'
        result=module.channel_preparation_observation(report,now=now)
        self.assertEqual(result['CH1']['state'],'reported_ready')
        self.assertEqual(result['CH1']['observation']['observed_utc'],'2026-11-25T00:00:00+00:00')
        from datetime import timedelta
        boundary=module.channel_preparation_observation(report,now=now+timedelta(seconds=600))
        self.assertEqual(boundary['CH1']['state'],'reported_ready')
        stale=module.channel_preparation_observation(report,now=now+timedelta(seconds=601))
        self.assertEqual(stale['CH1']['state'],'nightly_stale')


class ChannelSourceCausalityTests(unittest.TestCase):
    def test_fresh_nested_source_after_wrapper_is_not_reported_prepared(self):
        from datetime import timedelta
        report,now=ChannelPreparationObservationTests().fixture()
        report['generated_utc']=(now-timedelta(seconds=10)).isoformat()
        result=module.channel_preparation_observation(report,now=now)
        self.assertEqual(result['CH2']['state'],'source_after_nightly')
        self.assertEqual(result['Instagram']['state'],'source_after_nightly')
        self.assertEqual(result['CH1']['state'],'reported_ready')
        self.assertFalse(result['CH2']['execution_authorized']);self.assertFalse(result['CH2']['revenue_verified'])

    def test_equal_instants_in_different_offsets_preserve_prepared_report(self):
        report,now=ChannelPreparationObservationTests().fixture()
        report['stage1']['suite']['generated_utc']='2026-11-25T05:30:00+05:30'
        result=module.channel_preparation_observation(report,now=now)
        self.assertEqual(result['CH2']['state'],'reported_pre_go_prepared_report_only')
        self.assertEqual(result['CH2']['observation']['observed_ist'],'2026-11-25T05:30:00+05:30')


class SafeOfflinePrepCommandTests(unittest.TestCase):
    def test_paper_arithmetic_costs_and_invalid_fixtures(self):
        flat=module.isolated_paper_backtest([100,110,99],[0,0])
        self.assertEqual(flat['final_equity_multiple'],1)
        long=module.isolated_paper_backtest([100,110],[1],cost_bps=100)
        self.assertAlmostEqual(long['final_equity_multiple'],.99*1.1*.99)
        self.assertFalse(long['strategy_validated']);self.assertFalse(long['real_money_authorized'])
        for prices,positions in (([100,float('nan')],[1]),([100,0],[1]),([100,101],[True]),([100,101],[])):
            with self.assertRaises(ValueError):module.isolated_paper_backtest(prices,positions)

    def test_existing_builders_execute_without_writes_or_channel_unlock(self):
        result=module.safe_prep_check(MODULE_PATH.parents[2],'midnight chai mystery')
        self.assertEqual(set(result['package']['pillars']),{'CH1','CH2','INSTAGRAM','FACEBOOK'})
        self.assertEqual(result['social']['hashtag_shortfalls'],[])
        self.assertIn(result['ch2']['state'],('pending','partial','prepared','blocked'))
        self.assertEqual(result['ch3']['state'],'isolated_requirements_draft')
        self.assertFalse(result['files_written']);self.assertFalse(result['publish_authorized'])
        self.assertEqual(result['trading']['live_trades'],0)

    def test_single_command_combines_snapshot_and_prep_in_memory(self):
        from unittest import mock
        import io
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(module,'write_manifest',side_effect=AssertionError('no writes')), \
                    mock.patch('sys.stdout',new_callable=io.StringIO) as output:
                self.assertEqual(module.main(['--kit-root',td,'--safe-prep-check']),2)
            result=json.loads(output.getvalue());self.assertIn('generated_ist',result['snapshot'])
            self.assertFalse(result['prep']['deployment_authorized']);self.assertEqual(list(Path(td).iterdir()),[])


class IsolatedPaperRiskMetricsTests(unittest.TestCase):
    def test_known_drawdown_and_cost_liquidation_are_measured(self):
        result=module.isolated_paper_backtest([100,120,90,100],[1,1,1])
        self.assertAlmostEqual(result['max_drawdown_percent'],25)
        self.assertAlmostEqual(result['final_equity_multiple'],1)
        self.assertEqual(result['turnover_units'],2);self.assertEqual(result['exposed_intervals'],3)
        fees=module.isolated_paper_backtest([100,100],[1],cost_bps=100)
        self.assertAlmostEqual(fees['max_drawdown_percent'],1.99)
        self.assertFalse(fees['strategy_validated']);self.assertFalse(fees['revenue_verified'])

    def test_flat_exposure_does_not_overflow_on_extreme_unused_price_ratio(self):
        result=module.isolated_paper_backtest([1e-300,1e12],[0])
        self.assertEqual(result['final_equity_multiple'],1)
        self.assertEqual(result['max_drawdown_percent'],0)
        self.assertEqual(result['turnover_units'],0)
        with self.assertRaisesRegex(ValueError,'paper_numeric_overflow'):
            module.isolated_paper_backtest([1e-300,1e12],[1])

    def test_turnover_and_inputs_deterministic_without_mutation(self):
        prices=[100,110,100,110];positions=[1,0,1]
        result=module.isolated_paper_backtest(prices,positions,cost_bps=10)
        self.assertEqual(result['turnover_units'],4)
        self.assertEqual(result,module.isolated_paper_backtest(prices,positions,cost_bps=10))
        self.assertEqual(prices,[100,110,100,110]);self.assertEqual(positions,[1,0,1])


class IsolatedPaperInvariantCoverageTests(unittest.TestCase):
    def test_all_long_flat_sequences_match_independent_decimal_reference(self):
        from decimal import Decimal
        from itertools import product
        prices=[100,125,75,150,90]
        for positions in product((0,1),repeat=4):
            for cost in (0,10,100,10000):
                with self.subTest(positions=positions,cost=cost):
                    equity=Decimal(1);previous=0;rate=Decimal(cost)/10000
                    for index,position in enumerate(positions):
                        equity*=1-abs(position-previous)*rate
                        if position:equity*=Decimal(prices[index+1])/Decimal(prices[index])
                        previous=position
                    equity*=1-previous*rate
                    result=module.isolated_paper_backtest(prices,list(positions),cost_bps=cost)
                    self.assertAlmostEqual(result['final_equity_multiple'],float(equity),places=12)
                    self.assertGreaterEqual(result['max_drawdown_percent'],0)
                    self.assertLessEqual(result['max_drawdown_percent'],100)
                    self.assertEqual(result['network_calls'],0);self.assertEqual(result['live_trades'],0)
                    self.assertFalse(result['real_money_authorized'])

    def test_flat_portfolio_unaffected_by_prices_or_cost(self):
        for prices in ([100,1,10000],[1e-300,1e12,1e-300],[2,2,2]):
            for cost in (0,9999,10000):
                result=module.isolated_paper_backtest(prices,[0,0],cost_bps=cost)
                self.assertEqual(result['final_equity_multiple'],1)
                self.assertEqual(result['max_drawdown_percent'],0)
                self.assertEqual(result['turnover_units'],0)

    def test_zero_cost_long_compounding_telescopes_and_cost_never_improves_equity(self):
        prices=[100,125,75,150,90]
        base=module.isolated_paper_backtest(prices,[1,1,1,1])
        self.assertAlmostEqual(base['final_equity_multiple'],prices[-1]/prices[0])
        previous=base['final_equity_multiple']
        for cost in (1,10,100,1000,10000):
            result=module.isolated_paper_backtest(prices,[1,1,1,1],cost_bps=cost)
            self.assertLessEqual(result['final_equity_multiple'],previous)
            previous=result['final_equity_multiple']
        self.assertEqual(previous,0)

    def test_bad_cost_and_exposure_never_silently_coerce_into_paper_results(self):
        for cost in (True,-1,10001,float('nan'),float('inf'),'10',None):
            with self.subTest(cost=cost),self.assertRaises(ValueError):
                module.isolated_paper_backtest([100,101],[1],cost_bps=cost)
        for positions in ([2],[-1],[1.0],['1']):
            with self.subTest(positions=positions),self.assertRaises(ValueError):
                module.isolated_paper_backtest([100,101],positions)


class ReusableProofEntryTests(unittest.TestCase):
    def test_existing_launcher_proof_branch_cannot_fall_through_to_resume(self):
        path=MODULE_PATH.parents[2]/'0-ONE-TAP-V1.cmd'
        source=path.read_text()
        gate=source.index('if /I "%~1"=="--proof-only" goto v1_proof')
        self.assertLess(gate,source.index('--one-tap-resume'))
        proof=source.split(':v1_proof',1)[1]
        self.assertIn('--safe-prep-check',proof);self.assertIn('exit /b %ERRORLEVEL%',proof)
        for forbidden in ('--one-tap-resume','schtasks','git pull','Start-Service','--watch'):
            self.assertNotIn(forbidden,proof)
        raw=path.read_bytes();self.assertEqual(raw.count(b'\n'),raw.count(b'\r\n'))

    def test_safe_prep_explicitly_refuses_unreviewed_auto_pull(self):
        result=module.safe_prep_check(MODULE_PATH.parents[2],'midnight chai mystery')
        update=result['update_readiness']
        self.assertEqual(update['state'],'hold_reviewed_pinned_route_required')
        self.assertFalse(update['git_pull_performed']);self.assertFalse(update['auto_pull_enabled'])
        self.assertFalse(update['deployment_authorized'])


class ReusableProofComponentIsolationTests(unittest.TestCase):
    def test_failed_media_component_does_not_discard_other_prep_or_paper_results(self):
        from runpy import run_path
        from unittest import mock
        real=run_path
        def load(path,*args,**kwargs):
            if Path(path).name=='pillar_package.py':raise SyntaxError('private-do-not-forward')
            return real(path,*args,**kwargs)
        with mock.patch('runpy.run_path',side_effect=load):
            result=module.safe_prep_check(MODULE_PATH.parents[2],'midnight chai mystery')
        self.assertIsNone(result['package']);self.assertEqual(result['package_reason'],'component_unavailable')
        self.assertEqual(result['components']['pillar_package'],'unavailable')
        self.assertEqual(result['social']['hashtag_shortfalls'],[])
        self.assertEqual(result['trading']['live_trades'],0)
        self.assertNotIn('private-do-not-forward',json.dumps(result));self.assertFalse(result['deployment_authorized'])

    def test_failed_ch2_evaluator_reports_pending_not_prepared(self):
        from runpy import run_path
        from unittest import mock
        real=run_path
        def load(path,*args,**kwargs):
            if Path(path).name=='ch2_prep.py':raise OSError('private path')
            return real(path,*args,**kwargs)
        with mock.patch('runpy.run_path',side_effect=load):
            result=module.safe_prep_check(MODULE_PATH.parents[2],'midnight chai mystery')
        self.assertEqual(result['ch2']['state'],'pending')
        self.assertEqual(result['package_reason'],'ok');self.assertEqual(result['social_reason'],'ok')
        self.assertEqual(result['components']['ch2_prep'],'unavailable')

    def test_interrupt_still_propagates_instead_of_faking_completed_proof(self):
        from unittest import mock
        with mock.patch('runpy.run_path',side_effect=KeyboardInterrupt),self.assertRaises(KeyboardInterrupt):
            module.safe_prep_check(MODULE_PATH.parents[2],'midnight chai mystery')


class ReportOnlyWorkflowTests(unittest.TestCase):
    def run_workflow(self, raw):
        import os
        import subprocess
        import sys
        import textwrap
        source=(MODULE_PATH.parents[3]/'.github/workflows/v1-proof-precheck.yml').read_text()
        script=textwrap.dedent(source.split('        run: |\n',1)[1])
        with tempfile.TemporaryDirectory() as td:
            summary=Path(td)/'summary.md'
            env={'V1_PROOF_JSON':raw,'GITHUB_STEP_SUMMARY':str(summary)}
            if os.name=='nt' and 'SYSTEMROOT' in os.environ:env['SYSTEMROOT']=os.environ['SYSTEMROOT']
            result=subprocess.run([sys.executable,'-I','-B','-c',script],env=env,capture_output=True,text=True,timeout=5)
            self.assertTrue(summary.exists(),result.stderr)
            return result,json.loads(result.stdout)

    def envelope(self):
        from datetime import datetime, timezone
        pr,now=AdvisoryReadinessTests().fixture()
        report=module.readiness_summary({},pr,expected_head='a'*40,now=now)
        return dict(observed_utc=datetime.now(timezone.utc).isoformat(),readiness=report)

    def test_valid_contract_still_cannot_merge_deploy_or_verify_laptop(self):
        result,report=self.run_workflow(json.dumps(self.envelope()))
        self.assertEqual(result.returncode,0)
        for key in ('merge_authorized','deployment_authorized','auto_merge_enabled','auto_deploy_enabled'):
            self.assertFalse(report[key])
        self.assertEqual(report['network_calls'],0);self.assertEqual(report['laptop_actions'],0)
        self.assertTrue(report['generated_ist'].endswith('+05:30'))

    def test_invalid_duplicate_stale_future_and_authority_claims_hold_redacted(self):
        from datetime import datetime, timedelta, timezone
        values=['{"private":"do-not-forward","private":2}']
        for delta in (-301,1):
            envelope=self.envelope();envelope['observed_utc']=(datetime.now(timezone.utc)+timedelta(seconds=delta)).isoformat()
            values.append(json.dumps(envelope))
        envelope=self.envelope();envelope['readiness']['merge_authorized']=True;values.append(json.dumps(envelope))
        for raw in values:
            result,report=self.run_workflow(raw)
            self.assertEqual(result.returncode,1);self.assertEqual(report['state'],'hold')
            self.assertNotIn('do-not-forward',json.dumps(report));self.assertFalse(report['deployment_authorized'])

    def test_workflow_has_no_checkout_network_secret_or_write_permissions(self):
        source=(MODULE_PATH.parents[3]/'.github/workflows/v1-proof-precheck.yml').read_text()
        self.assertIn('permissions: {}',source);self.assertIn('timeout-minutes: 2',source)
        self.assertIn('workflow_dispatch:',source);self.assertNotIn('pull_request_target:',source)
        for token in ('secrets.', 'github.token','actions/checkout','gh pr merge','git pull','urllib','requests.'):
            self.assertNotIn(token,source)


class KitLocalSelfCheckTests(unittest.TestCase):
    def test_contract_check_passes_without_runtime_writes_or_execution_authority(self):
        with tempfile.TemporaryDirectory() as td:
            result=module.kit_self_check(Path(td))
            self.assertEqual(result['state'],'local_contracts_passed')
            self.assertEqual(set(result['checks'].values()),{'passed'})
            self.assertFalse(result['deployment_authorized']);self.assertFalse(result['laptop_verified'])
            self.assertEqual(list(Path(td).iterdir()),[])

    def test_workflow_drift_holds_without_executing_template(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td, mock.patch.object(module,'WORKFLOW_TEMPLATE_SHA256','0'*64):
            result=module.kit_self_check(Path(td))
            self.assertEqual(result['state'],'hold');self.assertEqual(result['checks']['workflow_template'],'invalid')
            self.assertFalse(result['merge_authorized'])

    def test_cli_self_check_is_bounded_readonly(self):
        from unittest import mock
        import io
        with tempfile.TemporaryDirectory() as td, mock.patch.object(module,'write_manifest',side_effect=AssertionError('no writes')), \
                mock.patch('sys.stdout',new_callable=io.StringIO) as output:
            self.assertEqual(module.main(['--kit-root',td,'--self-check']),0)
            result=json.loads(output.getvalue());self.assertEqual(result['network_calls'],0)
            self.assertFalse(result['files_written']);self.assertEqual(list(Path(td).iterdir()),[])


class NonblockingCoordinationObservationTests(unittest.TestCase):
    def fixture(self):
        from datetime import datetime, timezone
        now=datetime(2026,11,25,tzinfo=timezone.utc)
        doc=dict(schema='KHATTRI_COORDINATION_STATUS_V1',observed_utc=now.isoformat(),
                 repo_head='a'*40,watcher_head='a'*40,watcher='polling',merge_inflight=False,
                 sync_inflight=False,loops_running=True,progress_updates=3,self_improvement_updates=1)
        return doc,now

    def test_fresh_clear_snapshot_never_grants_merge_or_stops_loops(self):
        import copy
        doc,now=self.fixture();original=copy.deepcopy(doc)
        result=module.coordination_observation(doc,expected_head='a'*40,now=now)
        self.assertEqual(result['state'],'no_overlap_reported_not_permission')
        self.assertEqual(result['watcher'],'reported_polling');self.assertEqual(result['active_loops'],'reported_running')
        self.assertFalse(result['merge_authorized']);self.assertFalse(result['files_written']);self.assertEqual(doc,original)

    def test_busy_and_overlap_hold_without_losing_reported_progress(self):
        for merge,sync,state in ((True,False,'operation_inflight'),(False,True,'operation_inflight'),(True,True,'overlap_reported')):
            doc,now=self.fixture();doc.update(merge_inflight=merge,sync_inflight=sync,watcher='syncing' if sync else 'idle')
            result=module.coordination_observation(doc,expected_head='a'*40,now=now)
            self.assertEqual(result['state'],state);self.assertEqual(result['merge_sync_gate'],'hold')
            self.assertEqual(result['progress_updates'],3);self.assertEqual(result['self_improvement_updates'],1)

    def test_stale_future_mismatch_and_malformed_inputs_never_claim_live_clear(self):
        from datetime import timedelta
        doc,now=self.fixture()
        for delta,state in ((91,'observation_stale'),(-1,'observation_future')):
            result=module.coordination_observation(doc,expected_head='a'*40,now=now+timedelta(seconds=delta))
            self.assertEqual(result['state'],state);self.assertEqual(result['active_loops'],'unknown')
        doc['watcher_head']='b'*40
        self.assertEqual(module.coordination_observation(doc,expected_head='a'*40,now=now)['state'],'head_mismatch')
        for key,value in (('progress_updates',True),('watcher','private-do-not-forward'),('sync_inflight',True)):
            doc,now=self.fixture();doc[key]=value
            result=module.coordination_observation(doc,expected_head='a'*40,now=now)
            self.assertEqual(result['state'],'invalid');self.assertNotIn('private-do-not-forward',json.dumps(result))

    def test_manifest_reads_only_expected_record_and_does_not_write(self):
        doc,now=self.fixture()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir()
            (root/'VERSION.json').write_text(json.dumps({'main_commit':'a'*40}))
            path=runtime/'coordination-status.json';path.write_text(json.dumps(doc));original=path.read_bytes()
            snapshot=module.build_manifest(root,runtime,now=now)
            self.assertEqual(snapshot['coordination']['state'],'no_overlap_reported_not_permission')
            self.assertEqual(path.read_bytes(),original);self.assertEqual(len(list(runtime.iterdir())),1)


class UpdateReadinessProgressTests(unittest.TestCase):
    def test_progress_advances_without_authorizing_merge_or_deploy(self):
        tests={};coord={};ready={}
        def view(): return module.update_readiness_progress(tests,coord,ready)
        self.assertEqual(view()['scoped_progress_percent'],0)
        tests.update(state='recorded',passed=4,failed=0,errors=0)
        self.assertEqual(view()['scoped_progress_percent'],25)
        coord['state']='no_overlap_reported_not_permission'
        self.assertEqual(view()['scoped_progress_percent'],50)
        ready['pr_state']='snapshot_checks_passed_not_authorization'
        self.assertEqual(view()['scoped_progress_percent'],75)
        ready['correlated_records']=len(module.EVIDENCE_AREAS)
        result=view();self.assertEqual(result['scoped_progress_percent'],100)
        self.assertIsNone(result['overall_completion_percent'])
        self.assertFalse(result['merge_authorized']);self.assertFalse(result['deployment_authorized'])
        self.assertIn('cutover',result['deploy_status'])
        tests['failed']=1
        self.assertEqual(view()['repo_status'],'hold');self.assertEqual(view()['merge_status'],'hold')

    def test_stale_tests_and_busy_coordination_regress_not_sticky_green(self):
        result=module.update_readiness_progress(dict(state='stale',passed=4,failed=0,errors=0),
            dict(state='operation_inflight'),{})
        self.assertEqual(result['scoped_progress_percent'],0)
        self.assertFalse(result['active_loops_modified'])


class UnifiedReadinessOutputTests(unittest.TestCase):
    def test_readiness_cli_includes_coordination_and_progress_without_writes(self):
        import io
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);out=io.StringIO()
            with redirect_stdout(out):
                code=module.main(['--kit-root',str(root),'--readiness-only','--expected-head','a'*40])
            doc=json.loads(out.getvalue())
            self.assertEqual(code,2)
            self.assertEqual(doc['coordination']['state'],'missing')
            self.assertEqual(doc['consolidated_status']['watcher'],'unknown')
            self.assertEqual(doc['consolidated_status']['merge_status'],doc['update_progress']['merge_status'])
            self.assertEqual(doc['consolidated_status']['scoped_progress_percent'],doc['update_progress']['scoped_progress_percent'])
            self.assertFalse(doc['consolidated_status']['laptop_verified'])
            self.assertEqual(doc['update_progress']['scoped_progress_percent'],0)
            self.assertFalse(doc['update_progress']['deployment_authorized'])
            self.assertEqual(list(root.iterdir()),[])


class ConsolidatedStatusViewTests(unittest.TestCase):
    def test_existing_manifest_unifies_status_and_stale_is_not_healthy(self):
        from datetime import datetime, timezone, timedelta
        now=datetime(2026,11,25,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir()
            stamp=(now-timedelta(seconds=181)).isoformat()
            (runtime/'heartbeat.json').write_text(json.dumps(dict(ok=True,updated_at_utc=stamp)))
            snapshot=module.build_manifest(root,runtime,now=now)
            view=snapshot['consolidated_status']
            self.assertEqual(view['laptop_worker']['state'],'stale')
            self.assertEqual(view['laptop_worker']['health'],'unknown')
            self.assertEqual(view['laptop_worker']['last_seen_utc'],stamp)
            self.assertEqual(view['watcher'],'unknown')
            self.assertEqual(view['overall_completion_percent'],None)
            self.assertFalse(view['laptop_verified']);self.assertFalse(view['deployment_authorized'])
            self.assertEqual(view['deploy_status'],snapshot['update_progress']['deploy_status'])
            self.assertEqual(len(list(runtime.iterdir())),1)
            (runtime/'heartbeat.json').write_text(json.dumps(dict(ok=True,updated_at_utc=now.isoformat())))
            current=module.build_manifest(root,runtime,now=now)['consolidated_status']
            self.assertEqual(current['laptop_worker']['health'],'reported_ok')
            self.assertFalse(current['laptop_verified'])


class UpdaterProducerTimestampTests(unittest.TestCase):
    def test_real_updater_timestamp_and_legacy_alias_do_not_mask_bad_canonical(self):
        from datetime import datetime, timezone, timedelta
        now=datetime(2026,11,25,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir()
            path=runtime/'auto-updater-status.json'
            stamp=now.isoformat()
            cases=[({'updated_utc':stamp},'current'),
                   ({'generated_utc':stamp},'current'),
                   ({'updated_utc':None,'generated_utc':stamp},'missing'),
                   ({'updated_utc':(now-timedelta(seconds=601)).isoformat(),'generated_utc':stamp},'stale'),
                   ({'updated_utc':(now+timedelta(seconds=1)).isoformat()},'future')]
            for fields,state in cases:
                with self.subTest(state=state,fields=fields):
                    path.write_text(json.dumps(dict(current_version='11.38.0',**fields)))
                    snapshot=module.build_manifest(root,runtime,now=now)
                    self.assertEqual(snapshot['source_observations']['updater']['state'],state)
                    self.assertEqual(snapshot['consolidated_status']['updater']['state'],state)
            self.assertEqual(len(list(runtime.iterdir())),1)


class ExistingSupervisorObservationTests(unittest.TestCase):
    def test_supervisor_report_is_redacted_and_stale_never_means_running(self):
        from datetime import datetime, timezone, timedelta
        now=datetime(2026,11,25,tzinfo=timezone.utc)
        doc=dict(schema='KHATTRI_CORE_SUPERVISOR_V1',loop='watch',supervisor_state='running',
                 publish_authorized=False,sidecars={'KHATTRI-SCHEDULER':dict(state='owned_running',pid=123)},
                 respawns_total=2,generated_utc=now.isoformat(),reason='private-do-not-forward')
        view=module.supervisor_observation(doc,now=now)
        self.assertEqual(view['reported_state'],'running');self.assertEqual(view['owned_roles_reported'],1)
        self.assertFalse(view['native_ownership_verified'])
        self.assertNotIn('private-do-not-forward',json.dumps(view));self.assertNotIn('pid',json.dumps(view))
        stale=module.supervisor_observation(doc,now=now+timedelta(seconds=181))
        self.assertEqual(stale['state'],'stale');self.assertEqual(stale['reported_state'],'unknown')
        doc['sidecars']['untrusted-role']={}
        self.assertEqual(module.supervisor_observation(doc,now=now)['state'],'invalid')
        doc['supervisor_state']=[]
        self.assertEqual(module.supervisor_observation(doc,now=now)['state'],'invalid')

    def test_existing_supervisor_file_appears_in_snapshot_without_writes(self):
        from datetime import datetime, timezone
        now=datetime(2026,11,25,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir()
            (runtime/'core-supervisor-status.json').write_text(json.dumps(dict(
                schema='KHATTRI_CORE_SUPERVISOR_V1',loop='watch',supervisor_state='degraded',
                publish_authorized=False,sidecars={},respawns_total=0,generated_utc=now.isoformat())))
            snapshot=module.build_manifest(root,runtime,now=now)
            self.assertEqual(snapshot['supervisor']['reported_state'],'degraded')
            self.assertEqual(snapshot['consolidated_status']['supervisor'],snapshot['supervisor'])
            self.assertEqual(len(list(runtime.iterdir())),1)


class HistoricalDriveRouteRegressionTests(unittest.TestCase):
    def test_archived_runtime_cannot_be_advertised_as_current_mirror(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            sources=module.build_manifest(root,root/'runtime')['sources']
            self.assertIsNone(sources['google_drive_folder_ids']['runtime_mirror'])
            route=sources['google_drive_route_observation']
            self.assertEqual(route['historical_runtime_folder_id'],'1uHhr6rudqBtoHv7LlWy46UWLcED37s1F')
            self.assertFalse(route['current_runtime_provider_route_verified'])
            self.assertFalse(route['installed_update_watch_route_verified'])
            self.assertEqual(route['historical_runtime_scope'],'archived_copy_not_live_status_source')
            sources['google_drive_folder_ids']['runtime_mirror']='untrusted-fixture'
            again=module.build_manifest(root,root/'runtime')['sources']
            self.assertIsNone(again['google_drive_folder_ids']['runtime_mirror'])
            self.assertEqual(list(root.iterdir()),[])
