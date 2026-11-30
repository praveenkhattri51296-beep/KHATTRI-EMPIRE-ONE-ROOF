import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kit-source-v11.23" / "app" / "scripts"))
import telegram_status_notifier as tsn  # noqa: E402


class TestTelegramStatusNotifier(unittest.TestCase):
    def test_optional_settings_refuse_ambiguous_invalid_and_large_bytes(self):
        variants = [b'TELEGRAM_CHAT_ID=first\nTELEGRAM_CHAT_ID=second\n',
                    b'TELEGRAM_CHAT_ID=bad\xffvalue\n', b'X=' + b'x' * 262145]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fixture-settings'
            for raw in variants:
                path.write_bytes(raw)
                with self.subTest(size=len(raw)):
                    self.assertEqual(tsn.load_dotenv_file(path), {})
                    self.assertEqual(path.read_bytes(), raw)
            path.write_bytes(b'# comment\nEXTRA="preserved"\nTELEGRAM_CHAT_ID=fixture\n')
            self.assertEqual(tsn.load_dotenv_file(path), {'EXTRA': 'preserved', 'TELEGRAM_CHAT_ID': 'fixture'})
            alias = Path(tmp) / 'alias'; alias.symlink_to(path)
            self.assertEqual(tsn.load_dotenv_file(alias), {})

    def test_local_status_refuses_ambiguous_nonfinite_and_oversized_input(self):
        variants = [b'{"feed_health":"BAD","feed_health":"LIVE"}',
                    b'{"readiness_pct":NaN}', b'{"extra":1e9999}',
                    b'{"feed_health":"LIVE"}' + b' ' * 262145]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'status.json'
            for raw in variants:
                path.write_bytes(raw)
                with self.subTest(size=len(raw)):
                    self.assertEqual(tsn._read_json(path), {})
                    self.assertEqual(path.read_bytes(), raw)
            raw = b'{"feed_health":"LIVE","extra":{"text":"preserved"}}'
            path.write_bytes(raw)
            self.assertEqual(tsn._read_json(path), json.loads(raw))
            self.assertEqual(path.read_bytes(), raw)

    def test_local_status_refuses_linked_files_without_reading_them(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); path = root / 'status.json'
            raw = b'{"feed_health":"LIVE"}'; path.write_bytes(raw)
            hardlink = root / 'hard.json'; os.link(path, hardlink)
            self.assertEqual(tsn._read_json(hardlink), {})
            alias = root / 'alias.json'; alias.symlink_to(path)
            self.assertEqual(tsn._read_json(alias), {})
            self.assertEqual(path.read_bytes(), raw)

    def test_readiness_extremes_stay_unknown_without_formatter_crash(self):
        for readiness in (10 ** 1000, True, float('nan'), float('inf'), -1, 101):
            with self.subTest(kind=type(readiness).__name__):
                self.assertIn('Readiness: UNKNOWN', tsn.format_status_message({'readiness_pct': readiness}, {}))

    def test_secret_bearing_messages_are_refused_before_transport(self):
        messages = ['status ghp_synthetic_fixture_only', '-----BEGIN PRIVATE KEY-----',
                    'status ya29.synthetic_fixture_only', 'token 123:fixture', 'अ' * 3000]
        for text in messages:
            with self.subTest(kind=messages.index(text)), \
                 patch.object(tsn.urllib.request, 'build_opener') as build:
                self.assertFalse(tsn.send_telegram_message('123:fixture', '456', text))
                build.assert_not_called()

    def test_display_control_characters_are_withheld_before_transport(self):
        # Preserve normal Hindi/English and line breaks, but never visual spoofing.
        controls = [chr(code) for code in (*range(32), *range(127, 160)) if code != 10]
        controls += list('\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u2028\u2029')
        for control in controls:
            text = 'status ' + control + 'LIVE'
            with self.subTest(codepoint=ord(control)), \
                 patch.object(tsn.urllib.request, 'build_opener') as build:
                self.assertFalse(tsn.send_telegram_message('123:fixture', '456', text))
                build.assert_not_called()
        self.assertTrue(tsn._message_safe('स्थिति UNKNOWN\nSafety: disabled'))
        self.assertTrue(tsn._message_safe('क्\u200dष UNKNOWN\nSafety: disabled'))

    def test_display_control_snapshot_is_withheld_without_mutating_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'auto-updater-status.json'
            for control in ('\r', '\u202e', '\u2066', '\u2028'):
                raw = json.dumps({'mode': 'unknown' + control + 'LIVE'}).encode('utf-8')
                path.write_bytes(raw)
                with self.subTest(codepoint=ord(control)), \
                     patch.dict(tsn.os.environ, {}, clear=True), \
                     patch.object(tsn, 'send_telegram_message') as send:
                    ok, message = tsn.notify_once(root)
                    self.assertFalse(ok)
                    self.assertIn('withheld', message)
                    self.assertNotIn(control, message)
                    send.assert_not_called()
                    self.assertEqual(path.read_bytes(), raw)

    def test_missing_firewall_refuses_even_clean_message_before_transport(self):
        with patch.object(tsn.importlib.util, 'spec_from_file_location', return_value=None), \
             patch.object(tsn.urllib.request, 'build_opener') as build:
            self.assertFalse(tsn.send_telegram_message('123:fixture', '456', 'status unknown'))
        build.assert_not_called()

    def test_secret_snapshot_is_not_returned_or_sent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); path = root / 'trading-status.json'
            raw = b'{"feed_health":"ghp_synthetic_fixture_only"}'; path.write_bytes(raw)
            with patch.dict(tsn.os.environ, {}, clear=True), \
                 patch.object(tsn, 'send_telegram_message') as send:
                ok, message = tsn.notify_once(root)
            self.assertFalse(ok)
            self.assertNotIn('ghp_', message)
            self.assertIn('withheld', message)
            send.assert_not_called()
            self.assertEqual(path.read_bytes(), raw)

    def test_http_success_requires_explicit_provider_acknowledgement(self):
        import io
        from contextlib import contextmanager
        @contextmanager
        def response(raw):
            stream = io.BytesIO(raw); stream.status = 200
            yield stream
        for raw, expected in ((b'{"ok":true,"result":{"message_id":7,"chat":{"id":456}}}', True),
                              (b'{"ok":true}', False), (b'{"ok":false}', False),
                              (b'{}', False), (b'{"ok":1}', False),
                              (b'{"ok":false,"ok":true}', False), (b'not-json', False),
                              (b'{"ok":true,"extra":NaN}', False),
                              (b'{"ok":true,"extra":1e9999}', False),
                              (b'\xff', False), (b' ' * (tsn.MAX_RESPONSE_BYTES + 1), False)):
            opener = Mock()
            opener.open.return_value = response(raw)
            with self.subTest(length=len(raw), expected=expected), \
                    patch.object(tsn.urllib.request, 'urlopen', side_effect=AssertionError('default transport forbidden')), \
                    patch.object(tsn.urllib.request, 'build_opener', return_value=opener):
                self.assertIs(tsn.send_telegram_message('123:fixture', '456', 'fixture'), expected)

    def test_delivery_network_error_is_reported_without_exception(self):
        opener = Mock()
        opener.open.side_effect = OSError('private-fixture')
        with patch.object(tsn.urllib.request, 'urlopen', side_effect=AssertionError('default transport forbidden')), \
                patch.object(tsn.urllib.request, 'build_opener', return_value=opener):
            self.assertFalse(tsn.send_telegram_message('123:fixture', '456', 'fixture'))

    def test_private_transport_disables_redirects_and_environment_proxies(self):
        import io
        response = io.BytesIO(b'{"ok":true,"result":{"message_id":7,"chat":{"id":456}}}'); response.status = 200
        opener = Mock(); opener.open.return_value = response
        with patch.object(tsn.urllib.request, 'urlopen', side_effect=AssertionError('default transport forbidden')), \
                patch.object(tsn.urllib.request, 'build_opener', return_value=opener) as build:
            self.assertTrue(tsn.send_telegram_message('123:fixture', '456', 'fixture'))
        handlers = build.call_args.args
        self.assertTrue(any(isinstance(h, tsn.urllib.request.ProxyHandler) and h.proxies == {} for h in handlers))
        redirect = next(h for h in handlers if isinstance(h, tsn.urllib.request.HTTPRedirectHandler))
        self.assertIsNone(redirect.redirect_request(None, None, 302, 'fixture', {}, 'https://example.invalid/'))
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, 'https://api.telegram.org/bot123:fixture/sendMessage')
        self.assertEqual(opener.open.call_args.kwargs['timeout'], 15)

    def test_invalid_request_inputs_refuse_before_transport_construction(self):
        for token, chat, text in ((None, 'fixture', 'fixture'), ('fixture/../route', 'fixture', 'fixture'),
                                   ('123:fixture', '', 'fixture'), ('123:fixture', 'fixture', None),
                                   ('123:fixture', 'fixture', 'x' * 4097)):
            with self.subTest(kind=type(token).__name__), \
                    patch.object(tsn.urllib.request, 'urlopen', side_effect=AssertionError('must not send')), \
                    patch.object(tsn.urllib.request, 'build_opener') as build:
                self.assertFalse(tsn.send_telegram_message(token, chat, text))
                build.assert_not_called()

    def test_missing_status_is_unknown_not_live_or_zero_readiness(self):
        for stages in (None, [], 'invalid', 1):
            with self.subTest(stages=stages):
                trading = {} if stages is None else {'readiness_stages': stages}
                msg = tsn.format_status_message(trading, {})
                self.assertNotIn('LIVE STATUS', msg)
                self.assertIn('LOCAL SNAPSHOT', msg)
                self.assertIn('Readiness: UNKNOWN', msg)
                self.assertNotIn('Readiness: 0%', msg)
                self.assertIn('live_orders=UNKNOWN', msg)
                self.assertIn('not verified', msg)
                self.assertEqual(trading, {} if stages is None else {'readiness_stages': stages})

    def test_format_status_message_preserves_safety_fields(self):
        trading = {
            "feed_health": "LIVE",
            "active_regime": "CASH",
            "readiness_pct": 0,
            "live_orders": 0,
            "paper_simulation_state": "DISABLED",
            "readiness_stages": {
                "historical_oos_points": 0,
                "historical_oos_close_target": 1000,
                "forward_paper_points": 0,
                "forward_close_target": 50,
                "live_release": "DISABLED",
            },
        }
        updater = {"current_version": "11.42.0", "mode": "watch"}
        msg = tsn.format_status_message(trading, updater)
        self.assertIn("Feed: LIVE", msg)
        self.assertIn("live_orders=0", msg)
        self.assertIn("live_release=DISABLED", msg)
        self.assertIn("OOS: 0/1000", msg)

    def test_missing_native_or_hosted_evidence_does_not_gate_visibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)
            (rt / ".mirror-status.json").write_bytes(b'{"state":"v1_home_missing"}')
            (rt / "core-supervisor-status.json").write_bytes(b'{"supervisor_state":"holding"}')
            (rt / "auto-updater-status.json").write_text(json.dumps({"current_version": "11.42.0", "mode": "watch"}))
            before = {p: p.read_bytes() for p in rt.iterdir()}
            with (patch.dict(tsn.os.environ, {"TELEGRAM_BOT_TOKEN": "fixture", "TELEGRAM_CHAT_ID": "fixture"}, clear=True),
                  patch.object(tsn, "send_telegram_message", return_value=True) as send):
                triggered, msg = tsn.notify_once(rt)
            self.assertTrue(triggered)
            self.assertIn("Updater: v11.42.0 (watch)", msg)
            send.assert_called_once_with("fixture", "fixture", msg)
            self.assertEqual({p: p.read_bytes() for p in rt.iterdir()}, before)

    def test_notify_once_skips_network_when_env_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)
            (rt / "trading-status.json").write_text(json.dumps({"feed_health": "LIVE"}), encoding="utf-8")
            ok, msg = tsn.notify_once(rt, env_path=rt / ".env")
            self.assertFalse(ok)
            self.assertIn("Feed: LIVE", msg)


if __name__ == "__main__":
    unittest.main()


class MilestoneDeliveryTests(unittest.TestCase):
    def fixture(self, root, state='running'):
        from datetime import datetime, timezone
        (root/'core-supervisor-status.json').write_text(json.dumps(dict(
            schema='KHATTRI_CORE_SUPERVISOR_V1', generated_utc=datetime.fromtimestamp(1000,timezone.utc).isoformat(),
            supervisor_state=state,publish_authorized=False)))

    def test_production_default_defers_without_credentials_or_network(self):
        with tempfile.TemporaryDirectory() as td,patch.dict(tsn.os.environ,{},clear=True),patch.object(tsn,'send_telegram_message') as send:
            root=Path(td);self.fixture(root)
            self.assertEqual(tsn.milestone_tick(root,now=1000),'defer')
            self.assertEqual(tsn.milestone_tick(root,now=1010),'backoff')
            send.assert_not_called()

    def test_success_deduplicates_across_restart_and_transition(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root);send=Mock(return_value='sent')
            self.assertEqual(tsn.milestone_tick(root,now=1000,sender=send),'sent')
            self.assertEqual(tsn.milestone_tick(root,now=1001,sender=send),'deduplicated')
            self.fixture(root,'degraded')
            self.assertEqual(tsn.milestone_tick(root,now=1002,sender=send),'sent')
            self.assertEqual(send.call_count,2)

    def test_definite_no_send_retries_with_backoff_then_succeeds(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root);send=Mock(side_effect=['defer','sent'])
            self.assertEqual(tsn.milestone_tick(root,now=1000,sender=send),'defer')
            self.assertEqual(tsn.milestone_tick(root,now=1059,sender=send),'backoff')
            self.assertEqual(tsn.milestone_tick(root,now=1060,sender=send),'sent')
            self.assertEqual(send.call_count,2)

    def test_ambiguous_result_and_crash_intent_are_never_replayed(self):
        for result in ('unknown',RuntimeError('fixture')):
            with self.subTest(result=type(result).__name__),tempfile.TemporaryDirectory() as td:
                root=Path(td);self.fixture(root)
                send=Mock(side_effect=result) if isinstance(result,Exception) else Mock(return_value=result)
                self.assertEqual(tsn.milestone_tick(root,now=1000,sender=send),'unknown')
                self.assertEqual(tsn.milestone_tick(root,now=1100,sender=send),'unknown')
                self.assertEqual(send.call_count,1)
                doc=tsn._read_json(root/tsn.MILESTONE_OUTBOX);doc['pending']['phase']='inflight'
                tsn._save_milestones(root,doc)
                self.assertEqual(tsn.milestone_tick(root,now=1200,sender=send),'unknown')
                self.assertEqual(send.call_count,1)

    def test_failed_intent_write_never_sends(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root);send=Mock()
            with patch.object(tsn,'_save_milestones',side_effect=OSError('fixture')),self.assertRaises(OSError):
                tsn.milestone_tick(root,now=1000,sender=send)
            send.assert_not_called()

    def test_stale_corrupt_and_linked_outbox_never_send(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root);send=Mock()
            self.assertEqual(tsn.milestone_tick(root,now=1200,sender=send),'stale')
            target=root/tsn.MILESTONE_OUTBOX;target.write_text('{broken')
            self.assertEqual(tsn.milestone_tick(root,now=1000,sender=send),'hold')
            target.unlink();target.symlink_to(root/'core-supervisor-status.json')
            self.assertEqual(tsn.milestone_tick(root,now=1000,sender=send),'hold')
            send.assert_not_called()

    def test_nightly_production_writer_calls_hook_without_failing_status(self):
        import runpy
        nightly=runpy.run_path(str(Path(tsn.__file__).with_name('nightly_status.py')))
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);hook=Mock(side_effect=OSError('fixture'))
            with patch.dict(nightly['_write_once'].__globals__,build_status=Mock(return_value={})), \
                 patch('runpy.run_path',return_value={'milestone_tick':hook}):
                self.assertEqual(nightly['_write_once'](root,root,root/'nightly-status.json'),0)
            hook.assert_called_once_with(root)


    def test_post_send_persistence_failure_leaves_inflight_not_replayed(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root);send=Mock(return_value='sent')
            save=tsn._save_milestones
            calls=[]
            def flaky(runtime,doc):
                calls.append(1)
                if len(calls)==3:raise OSError('fixture')
                return save(runtime,doc)
            with patch.object(tsn,'_save_milestones',side_effect=flaky),self.assertRaises(OSError):
                tsn.milestone_tick(root,now=1000,sender=send)
            self.assertEqual(tsn.milestone_tick(root,now=1010,sender=send),'unknown')
            self.assertEqual(send.call_count,1)


class MilestoneReconciliationTests(unittest.TestCase):
    def fixture(self, root):
        import hashlib
        from datetime import datetime, timezone
        (root/'core-supervisor-status.json').write_text(json.dumps(dict(
            schema='KHATTRI_CORE_SUPERVISOR_V1', generated_utc=datetime.fromtimestamp(1000,timezone.utc).isoformat(),
            supervisor_state='running',publish_authorized=False)))
        self.assertEqual(tsn.milestone_tick(root,now=1000,sender=Mock(return_value='unknown')),'unknown')
        raw=(root/tsn.MILESTONE_OUTBOX).read_bytes()
        return dict(schema='KHATTRI_TELEGRAM_RECONCILE_V1',outbox_sha256=hashlib.sha256(raw).hexdigest(),
                    sequence=1,state='running',decision='retire_without_resend')

    def test_exact_retirement_never_resends_or_claims_delivery_and_unblocks_new_state(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);decision=self.fixture(root)
            receipt=root/tsn.MILESTONE_RECONCILE;receipt.write_text(json.dumps(decision));original=receipt.read_bytes()
            send=Mock(return_value='sent')
            self.assertEqual(tsn.milestone_tick(root,now=1001,sender=send),'retired_without_resend')
            send.assert_not_called()
            doc=tsn._read_json(root/tsn.MILESTONE_OUTBOX)
            self.assertFalse(doc['last_reconciliation']['delivery_confirmed'])
            self.assertIsNone(doc['pending'])
            self.assertEqual(tsn.milestone_tick(root,now=1002,sender=send),'deduplicated')
            report=tsn._read_json(root/'core-supervisor-status.json');report['supervisor_state']='degraded'
            (root/'core-supervisor-status.json').write_text(json.dumps(report))
            self.assertEqual(tsn.milestone_tick(root,now=1003,sender=send),'sent')
            self.assertEqual(send.call_count,1)
            self.assertEqual(receipt.read_bytes(),original)

    def test_stale_wrong_scope_and_replay_requests_do_not_clear_unknown(self):
        variants=[{'sequence':2},{'sequence':True},{'state':'degraded'},
                  {'outbox_sha256':'0'*64},{'decision':'retry'},
                  {'decision':'delivered'},{'extra_path':'untrusted'}]
        for changes in variants:
            with self.subTest(changes=changes),tempfile.TemporaryDirectory() as td:
                root=Path(td);decision=self.fixture(root);decision.update(changes)
                (root/tsn.MILESTONE_RECONCILE).write_text(json.dumps(decision))
                before=(root/tsn.MILESTONE_OUTBOX).read_bytes();send=Mock()
                self.assertEqual(tsn.milestone_tick(root,now=1001,sender=send),'unknown')
                self.assertEqual((root/tsn.MILESTONE_OUTBOX).read_bytes(),before)
                send.assert_not_called()

    def test_failed_retirement_write_preserves_unknown_and_retries_only_local_decision(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);decision=self.fixture(root)
            (root/tsn.MILESTONE_RECONCILE).write_text(json.dumps(decision));send=Mock()
            before=(root/tsn.MILESTONE_OUTBOX).read_bytes()
            with patch.object(tsn,'_save_milestones',side_effect=OSError('fixture')),self.assertRaises(OSError):
                tsn.milestone_tick(root,now=1001,sender=send)
            self.assertEqual((root/tsn.MILESTONE_OUTBOX).read_bytes(),before)
            self.assertEqual(tsn.milestone_tick(root,now=1002,sender=send),'retired_without_resend')
            send.assert_not_called()

    def test_receipt_symlink_or_corrupt_json_cannot_reconcile(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);decision=self.fixture(root);target=root/tsn.MILESTONE_RECONCILE;send=Mock()
            target.write_text('{bad')
            self.assertEqual(tsn.milestone_tick(root,now=1001,sender=send),'unknown')
            target.unlink();other=root/'decision.json';other.write_text(json.dumps(decision));target.symlink_to(other)
            self.assertEqual(tsn.milestone_tick(root,now=1002,sender=send),'unknown')
            send.assert_not_called()

    def test_old_receipt_cannot_clear_later_event(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);decision=self.fixture(root)
            (root/tsn.MILESTONE_RECONCILE).write_text(json.dumps(decision))
            self.assertEqual(tsn.milestone_tick(root,now=1001,sender=Mock()),'retired_without_resend')
            report=tsn._read_json(root/'core-supervisor-status.json');report['supervisor_state']='degraded'
            (root/'core-supervisor-status.json').write_text(json.dumps(report));send=Mock(return_value='unknown')
            self.assertEqual(tsn.milestone_tick(root,now=1002,sender=send),'unknown')
            self.assertEqual(tsn.milestone_tick(root,now=1003,sender=send),'unknown')
            self.assertEqual(send.call_count,1)


@unittest.skipUnless(tsn.os.name == 'posix', 'POSIX directory durability')
class MilestoneDirectoryDurabilityTests(unittest.TestCase):
    fixture = MilestoneDeliveryTests.fixture

    def test_inflight_directory_fsync_precedes_sender(self):
        import stat
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root);real=tsn.os.fsync;durable=[]
            def sync(fd):
                real(fd)
                if stat.S_ISDIR(tsn.os.fstat(fd).st_mode):
                    durable.append(tsn._read_json(root/tsn.MILESTONE_OUTBOX))
            def send(text):
                self.assertEqual(len(durable),2)
                self.assertEqual(durable[-1]['pending']['phase'],'inflight')
                return 'sent'
            with patch.object(tsn.os,'fsync',side_effect=sync):
                self.assertEqual(tsn.milestone_tick(root,now=1000,sender=send),'sent')
            self.assertEqual(len(durable),3)
            self.assertIsNone(durable[-1]['pending'])
            self.assertEqual(list(root.glob('.telegram-milestones-*')),[])

    def test_failed_directory_sync_blocks_delivery_and_inflight_is_not_replayed(self):
        import stat
        for fail_at in (1,2):
            with self.subTest(fail_at=fail_at),tempfile.TemporaryDirectory() as td:
                root=Path(td);self.fixture(root);real=tsn.os.fsync;count=0;send=Mock(return_value='sent')
                def sync(fd):
                    nonlocal count
                    if stat.S_ISDIR(tsn.os.fstat(fd).st_mode):
                        count+=1
                        if count==fail_at:raise OSError('fixture directory sync failed')
                    return real(fd)
                with patch.object(tsn.os,'fsync',side_effect=sync),self.assertRaises(OSError):
                    tsn.milestone_tick(root,now=1000,sender=send)
                send.assert_not_called()
                self.assertEqual(list(root.glob('.telegram-milestones-*')),[])
                result=tsn.milestone_tick(root,now=1001,sender=send)
                if fail_at==2:
                    self.assertEqual(result,'unknown');send.assert_not_called()
                else:
                    self.assertEqual(result,'sent');send.assert_called_once()

    def test_directory_descriptor_closed_when_fsync_fails(self):
        import stat
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root);real=tsn.os.fsync;descriptors=[]
            def sync(fd):
                if stat.S_ISDIR(tsn.os.fstat(fd).st_mode):
                    descriptors.append(fd);raise OSError('fixture')
                return real(fd)
            with patch.object(tsn.os,'fsync',side_effect=sync),self.assertRaises(OSError):
                tsn._save_milestones(root,{'fixture':True})
            self.assertEqual(len(descriptors),1)
            with self.assertRaises(OSError):tsn.os.fstat(descriptors[0])


class MilestoneOutboxInvariantTests(unittest.TestCase):
    fixture = MilestoneDeliveryTests.fixture

    def assert_held(self, doc):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root);target=root/tsn.MILESTONE_OUTBOX
            raw=json.dumps(doc).encode();target.write_bytes(raw);send=Mock()
            with patch.object(tsn,'_save_milestones') as save:
                self.assertEqual(tsn.milestone_tick(root,now=1000,sender=send),'hold')
            send.assert_not_called();save.assert_not_called()
            self.assertEqual(target.read_bytes(),raw)

    def valid(self):
        return dict(schema=tsn.MILESTONE_SCHEMA,sequence=1,last_state='running',
                    pending=dict(state='running',phase='pending',attempts=0,next_at=1000))

    def test_missing_mandatory_fields_hold_without_reinitializing_or_sending(self):
        for key in ('schema','sequence','last_state','pending'):
            with self.subTest(key=key):
                doc=self.valid();del doc[key];self.assert_held(doc)

    def test_sequence_and_last_state_must_describe_same_event(self):
        for changes in ({'sequence':0},{'sequence':0,'pending':None},
                        {'last_state':None},{'last_state':[]},{'sequence':True}):
            with self.subTest(changes=changes):
                doc=self.valid();doc.update(changes);self.assert_held(doc)

    def test_pending_event_state_must_match_last_observed_state(self):
        for phase in ('pending','inflight','unknown'):
            with self.subTest(phase=phase):
                doc=self.valid();doc['pending'].update(state='stopped',phase=phase)
                self.assert_held(doc)

    def test_invalid_retry_time_including_huge_json_integer_holds(self):
        for value in (-1,True,10**1000,float('inf'),float('nan')):
            with self.subTest(kind=type(value).__name__,negative=value == -1):
                doc=self.valid();doc['pending']['next_at']=value;self.assert_held(doc)

    def test_huge_caller_time_holds_before_read_or_write(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);send=Mock()
            with patch.object(tsn,'_read_json') as read,patch.object(tsn,'_save_milestones') as save:
                self.assertEqual(tsn.milestone_tick(root,now=10**1000,sender=send),'hold')
            read.assert_not_called();save.assert_not_called();send.assert_not_called()
            self.assertEqual(list(root.iterdir()),[])


class MilestonePublicationIdentityTests(unittest.TestCase):
    fixture = MilestoneDeliveryTests.fixture

    def test_substituted_scratch_is_neither_published_nor_deleted(self):
        for kind in ('regular','symlink','mutated'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as td:
                root=Path(td);self.fixture(root);real=tsn.os.fsync;changed=False;send=Mock()
                unrelated=root/'unrelated';unrelated.write_bytes(b'preserve unrelated')
                def sync(fd):
                    nonlocal changed
                    real(fd)
                    if not changed:
                        changed=True;scratch=next(root.glob('.telegram-milestones-*.tmp'))
                        if kind=='mutated':scratch.write_bytes(b'{}')
                        else:
                            scratch.rename(root/'parked-original')
                            if kind=='symlink':scratch.symlink_to(unrelated)
                            else:scratch.write_bytes(b'replacement')
                with patch.object(tsn.os,'fsync',side_effect=sync),self.assertRaisesRegex(OSError,'staged outbox changed'):
                    tsn.milestone_tick(root,now=1000,sender=send)
                send.assert_not_called();self.assertFalse((root/tsn.MILESTONE_OUTBOX).exists())
                self.assertEqual(unrelated.read_bytes(),b'preserve unrelated')
                scratch=list(root.glob('.telegram-milestones-*.tmp'))
                if kind=='mutated':self.assertEqual(scratch,[])
                elif kind=='symlink':self.assertTrue(scratch[0].is_symlink())
                else:self.assertEqual(scratch[0].read_bytes(),b'replacement')

    def test_final_substitution_during_inflight_save_blocks_sender_and_is_preserved(self):
        for kind in ('regular','mutated'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as td:
                root=Path(td);self.fixture(root);target=root/tsn.MILESTONE_OUTBOX
                real=tsn.os.replace;calls=0;send=Mock()
                def replace(src,dst):
                    nonlocal calls
                    real(src,dst);calls+=1
                    if calls==2:
                        if kind=='regular':target.rename(root/'parked-inflight')
                        target.write_bytes(b'concurrent replacement')
                with patch.object(tsn.os,'replace',side_effect=replace),self.assertRaisesRegex(OSError,'published outbox changed'):
                    tsn.milestone_tick(root,now=1000,sender=send)
                send.assert_not_called();self.assertEqual(target.read_bytes(),b'concurrent replacement')
                self.assertEqual(list(root.glob('.telegram-milestones-*.tmp')),[])

    def test_oversized_or_nonfinite_outbox_never_creates_scratch(self):
        for doc,error in (({'data':'x'*tsn.MAX_STATUS_BYTES},OSError),({'value':float('nan')},ValueError)):
            with self.subTest(error=error),tempfile.TemporaryDirectory() as td:
                root=Path(td)
                with patch('tempfile.mkstemp') as stage,self.assertRaises(error):
                    tsn._save_milestones(root,doc)
                stage.assert_not_called();self.assertEqual(list(root.iterdir()),[])


class TelegramDestinationAcknowledgementTests(unittest.TestCase):
    fixture = MilestoneDeliveryTests.fixture

    def deliver(self,body,chat='456'):
        import io
        response=io.BytesIO(json.dumps(body).encode());response.status=200
        opener=Mock();opener.open.return_value=response
        with patch.object(tsn.urllib.request,'build_opener',return_value=opener):
            return tsn.send_telegram_message('123:fixture',chat,'fixture')

    def test_missing_malformed_or_wrong_destination_result_never_confirms_send(self):
        variants=[None,{},True,{'message_id':True,'chat':{'id':456}},
                  {'message_id':0,'chat':{'id':456}},{'message_id':-1,'chat':{'id':456}},
                  {'message_id':7,'chat':{'id':'456'}},{'message_id':7,'chat':{'id':True}},
                  {'message_id':7,'chat':{'id':789}},{'message_id':7,'chat':None}]
        for result in variants:
            with self.subTest(result=result):self.assertFalse(self.deliver({'ok':True,'result':result}))

    def test_matching_numeric_and_username_destinations_confirm_only_exact_target(self):
        self.assertTrue(self.deliver({'ok':True,'result':{'message_id':7,'chat':{'id':456}}}))
        self.assertTrue(self.deliver({'ok':True,'result':{'message_id':7,'chat':{'id':-100456}}},'-100456'))
        body={'ok':True,'result':{'message_id':7,'chat':{'id':-100456,'username':'Fixture_Channel'}}}
        self.assertTrue(self.deliver(body,'@fixture_channel'))
        self.assertFalse(self.deliver(body,'@another_channel'))

    def test_invalid_destination_refuses_before_transport(self):
        for chat in ('fixture','0','+456','0456',' 456','@bad','@bad/name','456\n'):
            with self.subTest(chat=chat),patch.object(tsn.urllib.request,'build_opener') as build:
                self.assertFalse(tsn.send_telegram_message('123:fixture',chat,'fixture'))
                build.assert_not_called()

    def test_mismatched_provider_ack_leaves_milestone_unknown_without_replay(self):
        import io
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root)
            response=io.BytesIO(b'{"ok":true,"result":{"message_id":7,"chat":{"id":789}}}')
            response.status=200;opener=Mock();opener.open.return_value=response
            with patch.dict(tsn.os.environ,{'KHATTRI_TELEGRAM_MILESTONES':'1',
                            'TELEGRAM_BOT_TOKEN':'123:fixture','TELEGRAM_CHAT_ID':'456'},clear=True), \
                    patch.object(tsn.urllib.request,'build_opener',return_value=opener):
                self.assertEqual(tsn.milestone_tick(root,now=1000),'unknown')
                self.assertEqual(tsn.milestone_tick(root,now=1001),'unknown')
            self.assertEqual(opener.open.call_count,1)
            self.assertEqual(tsn._read_json(root/tsn.MILESTONE_OUTBOX)['pending']['phase'],'unknown')


class NightlyStatusPublicationTests(unittest.TestCase):
    def module(self):
        import importlib.util
        path=Path(tsn.__file__).with_name('nightly_status.py')
        spec=importlib.util.spec_from_file_location('_nightly_publication_fixture',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        return module

    def test_predictable_scratch_link_never_touched_and_valid_write_calls_existing_hook(self):
        n=self.module()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);target=root/'nightly-status.json';other=root/'unrelated';other.write_bytes(b'preserve')
            legacy=root/'.nightly-status.json.tmp';legacy.symlink_to(other)
            hook=Mock(return_value='defer')
            with patch.object(n,'build_status',return_value={}),patch('runpy.run_path',return_value={'milestone_tick':hook}):
                self.assertEqual(n._write_once(root,root,target),0)
            hook.assert_called_once_with(root)
            self.assertEqual(other.read_bytes(),b'preserve');self.assertTrue(legacy.is_symlink())
            self.assertEqual(json.loads(target.read_bytes()),{})
            self.assertEqual(list(root.glob('.nightly-status-*.tmp')),[])

    def test_output_link_or_hardlink_is_refused_without_hook_or_overwrite(self):
        import os
        n=self.module()
        for kind in ('symbolic','hard'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as td:
                root=Path(td);other=root/'unrelated';other.write_bytes(b'preserve');target=root/'nightly-status.json'
                if kind=='symbolic':target.symlink_to(other)
                else:os.link(other,target)
                with patch.object(n,'build_status',return_value={}),patch('runpy.run_path') as hook:
                    self.assertEqual(n._write_once(root,root,target),1)
                hook.assert_not_called();self.assertEqual(other.read_bytes(),b'preserve')

    def test_scratch_substitution_is_preserved_and_prevents_hook(self):
        n=self.module()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);target=root/'nightly-status.json';target.write_bytes(b'original')
            real=n.os.fsync
            def substitute(fd):
                real(fd);scratch=next(root.glob('.nightly-status-*.tmp'))
                scratch.rename(root/'parked');scratch.write_bytes(b'foreign scratch')
            with patch.object(n,'build_status',return_value={}),patch.object(n.os,'fsync',side_effect=substitute), \
                    patch('runpy.run_path') as hook:
                self.assertEqual(n._write_once(root,root,target),1)
            hook.assert_not_called();self.assertEqual(target.read_bytes(),b'original')
            self.assertEqual(next(root.glob('.nightly-status-*.tmp')).read_bytes(),b'foreign scratch')

    def test_failed_sync_preserves_prior_status_then_next_tick_recovers(self):
        n=self.module()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);target=root/'nightly-status.json';target.write_bytes(b'original')
            with patch.object(n,'build_status',return_value={}),patch.object(n.os,'fsync',side_effect=OSError('fixture')), \
                    patch('runpy.run_path') as hook:
                self.assertEqual(n._write_once(root,root,target),1)
            hook.assert_not_called();self.assertEqual(target.read_bytes(),b'original')
            self.assertEqual(list(root.glob('.nightly-status-*.tmp')),[])
            with patch.object(n,'build_status',return_value={}),patch('runpy.run_path',return_value={'milestone_tick':Mock(return_value='defer')}):
                self.assertEqual(n._write_once(root,root,target),0)
            self.assertEqual(json.loads(target.read_bytes()),{})


    def test_linked_runtime_ancestor_is_refused_before_directory_creation(self):
        n=self.module()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);real=root/'real';real.mkdir();alias=root/'alias';alias.symlink_to(real,target_is_directory=True)
            runtime=alias/'new-runtime'
            with patch.object(n,'build_status',return_value={}),patch('runpy.run_path') as hook:
                self.assertEqual(n._write_once(root,runtime,runtime/'nightly-status.json'),1)
            hook.assert_not_called();self.assertEqual(list(real.iterdir()),[])


class MilestoneConcurrentTargetTests(unittest.TestCase):
    fixture = MilestoneDeliveryTests.fixture

    def test_new_or_replaced_outbox_is_preserved_and_sender_blocked(self):
        for existing in (False,True):
            with self.subTest(existing=existing),tempfile.TemporaryDirectory() as td:
                root=Path(td);self.fixture(root);target=root/tsn.MILESTONE_OUTBOX
                if existing:
                    tsn._save_milestones(root,dict(schema=tsn.MILESTONE_SCHEMA,last_state=None,sequence=0,pending=None))
                real=tsn.os.fsync;changed=False;send=Mock()
                def race(fd):
                    nonlocal changed
                    real(fd)
                    if not changed:
                        changed=True
                        if target.exists():target.rename(root/'parked-outbox')
                        target.write_bytes(b'concurrent outbox')
                with patch.object(tsn.os,'fsync',side_effect=race),self.assertRaisesRegex(OSError,'outbox changed before replacement'):
                    tsn.milestone_tick(root,now=1000,sender=send)
                send.assert_not_called();self.assertEqual(target.read_bytes(),b'concurrent outbox')
                self.assertEqual(list(root.glob('.telegram-milestones-*.tmp')),[])

    def test_inplace_target_edit_during_staging_is_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);target=root/tsn.MILESTONE_OUTBOX
            doc=dict(schema=tsn.MILESTONE_SCHEMA,last_state=None,sequence=0,pending=None)
            tsn._save_milestones(root,doc);real=tsn.os.fsync
            def edit(fd):real(fd);target.write_bytes(b'inplace edit')
            with patch.object(tsn.os,'fsync',side_effect=edit),self.assertRaisesRegex(OSError,'outbox changed before replacement'):
                tsn._save_milestones(root,doc)
            self.assertEqual(target.read_bytes(),b'inplace edit');self.assertEqual(list(root.glob('.telegram-milestones-*.tmp')),[])


class DurableMilestoneAcknowledgementTests(unittest.TestCase):
    fixture = MilestoneDeliveryTests.fixture

    def response(self, chat=456):
        import io
        from contextlib import contextmanager
        @contextmanager
        def opened():
            stream=io.BytesIO(json.dumps({'ok':True,'result':{'message_id':71,'chat':{'id':chat}}}).encode())
            stream.status=200
            yield stream
        opener=Mock();opener.open.return_value=opened()
        return opener

    def test_validated_response_is_durable_redacted_and_event_bound(self):
        import hashlib
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root)
            with patch.dict(tsn.os.environ,{'KHATTRI_TELEGRAM_MILESTONES':'1','TELEGRAM_BOT_TOKEN':'123:fixture','TELEGRAM_CHAT_ID':'456'},clear=True), \
                    patch.object(tsn,'_message_safe',return_value=True), \
                    patch.object(tsn.urllib.request,'build_opener',return_value=self.response()):
                self.assertEqual(tsn.milestone_tick(root,now=1000),'sent')
            raw=(root/tsn.MILESTONE_OUTBOX).read_text();doc=json.loads(raw);ack=doc['last_acknowledgement']
            self.assertIsNone(doc['pending']);self.assertEqual(ack['sequence'],1);self.assertEqual(ack['state'],'running')
            self.assertEqual(ack['message_id'],71);self.assertTrue(ack['destination_matched'])
            self.assertEqual(ack['destination_sha256'],hashlib.sha256(b'456').hexdigest())
            self.assertEqual(ack['scope'],'provider_response_only_not_device_delivery')
            self.assertNotIn('123:fixture',raw);self.assertNotIn('456',raw.replace(ack['destination_sha256'],''))
            self.assertEqual(tsn.milestone_tick(root,now=1001,sender=Mock(side_effect=AssertionError('no replay'))),'deduplicated')
            self.assertEqual(json.loads((root/tsn.MILESTONE_OUTBOX).read_text())['last_acknowledgement'],ack)

    def test_destination_mismatch_records_no_ack_and_never_replays(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root)
            with patch.dict(tsn.os.environ,{'KHATTRI_TELEGRAM_MILESTONES':'1','TELEGRAM_BOT_TOKEN':'123:fixture','TELEGRAM_CHAT_ID':'456'},clear=True), \
                    patch.object(tsn,'_message_safe',return_value=True), \
                    patch.object(tsn.urllib.request,'build_opener',return_value=self.response(chat=789)):
                self.assertEqual(tsn.milestone_tick(root,now=1000),'unknown')
            doc=json.loads((root/tsn.MILESTONE_OUTBOX).read_text())
            self.assertNotIn('last_acknowledgement',doc);self.assertEqual(doc['pending']['phase'],'unknown')
            send=Mock();self.assertEqual(tsn.milestone_tick(root,now=1001,sender=send),'unknown');send.assert_not_called()

    def test_failed_transport_clears_caller_stale_ack(self):
        ack={'destination_matched':True}
        self.assertFalse(tsn.send_telegram_message('invalid','456','fixture',acknowledgement=ack))
        self.assertEqual(ack,{})

    def test_injected_sender_success_is_not_provider_acknowledgement(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root)
            self.assertEqual(tsn.milestone_tick(root,now=1000,sender=lambda text:'sent'),'sent')
            self.assertNotIn('last_acknowledgement',json.loads((root/tsn.MILESTONE_OUTBOX).read_text()))


class MilestoneObservationTests(unittest.TestCase):
    def fixture(self):
        return dict(schema=tsn.MILESTONE_SCHEMA,sequence=1,last_state='running',pending=None,
                    last_acknowledgement=dict(schema='KHATTRI_TELEGRAM_ACK_V1',sequence=1,state='running',
                        scope='provider_response_only_not_device_delivery',destination_matched=True,
                        destination_sha256='a'*64,message_id=12,observed_at=1000))

    def test_only_matching_event_projects_redacted_stored_evidence(self):
        doc=self.fixture();doc['private-extra']='not-public'
        result=tsn.milestone_observation(doc)
        self.assertEqual(result['state'],'matched_response_recorded')
        self.assertTrue(result['destination_matched_response_observed'])
        self.assertFalse(result['device_delivery_verified']);self.assertNotIn('a'*64,json.dumps(result))
        self.assertNotIn('not-public',json.dumps(result))

    def test_malformed_or_unmatched_ack_never_promoted(self):
        for key,value in (('sequence',True),('sequence',2),('message_id',True),('observed_at',10**1000),
                          ('destination_matched',1),('destination_sha256','private text'),('state','stopped')):
            doc=self.fixture();doc['last_acknowledgement'][key]=value
            with self.subTest(key=key):
                self.assertEqual(tsn.milestone_observation(doc)['state'],'invalid')

    def test_pending_or_unknown_event_never_uses_old_ack(self):
        for phase,expected in (('pending','pending'),('inflight','unknown'),('unknown','unknown')):
            doc=self.fixture();doc['sequence']=2
            doc['pending']=dict(state='running',phase=phase,attempts=1)
            result=tsn.milestone_observation(doc)
            self.assertEqual(result['state'],expected);self.assertFalse(result['destination_matched_response_observed'])

    def test_existing_nightly_report_consumes_same_projection_without_sending(self):
        from runpy import run_path
        nightly=run_path(str(Path(tsn.__file__).with_name('nightly_status.py')))
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/tsn.MILESTONE_OUTBOX).write_text(json.dumps(self.fixture()))
            with patch.object(tsn,'send_telegram_message',side_effect=AssertionError('no send')):
                status=nightly['build_status'](root,root)
            self.assertEqual(status['telegram_milestones']['state'],'matched_response_recorded')
            self.assertFalse(status['telegram_milestones']['device_delivery_verified'])
