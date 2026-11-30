import contextlib
import io
import importlib.util
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
AGENT_PATH = ROOT / "kit-source-v11.23" / "bridge_device_agent.py"
SPEC = importlib.util.spec_from_file_location("bridge_device_agent_safety", AGENT_PATH)
AGENT = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(AGENT)


class BridgeDeviceAgentSafetyTests(unittest.TestCase):
    def test_explicit_protected_roots_and_descendants_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("vault", "BRIDGE-LAPTOP", "trading"):
                root = Path(tmp) / name
                child = root / "ordinary"
                child.mkdir(parents=True)
                (child / "note.txt").write_text("not for inventory")
                for selected in (root, child):
                    with self.subTest(selected=selected):
                        with patch.object(AGENT.os, "walk", side_effect=AssertionError("traversed")):
                            result = AGENT.build_manifest([selected])
                        self.assertEqual(result["files"], [])

    def test_file_growth_cannot_bypass_hash_byte_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "ordinary.txt"
            target.write_bytes(b"abc")
            def grow_after_stat(path):
                path.write_bytes(b"abcdef")
                return False, []
            with patch.object(AGENT, "_firewall_scan", side_effect=grow_after_stat):
                result = AGENT.build_manifest([root], do_hash=True, max_bytes=4)
            self.assertEqual(result["completion"], "partial_io_error")
            self.assertEqual(result["files_sha256_hashed"], 0)
            self.assertIsNone(result["files"][0]["sha256"])

    def test_hash_refuses_file_replaced_after_firewall_without_reading_replacement(self):
        for replacement in ('symlink', 'changed-bytes'):
            with self.subTest(replacement=replacement), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); root = base / 'input'; root.mkdir()
                target = root / 'ordinary.txt'; target.write_bytes(b'abc')
                other = base / 'outside.txt'; other.write_bytes(b'xyz')
                def replace_after_scan(path):
                    if replacement == 'symlink':
                        path.unlink(); path.symlink_to(other)
                    else:
                        import os
                        before = path.stat()
                        path.write_bytes(b'xyz')
                        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
                    return False, []
                with patch.object(AGENT, '_firewall_scan', side_effect=replace_after_scan):
                    result = AGENT.build_manifest([root], do_hash=True)
                self.assertEqual(result['completion'], 'partial_io_error')
                self.assertEqual(result['files_sha256_hashed'], 0)
                self.assertIsNone(result['files'][0]['sha256'])
                self.assertEqual(other.read_bytes(), b'xyz')

    def test_hash_mode_excludes_hardlinks_before_content_firewall(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); root = base / 'input'; root.mkdir()
            other = base / 'outside.txt'; other.write_bytes(b'abc')
            os.link(other, root / 'ordinary.txt')
            with patch.object(AGENT, '_firewall_scan', side_effect=AssertionError('content read')):
                result = AGENT.build_manifest([root], do_hash=True)
            self.assertEqual(result['files'], [])
            self.assertEqual(result['excluded_paths_counted'], 1)

    def test_hash_requires_same_file_generation_after_read(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); target = root / 'ordinary.txt'; target.write_bytes(b'abc')
            digest = hashlib.sha256()
            class ChangedDuringHash:
                def update(self, chunk):
                    digest.update(chunk)
                    import os
                    before = target.stat()
                    target.write_bytes(b'xyz')
                    os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
                def hexdigest(self):
                    return digest.hexdigest()
            with patch.object(AGENT, '_firewall_scan', return_value=(False, [])), \
                    patch.object(AGENT.hashlib, 'sha256', return_value=ChangedDuringHash()):
                result = AGENT.build_manifest([root], do_hash=True)
            self.assertEqual(result['completion'], 'partial_io_error')
            self.assertEqual(result['files_sha256_hashed'], 0)
            self.assertIsNone(result['files'][0]['sha256'])
            self.assertEqual(target.read_bytes(), b'xyz')

    def test_windows_reparse_attribute_is_refused(self):
        fake = SimpleNamespace(st_mode=0, st_file_attributes=0x400)
        with patch.object(Path, "lstat", return_value=fake):
            self.assertTrue(AGENT._unsafe_link(Path("junction")))

    def test_unreadable_link_metadata_fails_closed(self):
        with patch.object(Path, "lstat", side_effect=PermissionError):
            self.assertTrue(AGENT._unsafe_link(Path("unknown")))

    def test_non_boolean_hash_mode_cannot_opt_into_reads(self):
        for value in (1, 0, "false", "true", None, []):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    AGENT.build_manifest([], do_hash=value)

    def test_stop_file_prevents_traversal_and_cli_output_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "STOP").touch()
            output = io.StringIO()
            with patch.object(AGENT, "STOP_ROOTS", (root,)), \
                 patch.object(AGENT, "_roots", side_effect=AssertionError("discovery")), \
                 contextlib.redirect_stdout(output):
                with self.assertRaises(AGENT.ScanStopped):
                    AGENT.build_manifest([root])
                self.assertEqual(AGENT.main([]), 2)
            self.assertEqual(list(root.iterdir()), [root / "STOP"])
            self.assertIn("BRIDGE_AGENT_STOPPED", output.getvalue())

    def test_environment_stop_prevents_scan(self):
        import os
        with patch.dict(os.environ, {"CONTROL_PLANE_STOP": "yes"}):
            with self.assertRaises(AGENT.ScanStopped):
                AGENT.build_manifest([])

    def test_stop_during_traversal_produces_no_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "note.txt").write_text("ordinary")
            def scan(*args, **kwargs):
                raise AGENT.ScanStopped()
            with patch.object(AGENT, "__file__", str(root / "agent.py")), \
                 patch.object(AGENT, "_roots", return_value=[root]), \
                 patch.object(AGENT, "build_manifest", side_effect=scan), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(AGENT.main([]), 2)
            self.assertFalse((root / "KHATTRI-BLIND-OUTPUT").exists())

    def test_stop_is_checked_between_discovery_and_directory_processing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def stopped_walk(*args, **kwargs):
                (root / "STOP").touch()
                yield str(root), [], ["note.txt"]
            with patch.object(AGENT, "STOP_ROOTS", (root,)), \
                 patch.object(AGENT.os, "walk", side_effect=stopped_walk):
                with self.assertRaises(AGENT.ScanStopped):
                    AGENT.build_manifest([root])

    def test_rejected_root_is_not_observed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "vault"
            root.mkdir()
            result = AGENT.build_manifest([root])
            self.assertEqual(result["drives_observed"], [])

    def test_invalid_budgets_fail_before_disk_access(self):
        for field in ("max_files", "max_bytes", "max_directories"):
            for value in (-1, True, None, 10**12, "10"):
                with self.subTest(field=field, value=value):
                    with patch.object(AGENT.os, "walk", side_effect=AssertionError):
                        with self.assertRaises(ValueError):
                            AGENT.build_manifest([], **{field: value})

    def test_directory_budget_bounds_empty_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "one" / "two").mkdir(parents=True)
            result = AGENT.build_manifest([root], max_directories=1)
            self.assertEqual(result["completion"], "max_directories")
            self.assertEqual(result["files"], [])

    def test_walk_errors_are_partial_without_private_exception_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            def failing_walk(*args, **kwargs):
                kwargs["onerror"](PermissionError("PRIVATE-PATH"))
                return iter(())
            with patch.object(AGENT.os, "walk", side_effect=failing_walk):
                result = AGENT.build_manifest([Path(tmp)])
            self.assertEqual(result["completion"], "partial_io_error")
            self.assertNotIn("PRIVATE-PATH", str(result))

    def test_special_files_are_not_scanned_or_opened(self):
        import os
        if not hasattr(os, "mkfifo"):
            self.skipTest("FIFO fixture unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            os.mkfifo(root / "pipe")
            with patch.object(AGENT, "_firewall_scan", side_effect=AssertionError("opened")):
                result = AGENT.build_manifest([root], do_hash=True)
            self.assertEqual(result["files"], [])
            self.assertEqual(result["excluded_paths_counted"], 1)

    def test_child_directory_symlink_is_pruned(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            root = Path(tmp)
            try:
                (root / "linked").symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlink fixture unavailable")
            result = AGENT.build_manifest([root])
            self.assertEqual(result["files"], [])
            self.assertEqual(result["excluded_paths_counted"], 1)

    def test_oversized_file_is_not_content_inspected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "large.txt").write_text("12345")
            with patch.object(AGENT, "_firewall_scan", side_effect=AssertionError("opened")):
                result = AGENT.build_manifest([root], do_hash=True, max_bytes=4)
            self.assertEqual(result["files"], [])
            self.assertEqual(result["files_sha256_hashed"], 0)

    def test_secret_named_ancestor_cannot_be_selected_indirectly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "old-tokens" / "ordinary"
            root.mkdir(parents=True)
            with patch.object(AGENT.os, "walk", side_effect=AssertionError("traversed")):
                result = AGENT.build_manifest([root])
            self.assertEqual(result["files"], [])

    def test_unknown_or_abbreviated_cli_flags_fail_before_scan(self):
        for args in (["--ha"], ["--run"], ["--hash", "--upload"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                with patch.object(AGENT, "_roots", side_effect=AssertionError("scan")):
                    with self.assertRaises(SystemExit) as caught:
                        AGENT.main(args)
                    self.assertEqual(caught.exception.code, 2)

    def test_cli_refuses_linked_output_without_modifying_outside_bytes(self):
        import os
        for kind in ('parent', 'symlink', 'hardlink'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); outside = root / 'outside'; outside.mkdir()
                sentinel = outside / 'bridge-device-manifest.json'
                sentinel.write_bytes(b'preserve existing bytes')
                parent = root / 'KHATTRI-BLIND-OUTPUT'
                out = parent / 'SAFE-UPLOAD-TO-DRIVE'
                if kind == 'parent':
                    parent.symlink_to(outside, target_is_directory=True)
                else:
                    out.mkdir(parents=True)
                    target = out / sentinel.name
                    if kind == 'symlink':
                        target.symlink_to(sentinel)
                    else:
                        os.link(sentinel, target)
                output = io.StringIO()
                manifest = AGENT._finalise([], 0, 0, [], False, 'complete')
                with patch.object(AGENT, '__file__', str(root / 'agent.py')), \
                     patch.object(AGENT, '_roots', return_value=[root]), \
                     patch.object(AGENT, 'build_manifest', return_value=manifest), \
                     contextlib.redirect_stdout(output):
                    self.assertEqual(AGENT.main([]), 2)
                self.assertEqual(sentinel.read_bytes(), b'preserve existing bytes')
                self.assertEqual(list(outside.iterdir()), [sentinel])
                self.assertIn('BRIDGE_AGENT_OUTPUT_REFUSED', output.getvalue())
                self.assertNotIn('BRIDGE_AGENT_OK', output.getvalue())

    def test_cli_rewrites_only_regular_manifest_and_refuses_open_errors(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = AGENT._finalise([], 0, 0, [], False, 'complete')
            target = root / 'KHATTRI-BLIND-OUTPUT' / 'SAFE-UPLOAD-TO-DRIVE' / 'bridge-device-manifest.json'
            with patch.object(AGENT, '__file__', str(root / 'agent.py')), \
                 patch.object(AGENT, '_roots', return_value=[root]), \
                 patch.object(AGENT, 'build_manifest', return_value=manifest), \
                 contextlib.redirect_stdout(io.StringIO()):
                for _ in range(2):
                    self.assertEqual(AGENT.main([]), 0)
                    self.assertEqual(json.loads(target.read_text()), manifest)
                    self.assertEqual(list(target.parent.iterdir()), [target])
                previous = target.read_bytes()
                with patch.object(AGENT.os, 'open', side_effect=PermissionError('private path')):
                    self.assertEqual(AGENT.main([]), 2)
                self.assertEqual(target.read_bytes(), previous)
                real_open = AGENT.os.open
                def stop_after_open(*args, **kwargs):
                    fd = real_open(*args, **kwargs)
                    (root / 'STOP').touch()
                    return fd
                with patch.object(AGENT, 'STOP_ROOTS', (root,)), \
                     patch.object(AGENT.os, 'open', side_effect=stop_after_open):
                    self.assertEqual(AGENT.main([]), 2)
                self.assertEqual(target.read_bytes(), previous)

    def test_cli_partial_result_is_not_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = io.StringIO()
            manifest = AGENT._finalise([], 0, 0, [], False, "partial_io_error")
            with patch.object(AGENT, "__file__", str(Path(tmp) / "agent.py")), \
                 patch.object(AGENT, "_roots", return_value=[Path(tmp)]), \
                 patch.object(AGENT, "build_manifest", return_value=manifest), \
                 contextlib.redirect_stdout(output):
                rc = AGENT.main([])
            self.assertEqual(rc, 2)
            self.assertIn("BRIDGE_AGENT_PARTIAL", output.getvalue())
            self.assertNotIn("BRIDGE_AGENT_OK", output.getvalue())

    def test_unrepresentable_file_timestamp_is_partial_and_other_files_survive(self):
        for invalid in (float('nan'), float('inf'), -float('inf'), 1e30):
            with self.subTest(timestamp=invalid), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                bad = root / 'bad-date.txt'; bad.write_text('metadata only')
                good = root / 'good-date.txt'; good.write_text('preserve inventory')
                original_lstat = Path.lstat
                def altered_lstat(path, *args, **kwargs):
                    info = original_lstat(path, *args, **kwargs)
                    if path == bad:
                        fields = {name: getattr(info, name) for name in dir(info) if name.startswith('st_')}
                        fields['st_mtime'] = invalid
                        return SimpleNamespace(**fields)
                    return info
                with patch.object(Path, 'lstat', altered_lstat), \
                     patch.object(AGENT, '_firewall_scan', side_effect=AssertionError('metadata content read')):
                    manifest = AGENT.build_manifest([root])
                self.assertEqual(manifest['completion'], 'partial_io_error')
                self.assertEqual(manifest['file_count'], 1)
                self.assertEqual(manifest['files'][0]['path'], str(good))
                self.assertEqual(manifest['excluded_paths_counted'], 1)
                self.assertNotIn('bad-date.txt', str(manifest))

    def test_metadata_mode_does_not_invoke_content_firewall(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "note.txt").write_text("ordinary")
            with patch.object(AGENT, "_firewall_scan", side_effect=AssertionError("read")):
                result = AGENT.build_manifest([root])
            self.assertEqual(result["file_count"], 1)
            self.assertFalse(result["reads_file_contents"])

    def test_legacy_bridge_secret_names_are_excluded(self):
        for name in (
            "old-bridge.key.txt",
            "old-tokens-full.json.txt",
            "old-tokens-main.json.txt",
            "old-credentials.json.txt",
            "bridge-private-key.pem",
            "public-key.pem",
        ):
            with self.subTest(name=name):
                self.assertTrue(AGENT._is_secret(name))

    def test_legacy_bridge_folder_is_never_traversed(self):
        self.assertIsNotNone(AGENT._blocked(("BRIDGE-LAPTOP",)))

    def test_manifest_never_follows_a_symlink_root(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            parent = Path(tmp)
            target = Path(outside)
            (target / "ordinary-note.txt").write_text("outside bytes", encoding="utf-8")
            link = parent / "selected-root"
            try:
                link.symlink_to(target, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("directory symlink creation is unavailable")

            manifest = AGENT.build_manifest([link], do_hash=True)

            self.assertEqual(manifest["completion"], "complete")
            self.assertEqual(manifest["file_count"], 0)
            self.assertEqual(manifest["excluded_paths_counted"], 1)
            self.assertEqual(manifest["files"], [])
            self.assertNotIn("outside bytes", str(manifest))

    def test_manifest_never_follows_file_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            root = Path(tmp)
            secret = Path(outside) / "ordinary-name.txt"
            secret.write_text("outside-root secret bytes", encoding="utf-8")
            link = root / "linked-note.txt"
            try:
                link.symlink_to(secret)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is unavailable")

            metadata = AGENT.build_manifest([root], do_hash=False)
            hashed = AGENT.build_manifest([root], do_hash=True)

            for manifest in (metadata, hashed):
                self.assertEqual(manifest["file_count"], 0)
                self.assertEqual(manifest["excluded_paths_counted"], 1)
                self.assertEqual(manifest["files"], [])
                self.assertNotIn("outside-root secret bytes", str(manifest))

    def test_manifest_excludes_bridge_key_and_token_material(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / "BRIDGE-LAPTOP"
            legacy.mkdir()
            (legacy / "bridge.js").write_text("legacy code", encoding="utf-8")
            (legacy / "bridge-private-key.pem").write_text("private", encoding="utf-8")
            (root / "old-bridge.key.txt").write_text("key bytes", encoding="utf-8")
            (root / "old-tokens-full.json.txt").write_text("token bytes", encoding="utf-8")
            (root / "ordinary-note.txt").write_text("ordinary metadata candidate", encoding="utf-8")

            manifest = AGENT.build_manifest([root], do_hash=False)

            self.assertEqual(manifest["completion"], "complete")
            self.assertFalse(manifest["reads_file_contents"])
            self.assertEqual(manifest["file_count"], 1)
            self.assertEqual(Path(manifest["files"][0]["path"]).name, "ordinary-note.txt")
            self.assertNotIn("private", str(manifest).lower())
            self.assertNotIn("token bytes", str(manifest).lower())


if __name__ == "__main__":
    unittest.main()


class ExistingBridgeStatusToolTests(unittest.TestCase):
    def make_root(self, root):
        script=root/'app'/'scripts'/'system_manifest.py';script.parent.mkdir(parents=True)
        script.write_bytes((ROOT/'kit-source-v11.23/app/scripts/system_manifest.py').read_bytes())
        return script

    def test_status_tool_reuses_pinned_implementation_without_scan_or_writes(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.make_root(root)
            with patch.object(AGENT,'_roots',side_effect=AssertionError('no drive scan')):
                view=AGENT.status_only(root)
            self.assertEqual(view['state'],'observed_not_live_attestation')
            self.assertEqual(view['status']['watcher'],'unknown')
            self.assertFalse(view['files_written']);self.assertFalse(view['deployment_authorized'])
            self.assertFalse((root/'runtime').exists())
            self.assertFalse((root/'KHATTRI-BLIND-OUTPUT').exists())

    def test_changed_script_is_never_executed(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);script=self.make_root(root)
            script.write_text("raise AssertionError('must not execute')")
            self.assertEqual(AGENT.status_only(root)['state'],'hold')

    def test_cli_routes_status_without_inventory_or_output_directory(self):
        import json
        out=io.StringIO()
        with patch.object(AGENT,'status_only',return_value={'state':'test-observed'}) as read, \
             patch.object(AGENT,'_roots',side_effect=AssertionError('no scan')),contextlib.redirect_stdout(out):
            self.assertEqual(AGENT.main(['--status-only']),2)
        read.assert_called_once()
        self.assertEqual(json.loads(out.getvalue())['state'],'test-observed')

    def test_status_and_hash_modes_are_mutually_exclusive(self):
        with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            AGENT.main(['--status-only','--hash'])
