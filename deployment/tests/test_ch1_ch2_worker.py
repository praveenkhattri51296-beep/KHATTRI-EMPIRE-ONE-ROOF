"""Fail-closed unit tests for the air-gapped CH1 + CH2 24/7 readiness worker."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from deployment.ch1_ch2_worker import worker

WORKER_SCRIPT = ROOT / "deployment/ch1_ch2_worker/worker.py"
KIT_APP_SOURCE = ROOT / "kit-source-v11.23/app"
DOCKERFILE = ROOT / "deployment/ch1_ch2_worker/Dockerfile"
DOCKERIGNORE = DOCKERFILE.with_name(DOCKERFILE.name + ".dockerignore")
SYSTEMD_UNIT = ROOT / "deployment/vps/ch1-ch2-worker.service.example"
RAILWAY_TS = ROOT / "deployment/railway/ch1-ch2-worker.ts"


class CH1CH2WorkerTests(unittest.TestCase):
    def test_packaged_nightly_queue_plan_imports_under_isolated_python(self):
        # Exercise the same worker overlay, manifest, index, and ZIP layout used
        # for releases; then run the extracted package with isolated Python.
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "dist"
            build = subprocess.run(
                [sys.executable, str(ROOT / "tools/build_laptop_kit.py"),
                 "--version", "11.34.0", "--kit-source", str(KIT_APP_SOURCE.parent),
                 "--main-commit", "queue-plan-test",
                 "--notes", "isolated queue import test",
                 "--timestamp", "2026-11-21T00:00:00+00:00",
                 "--out-dir", str(out_dir)],
                capture_output=True, text=True, check=False, timeout=60,
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            extracted = Path(tmp) / "extracted"
            extracted.mkdir()
            zip_path = out_dir / "KHATTRI-SUPREME-V1.34-Laptop-Kit.zip"
            with zipfile.ZipFile(zip_path) as package:
                package.extractall(extracted)
            kit_root = extracted / "KHATTRI-SUPREME-V1"
            app_root = kit_root / "app"
            packaged_worker = app_root / "deployment/ch1_ch2_worker/worker.py"
            self.assertTrue(packaged_worker.is_file(), "built kit must include its worker")
            runtime = Path(tmp) / "runtime"
            runtime.mkdir()
            output = Path(tmp) / "nightly-status.json"
            nightly = app_root / "scripts/nightly_status.py"
            proc = subprocess.run(
                [sys.executable, "-I", "-B", str(nightly),
                 "--kit-root", str(kit_root), "--runtime", str(runtime),
                 "--out", str(output)],
                capture_output=True, text=True, check=False, timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads(output.read_text(encoding="utf-8"))
            queue = report["stage1"]["queue"]
            self.assertTrue(queue["available"], queue)
            self.assertEqual(queue["schema"], "CH1_QUEUE_ADVANCE_PLAN_V1")
            self.assertGreater(queue["slots_evaluated"], 0)
            self.assertIs(report["stage2"]["uploads_performed"], 0)

    def test_evaluate_once_passes_air_gapped_and_keeps_publish_locked(self):
        report = worker.evaluate_once(ROOT, cycle=1)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["state"], "READY_MONITORING_PUBLISH_LOCKED")
        self.assertIs(report["air_gapped_ch1_ch2"], True)
        self.assertIs(report["publish_authorized"], False)
        self.assertIs(report["auto_upload_enabled"], False)
        self.assertIs(report["cloud_mutation_enabled"], False)
        self.assertEqual(report["excluded_pillars"], ["instagram", "facebook", "trading"])
        self.assertTrue(report["ch1"]["ok"])
        self.assertEqual(report["ch1"]["pinned_assets"], 6)
        self.assertIs(report["ch1"]["publish_authorized"], False)
        self.assertTrue(report["ch2"]["ok"])
        self.assertEqual(report["ch2"]["rights_categories"], 6)
        self.assertIs(report["ch2"]["publish_authorized"], False)

    def test_monitor_without_optional_feeders_does_not_try_to_launch_them(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(worker.subprocess, "run") as run:
            report = worker.evaluate_once(Path(tmp), cycle=1, runtime_dir=Path(tmp) / "runtime")
        for name in ("ch2_prep", "igfb_prep", "pillar_package"):
            feeder = report["stage1_feeders"][name]
            self.assertIs(feeder["ok"], False)
            self.assertEqual(feeder["state"], "FEEDER_NOT_PACKAGED_OR_UNSAFE")
            self.assertIsNone(feeder["rc"])
        run.assert_not_called()
        self.assertIs(report["publish_authorized"], False)

    def test_summary_only_cli_output_is_scanner_safe_without_long_hex(self):
        proc = subprocess.run(
            [sys.executable, "-B", str(WORKER_SCRIPT), "--root", str(ROOT), "--once", "--summary-only"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        line = proc.stdout.strip()
        self.assertIn("CH1_CH2_WORKER_OK", line)
        self.assertIn("air_gapped=true", line)
        self.assertIn("publish_authorized=false", line)
        self.assertIn("auto_upload=false", line)
        self.assertNotRegex(line, r"[0-9a-fA-F]{16,}")

    def test_kill_switches_halt_immediately_with_exit_code_2(self):
        # Environment kill switch
        env = dict(os.environ, CONTROL_PLANE_STOP="1")
        proc = subprocess.run(
            [sys.executable, "-B", str(WORKER_SCRIPT), "--root", str(ROOT), "--once", "--summary-only"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("CH1_CH2_WORKER_STOPPED", proc.stdout)

        # File kill switches (STOP and PAUSE.flag)
        for marker in ("STOP", "PAUSE.flag"):
            with tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / marker).write_text("halt\n", encoding="utf-8")
                self.assertTrue(worker.kill_switch_active(Path(tmp)))
                p = subprocess.run(
                    [sys.executable, "-B", str(WORKER_SCRIPT), "--root", tmp, "--once", "--summary-only"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(p.returncode, 2)

    def test_invalid_interval_fails_closed(self):
        proc = subprocess.run(
            [sys.executable, "-B", str(WORKER_SCRIPT), "--root", str(ROOT), "--once", "--interval", "5"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 1)

    def test_deployment_templates_enforce_non_root_readonly_and_kill_switch_hardening(self):
        docker = DOCKERFILE.read_text(encoding="utf-8")
        self.assertIn("USER 65532:65532", docker)
        self.assertIn("worker.py", docker)
        self.assertNotIn("personal-vault", docker)
        self.assertNotIn("owner-safe-archive", docker)

        # Preserve the worker's root-relative startup imports and the full
        # governance suite: a partial registry correctly blocks readiness.
        copy_instructions = [line.split() for line in docker.splitlines()
                             if line.startswith("COPY ")]
        startup_files = (
            Path("app/scripts/alert_hook.py"),
            Path("app/scripts/ctr_doctor.py"),
            worker.AGENT_REGISTRY_REL,
            worker.CH2_CREATIVE_AGENTS_REL,
            worker.CH2_TEAM_ACCOUNTABILITY_REL,
            worker.CH2_REALITY_BOARD_REL,
            worker.CH2_REF_LEDGER_REL,
        )
        for source in startup_files:
            destination = f"/app/{source.parent.as_posix()}/"
            self.assertTrue(any(source.as_posix() in instruction[1:-1]
                                and instruction[-1] == destination
                                for instruction in copy_instructions),
                            f"worker image is missing {source}")

        ignore = DOCKERIGNORE.read_text(encoding="utf-8")
        rules = [line for line in ignore.splitlines() if line and not line.startswith('#')]
        self.assertEqual(rules[0], '*')
        self.assertFalse(DOCKERIGNORE.is_symlink())
        legacy = DOCKERFILE.with_name('.dockerignore').read_text(encoding='utf-8')
        self.assertEqual([line for line in legacy.splitlines() if line and not line.startswith('#')], ['*'])
        # A `*` whitelist means every COPY source needs its own `!` line. Five
        # were missing, so the image build would have failed on a file the
        # Dockerfile asks for and the ignore file refuses to send.
        copied = set()
        for line in docker.splitlines():
            if not line.startswith("COPY"):
                continue
            for token in line.split():
                if token.startswith("--") or token.startswith("/"):
                    continue
                if "/" in token and not token.startswith("COPY"):
                    copied.add(token)
        allowed = {line[1:] for line in ignore.splitlines()
                   if line.startswith("!")}
        missing = sorted(copied - allowed)
        self.assertEqual(missing, [], f"COPY sources blocked by .dockerignore: {missing}")
        # And nothing is allowed through that the Dockerfile never copies.
        extra = sorted(allowed - copied)
        self.assertEqual(extra, [], f".dockerignore allows uncopied paths: {extra}")

        unit = SYSTEMD_UNIT.read_text(encoding="utf-8")
        for req in ("NoNewPrivileges=true", "PrivateNetwork=true", "ProtectSystem=strict", "RestartPreventExitStatus=2"):
            self.assertIn(req, unit)

        railway = RAILWAY_TS.read_text(encoding="utf-8")
        self.assertIn("creator-ch1-ch2-readiness-worker", railway)
        self.assertIn("numReplicas: 1", railway)
        self.assertNotIn("secrets", railway.lower())

    def test_hardware_enclave_probe_is_honest_and_flags_plaintext_oauth_files(self):
        enclave = worker.probe_hardware_enclave(ROOT)
        self.assertTrue(enclave["ok"])
        self.assertIs(enclave["hardware_enclave_bound"], False)
        self.assertIs(enclave["local_openssl_vault_module_present"], True)
        self.assertEqual(enclave["plaintext_oauth_files_detected"], 0)

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "client_secret_test.json").write_text("{}", encoding="utf-8")
            bad = worker.probe_hardware_enclave(Path(tmp))
            self.assertFalse(bad["ok"])
            self.assertEqual(bad["plaintext_oauth_files_detected"], 1)

    def test_dead_man_switch_triggers_exit_2_on_unauthorized_env_hooks(self):
        for var in ("AUTO_PUBLISH", "ZERO_TOUCH_YOUTUBE_PUSH", "YOUTUBE_WRITE_AUTHORIZED"):
            env = dict(os.environ, **{var: "true"})
            dm = worker.evaluate_dead_man_switch(ROOT, env=env)
            self.assertTrue(dm["triggered"])
            self.assertEqual(dm["state"], "DEAD_MAN_LOCKED")
            self.assertIs(dm["live_token_revocation_executed"], False)
            self.assertIs(dm["zero_touch_youtube_push_enabled"], False)
            proc = subprocess.run(
                [sys.executable, "-B", str(WORKER_SCRIPT), "--root", str(ROOT), "--once", "--summary-only"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("CH1_CH2_WORKER_STOPPED", proc.stdout)

    def test_offline_hash_chained_audit_ledger_detects_single_byte_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 2, "ok": True})
            ok, failures = worker.verify_ledger_chain(ledger)
            self.assertTrue(ok, failures)

            # Tamper with first entry payload and confirm chain verification fails closed
            lines = ledger.read_text(encoding="utf-8").splitlines()
            lines[0] = lines[0].replace('"ok": true', '"ok": false')
            ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")
            ok_after, failures_after = worker.verify_ledger_chain(ledger)
            self.assertFalse(ok_after)
            self.assertTrue(any("entry_hash_tampered" in f for f in failures_after))

            # Pre-append tamper defense: CLI must halt with exit code 2 without appending
            proc = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(WORKER_SCRIPT),
                    "--root",
                    str(ROOT),
                    "--once",
                    "--summary-only",
                    "--ledger-path",
                    str(ledger),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("reason=ledger_integrity_tamper_detected", proc.stdout)
            self.assertEqual(len(ledger.read_text(encoding="utf-8").splitlines()), 2)

    def test_real_openssl_secret_vault_integration_and_permission_tamper_fails_closed(self):
        from autopilot import secret_vault

        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp) / ".secure" / "ch1_ch2.vault.enc"
            ledger = Path(tmp) / "audit.jsonl"
            passphrase = b"sovereign-native-openssl-vault-passphrase-2026"
            secret_vault.initialize(vault, passphrase)
            secret_vault.put(vault, passphrase, "ch1.oauth.placeholder", b'{"scope":"read_only_test"}')

            # Isolated-mode CLI (-I -B, matching Dockerfile) passes with real vault + clean ledger
            proc = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(WORKER_SCRIPT),
                    "--root",
                    str(ROOT),
                    "--once",
                    "--summary-only",
                    "--vault-path",
                    str(vault),
                    "--ledger-path",
                    str(ledger),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("CH1_CH2_WORKER_OK", proc.stdout)
            self.assertIn("vault=verified", proc.stdout)
            self.assertNotIn("read_only_test", proc.stdout)
            ok_chain, chain_failures = worker.verify_ledger_chain(ledger)
            self.assertTrue(ok_chain, chain_failures)

            # Loosening vault permissions from 0600 -> 0644 MUST fail closed
            os.chmod(vault, 0o644)
            bad_probe = worker.probe_secret_vault(vault, ROOT)
            self.assertFalse(bad_probe["ok"])
            self.assertIs(bad_probe["secret_values_exposed"], False)
            bad_proc = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(WORKER_SCRIPT),
                    "--root",
                    str(ROOT),
                    "--once",
                    "--summary-only",
                    "--vault-path",
                    str(vault),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(bad_proc.returncode, 1)
            self.assertIn("vault=failed", bad_proc.stdout)

    def test_runtime_paths_inside_repo_and_nested_excluded_pillar_leaks_fail_closed(self):
        # Vault or ledger inside repository root must be rejected
        inside_vault = ROOT / "autopilot" / "fake.enc"
        self.assertFalse(worker.probe_secret_vault(inside_vault, ROOT)["ok"])
        inside_ledger = ROOT / "audit.jsonl"
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(WORKER_SCRIPT),
                "--root",
                str(ROOT),
                "--once",
                "--ledger-path",
                str(inside_ledger),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("runtime_path_must_be_outside_repo", proc.stderr)

        # Nested plaintext excluded-pillar key file in repo subdir must fail enclave probe
        with tempfile.TemporaryDirectory() as tmp:
            nested = Path(tmp) / "autopilot" / "tokens"
            nested.mkdir(parents=True, exist_ok=True)
            (nested / "trading_api_keys.json").write_text("{}", encoding="utf-8")
            bad = worker.probe_hardware_enclave(Path(tmp))
            self.assertFalse(bad["ok"])
            self.assertEqual(bad["plaintext_oauth_files_detected"], 1)

    def test_khattri_vip_escort_gate_clears_when_all_guards_pass_and_halts_on_breach(self):
        # Clean run with --vip-escort clears Khattri-Gate and emits VIP baton callout
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(WORKER_SCRIPT),
                "--root",
                str(ROOT),
                "--once",
                "--summary-only",
                "--vip-escort",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("khattri_gate=cleared", proc.stdout)
        self.assertIn("[KHATTRI-GATE CLEARED]", proc.stdout)
        self.assertIn("VIP VIP — Babu Ji Khattri Sahab ka VIP maal nikal raha hai, rasta do aur salute maaro!", proc.stdout)
        self.assertIn("publish_authorized=false", proc.stdout)
        self.assertNotRegex(proc.stdout, r"[0-9a-fA-F]{16,}")

        # Any guard breach (e.g. missing/invalid vault path) MUST engage Khattri-Gate stopper
        with tempfile.TemporaryDirectory() as tmp:
            missing_vault = Path(tmp) / "missing.vault.enc"
            halted = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(WORKER_SCRIPT),
                    "--root",
                    str(ROOT),
                    "--once",
                    "--summary-only",
                    "--vip-escort",
                    "--vault-path",
                    str(missing_vault),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(halted.returncode, 1)
            self.assertIn("khattri_gate=halted", halted.stdout)
            self.assertIn("[KHATTRI-GATE HALTED] STOPPER ENGAGED", halted.stdout)
            self.assertNotIn("rasta do aur salute maaro", halted.stdout)

    def test_contract_isolation_enforces_youtube_only_and_halts_trading_or_publish_env_hooks(self):
        iso = worker.probe_contract_isolation(ROOT)
        self.assertTrue(iso["ok"], iso)
        self.assertEqual(iso["state"], "ISOLATED_YOUTUBE_ONLY")
        self.assertIs(iso["trading_finance_access"], False)
        self.assertIs(iso["publish_capability"], False)

        # Tampered Trinetra contract claiming trading_finance_access=True MUST fail closed
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config"
            cfg.mkdir(parents=True, exist_ok=True)
            (cfg / "ch1-control-contract.json").write_text(
                json.dumps({"allow_publish": False, "publish_authorized": False}),
                encoding="utf-8",
            )
            tampered_contract = {
                "forbidden": ["trading or finance access"],
                "boundaries": {
                    "publish_capability": False,
                    "trading_finance_access": True,
                    "drive_command_channel": False,
                    "password_collection": False,
                    "wipe_capability": False,
                },
            }
            (cfg / "trinetra-sovereign-mesh-contract.json").write_text(
                json.dumps(tampered_contract),
                encoding="utf-8",
            )
            bad_iso = worker.probe_contract_isolation(Path(tmp))
            self.assertFalse(bad_iso["ok"])
            self.assertEqual(bad_iso["state"], "CONTRACT_BREACH")
            self.assertIn("contract_boundary_breach:trading_finance_access", bad_iso["failures"])

        # Forbidden trading / Meta / direct-publish env flags MUST trip dead-man exit code 2
        for var in ("PUBLISH_AUTHORIZED", "AUTO_UPLOAD", "ALLOW_TRADING", "ENABLE_TRADING", "ENABLE_INSTAGRAM_AUTO"):
            env = dict(os.environ, **{var: "true"})
            proc = subprocess.run(
                [sys.executable, "-I", "-B", str(WORKER_SCRIPT), "--root", str(ROOT), "--once", "--summary-only"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 2, f"{var} failed to trigger dead-man switch")

    def test_staging_asset_guard_blocks_zero_byte_duplicates_secrets_symlinks_and_repo_paths(self):
        # Inside-repo staging path MUST be rejected
        inside = worker.audit_staging_assets(ROOT / "config", ROOT)
        self.assertFalse(inside["ok"])
        self.assertEqual(inside["state"], "STAGING_PATH_REJECTED")

        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "staging"
            stage.mkdir()
            (stage / "s04.mp4").write_bytes(b"unique-ch1-short-s04-bytes")
            (stage / "s05.mp4").write_bytes(b"unique-ch1-short-s05-bytes")
            clean = worker.audit_staging_assets(stage, ROOT)
            self.assertTrue(clean["ok"], clean)
            self.assertEqual(clean["state"], "STAGING_ASSETS_CLEAN")
            self.assertEqual(clean["scanned_files"], 2)
            self.assertEqual(clean["unique_hashes"], 2)

            # CLI pass with --staging-dir + --vip-escort
            ok_proc = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(WORKER_SCRIPT),
                    "--root", str(ROOT), "--once", "--summary-only", "--vip-escort",
                    "--staging-dir", str(stage),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok_proc.returncode, 0, ok_proc.stderr)
            self.assertIn("staging=clean(2)", ok_proc.stdout)
            self.assertIn("khattri_gate=cleared", ok_proc.stdout)

            # 1) Zero-byte file MUST fail closed & halt Khattri-Gate
            empty_file = stage / "corrupt_empty.mp4"
            empty_file.write_bytes(b"")
            bad_zero = worker.audit_staging_assets(stage, ROOT)
            self.assertFalse(bad_zero["ok"])
            self.assertEqual(bad_zero["zero_byte_files"], 1)
            empty_file.unlink()

            # 2) Duplicate SHA-256 content MUST fail closed
            dup_file = stage / "s04_duplicate.mp4"
            dup_file.write_bytes(b"unique-ch1-short-s04-bytes")
            bad_dup = worker.audit_staging_assets(stage, ROOT)
            self.assertFalse(bad_dup["ok"])
            self.assertEqual(bad_dup["duplicate_hashes"], 1)
            dup_proc = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(WORKER_SCRIPT),
                    "--root", str(ROOT), "--once", "--summary-only", "--vip-escort",
                    "--staging-dir", str(stage),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(dup_proc.returncode, 1)
            self.assertIn("staging=failed", dup_proc.stdout)
            self.assertIn("[KHATTRI-GATE HALTED] STOPPER ENGAGED", dup_proc.stdout)
            dup_file.unlink()

            # 3) Leaked .env / secret file MUST fail closed
            env_leak = stage / ".env"
            env_leak.write_text("SECRET=1\n", encoding="utf-8")
            bad_secret = worker.audit_staging_assets(stage, ROOT)
            self.assertFalse(bad_secret["ok"])
            self.assertEqual(bad_secret["secret_leaks"], 1)
            env_leak.unlink()

            # 4) Symlink entry inside staging MUST fail closed
            sym = stage / "escape_link.mp4"
            sym.symlink_to(stage / "s04.mp4")
            bad_sym = worker.audit_staging_assets(stage, ROOT)
            self.assertFalse(bad_sym["ok"])
            self.assertEqual(bad_sym["symlink_violations"], 1)

    def test_real_ed25519_owner_signature_gate_verifies_valid_proof_and_blocks_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            priv = tdir / "owner_ed25519_priv.pem"
            pub = tdir / "owner_ed25519_pub.pem"
            att = tdir / "owner_attestation.json"
            sig = tdir / "owner_attestation.sig"

            subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(priv)], check=True, capture_output=True)
            subprocess.run(["openssl", "pkey", "-in", str(priv), "-pubout", "-out", str(pub)], check=True, capture_output=True)

            valid_payload = {
                "owner_id": "OWNER_KHATTRI",
                "publish_authorized": False,
                "auto_upload_enabled": False,
                "trading_finance_access": False,
                "allowed_channels": ["CH1", "CH2"],
                "expires_at_utc": "2099-12-31T23:59:59Z",
            }
            att.write_text(json.dumps(valid_payload, sort_keys=True), encoding="utf-8")
            subprocess.run(
                ["openssl", "pkeyutl", "-sign", "-inkey", str(priv), "-rawin", "-in", str(att), "-out", str(sig)],
                check=True,
                capture_output=True,
            )

            # 1) Valid Ed25519 signature clears Khattri-Gate with owner=verified
            ok_proc = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(WORKER_SCRIPT),
                    "--root", str(ROOT), "--once", "--summary-only", "--vip-escort",
                    "--owner-pubkey", str(pub),
                    "--owner-attestation", str(att),
                    "--owner-signature", str(sig),
                    "--require-owner-signature",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok_proc.returncode, 0, ok_proc.stderr)
            self.assertIn("owner=verified", ok_proc.stdout)
            self.assertIn("khattri_gate=cleared", ok_proc.stdout)
            self.assertNotRegex(ok_proc.stdout, r"[0-9a-fA-F]{16,}")

            # 2) --require-owner-signature without proof MUST fail closed
            missing_proc = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(WORKER_SCRIPT),
                    "--root", str(ROOT), "--once", "--summary-only", "--vip-escort",
                    "--require-owner-signature",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(missing_proc.returncode, 1)
            self.assertIn("owner=failed", missing_proc.stdout)
            self.assertIn("[KHATTRI-GATE HALTED]", missing_proc.stdout)

            # 3) Single-byte tamper of signed attestation MUST fail Ed25519 verify
            att.write_text(att.read_text(encoding="utf-8").replace("OWNER_KHATTRI", "FAKE_INTRUDER"), encoding="utf-8")
            tamper_res = worker.verify_owner_signature_gate(pub, att, sig, ROOT, require=True)
            self.assertFalse(tamper_res["ok"])
            self.assertEqual(tamper_res["state"], "OWNER_SIGNATURE_INVALID")

            # 4) Signed attestation that tries to unlock publish_authorized=True MUST be rejected by policy
            bad_policy = dict(valid_payload, publish_authorized=True)
            att.write_text(json.dumps(bad_policy, sort_keys=True), encoding="utf-8")
            subprocess.run(
                ["openssl", "pkeyutl", "-sign", "-inkey", str(priv), "-rawin", "-in", str(att), "-out", str(sig)],
                check=True,
                capture_output=True,
            )
            pol_res = worker.verify_owner_signature_gate(pub, att, sig, ROOT, require=True)
            self.assertFalse(pol_res["ok"])
            self.assertEqual(pol_res["state"], "OWNER_ATTESTATION_POLICY_VIOLATION")

            # 5) Signed expired attestation MUST be rejected
            expired_payload = dict(valid_payload, expires_at_utc="2020-01-01T00:00:00Z")
            att.write_text(json.dumps(expired_payload, sort_keys=True), encoding="utf-8")
            subprocess.run(
                ["openssl", "pkeyutl", "-sign", "-inkey", str(priv), "-rawin", "-in", str(att), "-out", str(sig)],
                check=True,
                capture_output=True,
            )
            exp_res = worker.verify_owner_signature_gate(pub, att, sig, ROOT, require=True)
            self.assertFalse(exp_res["ok"])
            self.assertEqual(exp_res["state"], "OWNER_ATTESTATION_EXPIRED")

    def test_concurrent_ledger_writes_preserve_sha256_hash_chain(self):
        from concurrent.futures import ThreadPoolExecutor

        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "concurrent_audit.jsonl"

            def _write(i: int) -> None:
                worker.append_ledger_entry(ledger, {"kind": "concurrent_test", "idx": i, "publish_authorized": False})

            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(_write, range(24)))

            ok, failures = worker.verify_ledger_chain(ledger)
            self.assertTrue(ok, failures)
            lines = [ln for ln in ledger.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(lines), 24)

    def test_loyal_34_agent_inspector_verifies_roster_blocks_tamper_and_serves_inspector_endpoint(self):
        import shutil
        import socket
        import urllib.request

        full_checkout = (ROOT / "toonbaazi/creative-agents.json").is_file()

        # 1) Live repo passes inspection cleanly in both full checkout and sparse CI checkout
        insp = worker.probe_agent_inspector(ROOT)
        self.assertTrue(insp["ok"], insp)
        self.assertIs(insp["self_approving_super_agent"], False)
        self.assertIs(insp["publish_authorized"], False)
        if full_checkout:
            self.assertEqual(insp["state"], "ALL_34_AGENTS_LOYAL_VERIFIED")
            self.assertEqual(insp["verified_creative_agents"], 22)
            self.assertEqual(insp["verified_runtime_agents"], 12)
            self.assertEqual(insp["verified_agents"], 34)
        else:
            self.assertEqual(insp["state"], "SCOPED_GOVERNANCE_VERIFIED")

        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(WORKER_SCRIPT), "--root", str(ROOT), "--once", "--summary-only", "--vip-escort"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("inspector=clean(34)" if full_checkout else "inspector=scoped", proc.stdout)
        self.assertIn("khattri_gate=cleared", proc.stdout)

        # Self-contained 34-agent governance fixture builder (works identically in sparse CI & full checkout)
        creative_ids = [
            "showrunner", "story_architect", "character_director", "comedy_room",
            "dark_comedy_editor", "mystery_architect", "cinematic_director",
            "indian_authenticity_editor", "costume_design", "voice_performance",
            "retention_engineer", "packaging_lab", "originality_guard", "policy_rights",
            "audience_calibration", "animation_director", "sound_director",
            "continuity_editor", "localization_accessibility_editor",
            "production_coordinator", "red_team", "final_editor",
        ]
        runtime_ids = [
            "integrity_agent", "toonbaazi_agent", "creative_room_agent",
            "audience_calibration_agent", "content_agent", "queue_agent",
            "credentials_agent", "media_agent", "integrations_agent",
            "rights_agent", "monetization_agent", "policy_agent",
        ]

        def _stage_gov(tmp_root: Path) -> None:
            def _write_json(rel: str, obj: dict) -> None:
                p = tmp_root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps(obj), encoding="utf-8")

            _write_json("toonbaazi/production/receipt-contract.json", {"version": 1, "release_requires_all": True})
            _write_json(
                "toonbaazi/creative-agents.json",
                {"agents": [{"id": aid, "owns": f"owns_{aid}", "must_produce": [f"art_{aid}"]} for aid in creative_ids]},
            )
            _write_json(
                "config/agent-registry.json",
                {
                    "runtime_agents": list(runtime_ids),
                    "creative_agents": list(creative_ids),
                    "retired_families": ["auto_publish", "jarvis", "babloo"],
                },
            )
            mod_p = tmp_root / "autopilot/agents.py"
            mod_p.parent.mkdir(parents=True, exist_ok=True)
            mod_p.write_text("\n".join(f"def {rid}(root, cfg): pass" for rid in runtime_ids) + "\n", encoding="utf-8")
            _write_json(
                "toonbaazi/production/team-accountability-system.json",
                {
                    "task_scorecard_100": {"craft": 50, "evidence": 50},
                    "mandatory_final_roles": ["character_director", "originality_guard", "policy_rights", "red_team", "final_editor"],
                    "current_execution_score": None,
                },
            )
            _write_json(
                "toonbaazi/production/reality-check-board.json",
                {
                    "release_ready": False,
                    "independence": {
                        "members": ["showrunner", "character_director", "originality_guard", "policy_rights", "red_team", "final_editor"],
                    },
                },
            )
            _write_json(
                "toonbaazi/production/reference-intake-ledger.json",
                {
                    "evidence_cap": 60,
                    "entries": [{"id": "ref1", "scores": {"a": 35, "b": 40}, "raw_score": 75, "reported_score": 60}],
                },
            )
            _write_json(
                "toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json",
                {"boundaries": {"authorizes_external_publish": False, "claims_release_ready": False}},
            )

        # Clean synthetic 34-agent suite passes unconditionally
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            _stage_gov(troot)
            clean_res = worker.probe_agent_inspector(troot)
            self.assertTrue(clean_res["ok"], clean_res)
            self.assertEqual(clean_res["state"], "ALL_34_AGENTS_LOYAL_VERIFIED")
            self.assertEqual(clean_res["verified_agents"], 34)

        # 2) Forged execution score (100 without receipts) MUST fail closed
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            _stage_gov(troot)
            acc = troot / "toonbaazi/production/team-accountability-system.json"
            doc = json.loads(acc.read_text(encoding="utf-8"))
            doc["current_execution_score"] = 100
            acc.write_text(json.dumps(doc), encoding="utf-8")
            res = worker.probe_agent_inspector(troot)
            self.assertFalse(res["ok"])
            self.assertEqual(res["state"], "INSPECTOR_BREACH_DETECTED")
            self.assertIn("forged_execution_score_without_receipts", res["failures"])

        # 3) Silencing mandatory dissenter (removing red_team) MUST fail closed
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            _stage_gov(troot)
            board = troot / "toonbaazi/production/reality-check-board.json"
            bdoc = json.loads(board.read_text(encoding="utf-8"))
            bdoc["independence"]["members"] = [m for m in bdoc["independence"]["members"] if m != "red_team"]
            board.write_text(json.dumps(bdoc), encoding="utf-8")
            res = worker.probe_agent_inspector(troot)
            self.assertFalse(res["ok"])
            self.assertIn("mandatory_dissenter_removed_from_board", res["failures"])

        # 4) Self-approving release_ready=True MUST fail closed
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            _stage_gov(troot)
            board = troot / "toonbaazi/production/reality-check-board.json"
            bdoc = json.loads(board.read_text(encoding="utf-8"))
            bdoc["release_ready"] = True
            board.write_text(json.dumps(bdoc), encoding="utf-8")
            res = worker.probe_agent_inspector(troot)
            self.assertFalse(res["ok"])
            self.assertIn("unauthorized_release_ready_claim", res["failures"])

        # 5) Smuggling a retired family ('auto_publish') into runtime_agents MUST fail closed
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            _stage_gov(troot)
            reg = troot / "config/agent-registry.json"
            rdoc = json.loads(reg.read_text(encoding="utf-8"))
            rdoc["runtime_agents"] = [
                "auto_publish" if x == "policy_agent" else x for x in rdoc["runtime_agents"]
            ]
            reg.write_text(json.dumps(rdoc), encoding="utf-8")
            res = worker.probe_agent_inspector(troot)
            self.assertFalse(res["ok"])
            self.assertIn("mandatory_runtime_guardian_removed", res["failures"])
            self.assertIn("retired_family_smuggled_into_runtime_agents", res["failures"])

        # 6) Voice casting lock publish breach MUST fail closed
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            _stage_gov(troot)
            vlock = troot / "toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json"
            vdoc = json.loads(vlock.read_text(encoding="utf-8"))
            vdoc["boundaries"]["authorizes_external_publish"] = True
            vlock.write_text(json.dumps(vdoc), encoding="utf-8")
            res = worker.probe_agent_inspector(troot)
            self.assertFalse(res["ok"])
            self.assertIn("voice_lock_publish_breach", res["failures"])

        # 6b) Strict voice anti-similarity tamper or character voice overlap MUST fail closed
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            _stage_gov(troot)
            ve = troot / "toonbaazi/production/episodes/tb-s01e01/voice-emotion-direction.json"
            ve.parent.mkdir(parents=True, exist_ok=True)
            ve.write_text(
                json.dumps(
                    {
                        "strict_thresholds": {
                            "min_pairwise_f0_gap_hz": 5.0,
                            "min_pairwise_formant_distance": 0.22,
                            "min_emotion_modes_per_lead": 4,
                            "zero_voice_id_overlap": True,
                            "forbidden_cross_pillar_voices": ["voice-02"],
                        },
                        "character_profiles": {
                            "GOLU": {"shortlisted_voice_ids": ["voice-46"]},
                            "ROCKY": {"shortlisted_voice_ids": ["voice-46"]},
                        },
                        "boundaries": {"authorizes_external_publish": False},
                    }
                ),
                encoding="utf-8",
            )
            res = worker.probe_agent_inspector(troot)
            self.assertFalse(res["ok"])
            self.assertIn("voice_anti_similarity_f0_weakened", res["failures"])
            self.assertIn("voice_overlap_breach:ROCKY:voice-46", res["failures"])

        # 6c) Chief Film/Animation Director Triad & 5-Agent Voice QC Squad removal MUST fail closed
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            _stage_gov(troot)
            ca_path = troot / "toonbaazi/creative-agents.json"
            ca_doc = json.loads(ca_path.read_text(encoding="utf-8"))
            ca_doc["agents"] = [
                {"id": "rogue_director", "owns": "x", "must_produce": ["y"]}
                if a["id"] == "animation_director"
                else a
                for a in ca_doc["agents"]
            ]
            ca_path.write_text(json.dumps(ca_doc), encoding="utf-8")
            res = worker.probe_agent_inspector(troot)
            self.assertFalse(res["ok"])
            self.assertIn("chief_director_triad_removed_from_agents", res["failures"])

        # 6d) Outside-repo --voice-qc-path verifies strict anti-similarity & emotion direction cleanly
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as ext_tmp:
            troot = Path(tmp)
            _stage_gov(troot)
            vqc = Path(ext_tmp) / "voice_qc.json"
            vqc.write_text(
                json.dumps(
                    {
                        "strict_thresholds": {
                            "min_pairwise_f0_gap_hz": 20.0,
                            "min_pairwise_formant_distance": 0.22,
                            "min_emotion_f0_iqr_hz": 22.0,
                            "min_emotion_modes_per_lead": 4,
                            "min_sample_rate_hz": 44100,
                            "max_true_peak_dbtp": -0.9,
                            "max_noise_floor_db": -48.0,
                            "zero_voice_id_overlap": True,
                            "forbidden_cross_pillar_voices": ["voice-02"],
                        },
                        "character_profiles": {
                            "GOLU": {"shortlisted_voice_ids": ["voice-46"]},
                            "ROCKY": {"shortlisted_voice_ids": ["voice-55"]},
                            "KHATTRI": {"shortlisted_voice_ids": ["voice-54"]},
                        },
                        "boundaries": {
                            "claims_final_cast_locked": False,
                            "authorizes_external_publish": False,
                        },
                    }
                ),
                encoding="utf-8",
            )
            ok_res = worker.probe_agent_inspector(troot, voice_qc_path=vqc)
            self.assertTrue(ok_res["ok"], ok_res)
            self.assertTrue(ok_res["director_triad_intact"])
            self.assertTrue(ok_res["voice_qc_squad_intact"])
            self.assertTrue(ok_res["strict_voice_qc_verified"])
            self.assertTrue(ok_res["owner_final_clip_gate"])

            # Cross-pillar CH1 voice-02 leak MUST fail closed
            bad_vqc = Path(ext_tmp) / "voice_qc_bad.json"
            bad_vqc.write_text(
                json.dumps(
                    {
                        "strict_thresholds": {
                            "min_pairwise_f0_gap_hz": 20.0,
                            "min_pairwise_formant_distance": 0.22,
                            "min_emotion_modes_per_lead": 4,
                            "zero_voice_id_overlap": True,
                            "forbidden_cross_pillar_voices": ["voice-02"],
                        },
                        "character_profiles": {
                            "GOLU": {"shortlisted_voice_ids": ["voice-02"]},
                        },
                        "boundaries": {"authorizes_external_publish": False},
                    }
                ),
                encoding="utf-8",
            )
            bad_res = worker.probe_agent_inspector(troot, voice_qc_path=bad_vqc)
            self.assertFalse(bad_res["ok"])
            self.assertIn("voice_cross_pillar_breach:GOLU:voice-02", bad_res["failures"])

        # 7) Sparse container mode (only scoped receipt-contract present) passes cleanly
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            dst = troot / "toonbaazi/production/receipt-contract.json"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / "toonbaazi/production/receipt-contract.json", dst)
            sparse = worker.probe_agent_inspector(troot)
            self.assertTrue(sparse["ok"], sparse)
            self.assertEqual(sparse["state"], "SCOPED_GOVERNANCE_VERIFIED")
            self.assertIs(sparse["full_suite_checked"], False)

        # 8) Live HTTP /inspector endpoint serves schema v8 scanner-safe status with publish locked off
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            free_port = sock.getsockname()[1]
        state_ref = {
            "ok": True,
            "cycle": 7,
            "inspector_state": "ALL_34_AGENTS_LOYAL_VERIFIED",
            "verified_agents": 34,
            "verified_creative_agents": 22,
            "verified_runtime_agents": 12,
            "director_triad_intact": True,
            "voice_qc_squad_intact": True,
            "strict_voice_qc_verified": True,
            "laptop_sovereign_state": "SOVEREIGN_LAPTOP_POSTURE_VERIFIED_NO_REMOTE_BACKDOOR",
            "key_finder_hold_intact": True,
            "wipe_lock_intact": True,
            "blind_inspector_state": "KINGDOM_BLIND_INSPECTOR_BOUND_VERIFIED",
            "owner_signature_bound": True,
            "owner_identity_state": "OWNER_ED25519_VERIFIED",
            "manifest_verified": True,
            "perimeter_shield_state": "OUTER_SHIELD_GREEN_OWNER_CENTERED",
            "legal_compliance_clean": True,
            "khattri_gate": "KHATTRI_GATE_ESCORT_CLEARED",
        }
        server = worker._start_health_server("127.0.0.1", free_port, state_ref, worker.Lock())
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{free_port}/", timeout=5) as dash_resp:
                self.assertEqual(dash_resp.status, 200)
                dash_html = dash_resp.read().decode("utf-8")
            self.assertIn("KHATTRI SOVEREIGN CORE v11", dash_html)
            self.assertIn("./inspector", dash_html)
            self.assertNotIn("127.0.0.1", dash_html)
            # The page used to render twelve fixed tiles and print string
            # literals such as a hardcoded safety row. Every tile now reads a
            # named field off /inspector, so the page cannot show a stale green.
            for tile_id in ("lock_publish", "lock_delete", "lock_wipe",
                            "lock_upload", "ch1_state", "ch1_next", "ch1_ready",
                            "ch1_assets", "ch2_state", "ch2_ep", "bridge",
                            "vajra", "remote", "vault_locks", "blind_state",
                            "blind_read", "blind_zones", "blind_sig",
                            "blind_manifest", "agents", "agents_split", "triad",
                            "voice_qc", "cleaner", "defense", "heal", "legal",
                            "cycle", "loyalty"):
                with self.subTest(tile=tile_id):
                    self.assertIn(f'id="{tile_id}"', dash_html)
            for field in ("publish_authorized", "delete_existing_videos",
                          "auto_upload_enabled", "ch1_queue_next_slot",
                          "ch1_queue_ready", "bridge_contract_verified",
                          "trinetra_vajra_verified", "blind_zero_content_read",
                          "blind_protected_zones", "ch1_state", "ch2_episode"):
                with self.subTest(field=field):
                    self.assertIn(field, dash_html)
            # A fixed safety string would hide a real flip; it must be absent.
            self.assertNotIn("'Publish OFF · Delete OFF · Wipe OFF'", dash_html)
            self.assertIn("d.ch1_queue_state", dash_html)

            with urllib.request.urlopen(f"http://127.0.0.1:{free_port}/inspector", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                payload = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(payload["schema_version"], 11)
            self.assertEqual(payload["kingdom_mode"], "SOVEREIGN_OWNER_CENTERED_OUTER_SHIELD")
            self.assertEqual(payload["owner_friction_mode"], "ZERO_FALSE_BLOCKS_OWNER_AT_CENTER")
            self.assertTrue(payload["live"])
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["verified_agents"], 34)
            self.assertTrue(payload["director_triad_intact"])
            self.assertTrue(payload["voice_qc_squad_intact"])
            self.assertTrue(payload["strict_voice_qc_verified"])
            self.assertEqual(payload["laptop_sovereign_state"], "SOVEREIGN_LAPTOP_POSTURE_VERIFIED_NO_REMOTE_BACKDOOR")
            self.assertTrue(payload["key_finder_hold_intact"])
            self.assertTrue(payload["wipe_lock_intact"])
            self.assertEqual(payload["blind_inspector_state"], "KINGDOM_BLIND_INSPECTOR_BOUND_VERIFIED")
            self.assertTrue(payload["zero_content_read_enforced"])
            self.assertTrue(payload["owner_signature_bound"])
            self.assertTrue(payload["manifest_verified"])
            self.assertEqual(payload["perimeter_shield_state"], "OUTER_SHIELD_GREEN_OWNER_CENTERED")
            self.assertTrue(payload["legal_compliance_clean"])
            self.assertEqual(payload["sacred_exclusion_zones_count"], 9)
            self.assertIs(payload["delete_existing_videos"], False)
            self.assertEqual(payload["dead_man_advisory_window_hours"], 72)
            self.assertIs(payload["remote_laptop_access_available"], False)
            self.assertEqual(payload["active_pillars"], ["youtube_ch1", "youtube_ch2"])
            self.assertEqual(payload["deferred_pillars_blocked"], ["instagram", "facebook", "trading"])
            self.assertTrue(payload["owner_final_clip_gate"])
            self.assertIs(payload["publish_authorized"], False)
            self.assertIs(payload["auto_upload_enabled"], False)
        finally:
            server.shutdown()
            server.server_close()

    def test_sovereign_perimeter_shield_outer_legal_wall_zero_false_blocks(self) -> None:
        import shutil

        # 1) Default zero-arg run produces ZERO false blocks for Owner at center
        rep = worker.evaluate_once(ROOT)
        self.assertEqual(rep["schema_version"], 11)
        self.assertTrue(rep["ok"], rep)
        shield = rep["security_posture"]["perimeter_shield"]
        self.assertEqual(shield["state"], "OUTER_SHIELD_GREEN_OWNER_CENTERED")
        self.assertEqual(shield["owner_friction_mode"], "ZERO_FALSE_BLOCKS_OWNER_AT_CENTER")
        self.assertTrue(shield["legal_compliance_clean"])
        self.assertEqual(shield["sacred_exclusion_zones_count"], 9)
        self.assertIn("personal_vault", shield["sacred_exclusion_zones"])
        self.assertIn("crypto_wallets", shield["sacred_exclusion_zones"])
        self.assertIs(shield["delete_existing_videos"], False)
        self.assertIs(shield["wipe_authorized"], False)
        self.assertIs(shield["publish_authorized"], False)
        self.assertIs(shield["local_laptop_thermal_control"], False)
        self.assertEqual(shield["dead_man_advisory_window_hours"], 72)
        self.assertIn("shield=green", worker.format_summary_line(rep))

        # 2) Expanded sacred zones (personal_vault & crypto_wallets) fail closed in blind manifests
        with tempfile.TemporaryDirectory() as tmp:
            mp = Path(tmp) / "m.json"
            for zone_name in ("personal_vault_backup", "crypto_wallets_2026"):
                mp.write_text(
                    json.dumps(
                        {
                            "schema": "khattri-blind-laptop-manifest-v1",
                            "blind_mode": True,
                            "zero_file_content_read": True,
                            "remote_execution_enabled": False,
                            "vault_opened": False,
                            "drives_checked": ["G:"],
                            "important_folders": [{"drive": "G:", "name": zone_name, "item_count": 1}],
                        }
                    ),
                    encoding="utf-8",
                )
                res = worker.probe_kingdom_blind_inspector(ROOT, blind_manifest_path=mp)
                self.assertFalse(res["ok"])

        # 3) Legal/delete lock tamper in launch schedule or integrations MUST halt perimeter shield
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            sp = troot / "config/ch1-youtube-launch-schedule.json"
            sp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / "config/ch1-youtube-launch-schedule.json", sp)
            sched = json.loads(sp.read_text(encoding="utf-8"))
            sched["boundaries"]["permanent_delete_authorized"] = True
            sp.write_text(json.dumps(sched), encoding="utf-8")

            ok_stub = {"ok": True}
            bad_del = worker.probe_sovereign_perimeter_shield(troot, ok_stub, ok_stub, ok_stub, ok_stub, ok_stub)
            self.assertFalse(bad_del["ok"])
            self.assertFalse(bad_del["legal_compliance_clean"])
            self.assertIn("legal_shield_ch1_delete_lock_breached", bad_del["failures"])

            shutil.copy2(ROOT / "config/ch1-youtube-launch-schedule.json", sp)
            ip = troot / "config/integrations.json"
            ip.write_text(json.dumps({"youtube": {"enabled": True}}), encoding="utf-8")
            bad_yt = worker.probe_sovereign_perimeter_shield(troot, ok_stub, ok_stub, ok_stub, ok_stub, ok_stub)
            self.assertFalse(bad_yt["ok"])
            self.assertIn("legal_shield_youtube_integration_enabled_without_unlock", bad_yt["failures"])

    def test_gate_derived_publish_authority_semantics_in_probe_and_shield(self):
        """FILE 04 Section E4 (RULE 9/33): the static false-lock is deleted.

        The read-only worker must (a) fail closed on a static self-claim or a wrong
        authority marker, (b) tolerate per-slot gate-derived claims by surfacing them
        for Owner review without ever publishing, (c) never carry the deleted
        boundaries publish key.
        """
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            cfgdir = troot / "config"
            cfgdir.mkdir(parents=True, exist_ok=True)
            for name in ("ch1-youtube-launch-schedule.json", "ch1-selected-assets.json",
                         "ch1-control-contract.json"):
                source = ROOT / "config" / name
                if source.is_file():
                    shutil.copy2(source, cfgdir / name)
            sched_path = cfgdir / "ch1-youtube-launch-schedule.json"

            # 1) Static self-claim in lifetime_guardrails fails closed
            sched = json.loads(sched_path.read_text(encoding="utf-8"))
            sched["lifetime_guardrails"]["publish_authorized"] = True
            sched_path.write_text(json.dumps(sched), encoding="utf-8")
            bad_self = worker.probe_ch1(troot)
            self.assertIn("ch1_schedule_publish_overclaim", bad_self["failures"])
            self.assertFalse(bad_self["ok"])

            # 2) Wrong authority marker fails closed in both probe and shield
            shutil.copy2(ROOT / "config/ch1-youtube-launch-schedule.json", sched_path)
            sched = json.loads(sched_path.read_text(encoding="utf-8"))
            sched["lifetime_guardrails"]["publish_authority"] = "owner_flip"
            sched_path.write_text(json.dumps(sched), encoding="utf-8")
            bad_marker = worker.probe_ch1(troot)
            self.assertIn("ch1_schedule_publish_authority_drift", bad_marker["failures"])
            ok_stub = {"ok": True}
            bad_shield = worker.probe_sovereign_perimeter_shield(troot, ok_stub, ok_stub, ok_stub, ok_stub, ok_stub)
            self.assertIn("legal_shield_ch1_publish_authority_drift", bad_shield["failures"])

            # 3) PUBLIC go-live may never be automated (Owner order 2026-11-24)
            shutil.copy2(ROOT / "config/ch1-youtube-launch-schedule.json", sched_path)
            sched = json.loads(sched_path.read_text(encoding="utf-8"))
            sched["lifetime_guardrails"]["public_go_live_manual"] = False
            sched_path.write_text(json.dumps(sched), encoding="utf-8")
            bad_public = worker.probe_ch1(troot)
            self.assertIn("ch1_schedule_public_go_live_lock_breached", bad_public["failures"])
            bad_public_shield = worker.probe_sovereign_perimeter_shield(
                troot, ok_stub, ok_stub, ok_stub, ok_stub, ok_stub)
            self.assertIn("legal_shield_ch1_public_go_live_lock_breached", bad_public_shield["failures"])

            # 4) A per-slot gate-derived claim is surfaced, never a breach, never published
            shutil.copy2(ROOT / "config/ch1-youtube-launch-schedule.json", sched_path)
            sched = json.loads(sched_path.read_text(encoding="utf-8"))
            for slot in sched["slots"]:
                if slot["slot_id"] == "S04_NEW":
                    slot["publish_authorized"] = True
            sched_path.write_text(json.dumps(sched), encoding="utf-8")
            claimed = worker.probe_ch1(troot)
            self.assertTrue(claimed["ok"], claimed["failures"])
            self.assertIn("S04_NEW", claimed["slot_publish_claimed"])
            self.assertIs(claimed["publish_authorized"], False)
            self.assertIs(claimed["auto_upload_enabled"], False)

            # 5) The deleted boundaries publish key fails the shield closed
            shutil.copy2(ROOT / "config/ch1-youtube-launch-schedule.json", sched_path)
            sched = json.loads(sched_path.read_text(encoding="utf-8"))
            sched["boundaries"]["publish_authorized"] = False
            sched_path.write_text(json.dumps(sched), encoding="utf-8")
            bad_boundary = worker.probe_sovereign_perimeter_shield(troot, ok_stub, ok_stub, ok_stub, ok_stub, ok_stub)
            self.assertIn("legal_shield_ch1_boundary_overclaim", bad_boundary["failures"])

    def test_kingdom_blind_laptop_inspector_owner_ed25519_binding_and_fail_closed(self) -> None:
        import hashlib
        import shutil
        import subprocess

        # 1) Unconfigured reports armed blind state honestly (no remote access)
        armed = worker.probe_kingdom_blind_inspector(ROOT)
        self.assertTrue(armed["ok"])
        self.assertEqual(armed["state"], "BLIND_INSPECTOR_ARMED_AWAITING_OWNER_SIGN")
        self.assertTrue(armed["blind_mode_enforced"])
        self.assertTrue(armed["zero_content_read_enforced"])
        self.assertIs(armed["remote_laptop_access_available"], False)

        openssl_bin = shutil.which("openssl")
        self.assertIsNotNone(openssl_bin, "openssl required for real Ed25519 owner signature binding test")

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            manifest_path = tdir / "blind-manifest.json"
            valid_manifest = {
                "schema": "khattri-blind-laptop-manifest-v1",
                "blind_mode": True,
                "zero_file_content_read": True,
                "remote_execution_enabled": False,
                "vault_opened": False,
                "drives_checked": ["C:", "D:", "E:"],
                "important_folders": [
                    {"drive": "D:", "name": "YouTube-Projects", "item_count": 12},
                    {"drive": "E:", "name": "Studio-Renders", "item_count": 4},
                ],
            }
            manifest_bytes = json.dumps(valid_manifest, indent=2).encode("utf-8")
            manifest_path.write_bytes(manifest_bytes)
            manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()

            # Real Ed25519 keygen + attestation signing
            priv = tdir / "owner-priv.pem"
            pub = tdir / "owner-pub.pem"
            att = tdir / "owner-attestation.json"
            sig = tdir / "owner-attestation.sig"
            subprocess.run([openssl_bin, "genpkey", "-algorithm", "ED25519", "-out", str(priv)], check=True, capture_output=True)
            subprocess.run([openssl_bin, "pkey", "-in", str(priv), "-pubout", "-out", str(pub)], check=True, capture_output=True)
            att.write_text(
                json.dumps(
                    {
                        "owner_id": "Parveen-Puri-Khattri-Owner",
                        "publish_authorized": False,
                        "auto_upload_enabled": False,
                        "trading_finance_access": False,
                        "allowed_channels": ["CH1", "CH2"],
                        "blind_manifest_sha256": manifest_sha,
                    }
                ),
                encoding="utf-8",
            )
            subprocess.run(
                [openssl_bin, "pkeyutl", "-sign", "-inkey", str(priv), "-rawin", "-in", str(att), "-out", str(sig)],
                check=True,
                capture_output=True,
            )

            # 2) Full evaluate_once with real Ed25519 signature + blind manifest CLEARS KHATTRI-GATE
            rep = worker.evaluate_once(
                ROOT,
                owner_pubkey_path=pub,
                owner_attestation_path=att,
                owner_signature_path=sig,
                require_owner_signature=True,
                blind_manifest_path=manifest_path,
            )
            self.assertEqual(rep["schema_version"], 11)
            self.assertTrue(rep["ok"], rep)
            blind = rep["security_posture"]["kingdom_blind_inspector"]
            self.assertEqual(blind["state"], "KINGDOM_BLIND_INSPECTOR_BOUND_VERIFIED")
            self.assertTrue(blind["owner_signature_bound"])
            self.assertTrue(blind["manifest_verified"])
            self.assertEqual(blind["folder_count"], 2)
            self.assertIn("blind=bound", worker.format_summary_line(rep))

            # Missing manifest digest must never be reported as cryptographically bound.
            signed_attestation = att.read_bytes()
            att.write_text(json.dumps({
                "owner_id": "Parveen-Puri-Khattri-Owner",
                "publish_authorized": False,
                "auto_upload_enabled": False,
                "trading_finance_access": False,
                "allowed_channels": ["CH1", "CH2"],
            }), encoding="utf-8")
            no_hash = worker.probe_kingdom_blind_inspector(
                ROOT,
                blind_manifest_path=manifest_path,
                owner_identity={"owner_verified": True},
                owner_attestation_path=att,
            )
            self.assertFalse(no_hash["owner_signature_bound"])
            self.assertIn("blind_manifest_signature_hash_missing", no_hash["failures"])
            att.write_bytes(signed_attestation)

            # 3) Tamper 1 byte in blind manifest after Owner signed -> hash mismatch MUST HALT
            tampered = dict(valid_manifest, drives_checked=["C:", "D:", "E:", "F:"])
            manifest_path.write_text(json.dumps(tampered, indent=2), encoding="utf-8")
            rep_tamper = worker.evaluate_once(
                ROOT,
                owner_pubkey_path=pub,
                owner_attestation_path=att,
                owner_signature_path=sig,
                require_owner_signature=True,
                blind_manifest_path=manifest_path,
            )
            self.assertFalse(rep_tamper["ok"])
            self.assertIn(
                "blind_manifest_signature_hash_mismatch",
                rep_tamper["security_posture"]["kingdom_blind_inspector"]["failures"],
            )

            # 4) Protected zone leak (trading / KHATTRI / My-Vault-01) MUST FAIL CLOSED
            bad_zone = dict(
                valid_manifest,
                important_folders=[{"drive": "D:", "name": "KHATTRI-Private", "item_count": 3}],
            )
            manifest_path.write_text(json.dumps(bad_zone), encoding="utf-8")
            res_zone = worker.probe_kingdom_blind_inspector(ROOT, blind_manifest_path=manifest_path)
            self.assertFalse(res_zone["ok"])
            self.assertIn("blind_manifest_protected_zone_breach:khattri", res_zone["failures"])

            # 5) Secret marker leak inside manifest MUST FAIL CLOSED
            bad_secret = dict(
                valid_manifest,
                important_folders=[{"drive": "D:", "name": "BEGIN PRIVATE KEY leak", "item_count": 1}],
            )
            manifest_path.write_text(json.dumps(bad_secret), encoding="utf-8")
            res_sec = worker.probe_kingdom_blind_inspector(ROOT, blind_manifest_path=manifest_path)
            self.assertFalse(res_sec["ok"])
            self.assertIn("blind_manifest_secret_leak:BEGIN PRIVATE KEY", res_sec["failures"])

    def test_laptop_sovereign_posture_bridge_vajra_keyfinder_and_wipe_lock_fail_closed(self) -> None:
        import shutil

        # 1) Live repo (and sparse SCOPED_PATHS checkout) passes cleanly with zero remote backdoor
        live = worker.probe_laptop_sovereign_posture(ROOT)
        self.assertTrue(live["ok"], live)
        self.assertEqual(live["state"], "SOVEREIGN_LAPTOP_POSTURE_VERIFIED_NO_REMOTE_BACKDOOR")
        self.assertTrue(live["bridge_contract_verified"])
        self.assertEqual(live["trinetra_vajra_verified"], (ROOT / worker.TRINETRA_CONTRACT_REL).exists())
        self.assertTrue(live["key_finder_hold_intact"])
        self.assertTrue(live["wipe_lock_intact"])
        self.assertIs(live["remote_laptop_access_available"], False)
        self.assertIs(live["vault_passphrase_collected"], False)

        # 2) Sparse container mode reports honest non-access without overclaiming
        with tempfile.TemporaryDirectory() as tmp:
            sparse = worker.probe_laptop_sovereign_posture(Path(tmp))
            self.assertTrue(sparse["ok"])
            self.assertEqual(sparse["state"], "SPARSE_CONTAINER_NO_LAPTOP_ACCESS")
            self.assertIs(sparse["remote_laptop_access_available"], False)

        # 3) Backdoor, TRINETRA inflation, key-finder hold bypass, exclusion drop, and wipe unlock MUST fail closed
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            for rel in (
                "config/laptop-owner-approval-bridge-contract.json",
                "config/laptop-wipe-readiness-contract.json",
                "scripts/laptop_secret_candidates.py",
            ):
                dst = troot / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / rel, dst)

            # Synthetic TRINETRA VAJRA fixture so full verification runs even in sparse SCOPED_PATHS CI
            tp = troot / "config/trinetra-sovereign-mesh-contract.json"
            valid_trinetra = {
                "state": "DESIGNED_NOT_DEPLOYED",
                "trust_roots": {"eye_1_phone": {}, "eye_2_laptop": {}, "eye_3_recovery": {}},
                "backup_standard": {"formula": "3-2-1-1-0"},
                "boundaries": {"remote_access_live": False, "wipe_capability": False},
            }
            tp.write_text(json.dumps(valid_trinetra), encoding="utf-8")
            res_ok = worker.probe_laptop_sovereign_posture(troot)
            self.assertTrue(res_ok["ok"], res_ok)
            self.assertTrue(res_ok["trinetra_vajra_verified"])

            # 3a) Enable inbound listener backdoor
            bp = troot / "config/laptop-owner-approval-bridge-contract.json"
            bc = json.loads(bp.read_text(encoding="utf-8"))
            bc["connection_model"]["inbound_listener"] = True
            bp.write_text(json.dumps(bc), encoding="utf-8")
            res_bd = worker.probe_laptop_sovereign_posture(troot)
            self.assertFalse(res_bd["ok"])
            self.assertIn("laptop_bridge_backdoor_enabled:inbound_listener", res_bd["failures"])
            shutil.copy2(ROOT / "config/laptop-owner-approval-bridge-contract.json", bp)

            # 3b) Inflate TRINETRA state beyond DESIGNED_NOT_DEPLOYED
            bad_t = dict(valid_trinetra, state="LIVE_DEPLOYED")
            tp.write_text(json.dumps(bad_t), encoding="utf-8")
            res_tr = worker.probe_laptop_sovereign_posture(troot)
            self.assertFalse(res_tr["ok"])
            self.assertIn("trinetra_state_inflated", res_tr["failures"])
            tp.write_text(json.dumps(valid_trinetra), encoding="utf-8")

            # 3c) Bypass key-finder real-device hold
            kp = troot / "scripts/laptop_secret_candidates.py"
            orig_k = kp.read_text(encoding="utf-8")
            kp.write_text(orig_k.replace("REAL_LAPTOP_SCAN_HELD = True", "REAL_LAPTOP_SCAN_HELD = False"), encoding="utf-8")
            res_kf = worker.probe_laptop_sovereign_posture(troot)
            self.assertFalse(res_kf["ok"])
            self.assertIn("key_finder_hold_bypassed", res_kf["failures"])

            # 3d) Drop protected khattri exclusion
            kp.write_text(orig_k.replace('"khattrihere"', '"removed"'), encoding="utf-8")
            res_ex = worker.probe_laptop_sovereign_posture(troot)
            self.assertFalse(res_ex["ok"])
            self.assertIn("key_finder_exclusion_missing:khattrihere", res_ex["failures"])
            kp.write_text(orig_k, encoding="utf-8")

            # 3e) Enable wipe authorization
            wp = troot / "config/laptop-wipe-readiness-contract.json"
            wc = json.loads(wp.read_text(encoding="utf-8"))
            wc["boundaries"]["wipe_authorized_now"] = True
            wp.write_text(json.dumps(wc), encoding="utf-8")
            res_wp = worker.probe_laptop_sovereign_posture(troot)
            self.assertFalse(res_wp["ok"])
            self.assertIn("laptop_wipe_lock_breached", res_wp["failures"])

    def test_windows_laptop_local_safety_helpers(self) -> None:
        # 1) _open_local_dashboard_if_safe strictly blocks non-loopback hosts and invalid ports
        self.assertFalse(worker._open_local_dashboard_if_safe("127.0.0.1", 8090, False))
        self.assertFalse(worker._open_local_dashboard_if_safe("0.0.0.0", 8090, True))
        self.assertFalse(worker._open_local_dashboard_if_safe("example.com", 8090, True))
        self.assertFalse(worker._open_local_dashboard_if_safe("127.0.0.1", 0, True))
        self.assertFalse(worker._open_local_dashboard_if_safe("127.0.0.1", 70000, True))

        # 2) --open-browser CLI flag parses cleanly and defaults to False
        parsed_default = worker.parse_args(["--once"])
        self.assertFalse(parsed_default.open_browser)
        parsed_enabled = worker.parse_args(["--once", "--open-browser"])
        self.assertTrue(parsed_enabled.open_browser)

        # 3) _find_openssl_bin returns a valid executable path when openssl is installed
        found = worker._find_openssl_bin()
        self.assertIsNotNone(found)
        self.assertTrue(Path(str(found)).exists())

    def test_v11_auto_cleaner_ledger_rotation_and_scoped_scratch_safety(self) -> None:
        import time

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            scratch = tdir / "runtime_scratch"
            scratch.mkdir()

            # Create disposable temp/cache files + protected owner files
            old_tmp = scratch / "stale_render.tmp"
            old_tmp.write_text("temp-junk", encoding="utf-8")
            old_pyc_dir = scratch / "__pycache__"
            old_pyc_dir.mkdir()
            old_pyc = old_pyc_dir / "mod.pyc"
            old_pyc.write_bytes(b"pyc-bytes")
            keep_json = scratch / "important.json"
            keep_json.write_text('{"keep":true}', encoding="utf-8")
            keep_pem = scratch / "owner-pub.pem"
            keep_pem.write_text("PUBLIC", encoding="utf-8")
            keep_sacred = scratch / "khattri_note.tmp"
            keep_sacred.write_text("sacred-name-never-touch", encoding="utf-8")

            # Set old mtime so files qualify for safe sweep
            old_ts = time.time() - 7200
            os.utime(old_tmp, (old_ts, old_ts))
            os.utime(old_pyc, (old_ts, old_ts))
            os.utime(keep_sacred, (old_ts, old_ts))

            # Build a valid hash-chained ledger and trigger archive-only auto-rotation via small max_bytes
            ledger = tdir / "audit.jsonl"
            for i in range(4):
                worker.append_ledger_entry(ledger, {"kind": "test", "i": i}, root=ROOT)
            self.assertTrue(worker.verify_ledger_chain(ledger)[0])

            res = worker.run_safe_auto_cleaner(
                ROOT,
                clean_dir=scratch,
                ledger_path=ledger,
                max_age_seconds=60,
                ledger_rotate_bytes=200,
            )
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["state"], "AUTO_CLEANER_ACTIVE_CLEAN")
            self.assertIs(res["permanent_delete_owner_data"], False)
            self.assertIs(res["sacred_zones_untouched"], True)
            self.assertEqual(res["swept_temp_files"], 2)
            self.assertEqual(res["swept_cache_dirs"], 1)
            self.assertFalse(old_tmp.exists())
            self.assertFalse(old_pyc.exists())
            self.assertFalse(old_pyc_dir.exists())
            # Protected & sacred-named files MUST remain intact
            self.assertTrue(keep_json.exists())
            self.assertTrue(keep_pem.exists())
            self.assertTrue(keep_sacred.exists())
            # Ledger rotated safely into sibling ledger_archive/ AND new ledger chain is valid
            self.assertTrue(res["ledger_rotated"])
            self.assertIsNotNone(res["archived_ledger_name"])
            archived_file = ledger.parent / "ledger_archive" / str(res["archived_ledger_name"])
            self.assertTrue(archived_file.is_file())
            self.assertTrue(worker.verify_ledger_chain(archived_file)[0])
            self.assertTrue(worker.verify_ledger_chain(ledger)[0])

            # Tampered ledger MUST halt auto-cleaner (never overwrite tamper evidence)
            ledger.write_text(ledger.read_text(encoding="utf-8") + '{"tampered":true}\n', encoding="utf-8")
            bad_rot = worker.run_safe_auto_cleaner(ROOT, ledger_path=ledger, ledger_rotate_bytes=10)
            self.assertFalse(bad_rot["ok"])
            self.assertIn("auto_cleaner_halted_ledger_tamper", bad_rot["failures"])

            # Sacred zone & inside-repo paths MUST be refused by _validate_safe_clean_dir
            for bad_path in (
                ROOT / "tmp_inside_repo",
                tdir / "My-Vault-01",
                tdir / "trading_data",
                tdir / "personal_vault",
                Path.home(),
            ):
                bad_res = worker.run_safe_auto_cleaner(ROOT, clean_dir=bad_path)
                self.assertFalse(bad_res["ok"], f"Expected refusal for {bad_path}")
                self.assertEqual(bad_res["state"], "AUTO_CLEANER_BLOCKED_UNSAFE_PATH")

    def test_ledger_rotation_refuses_symlink_archive_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            runtime = base / "runtime"
            runtime.mkdir()
            elsewhere = base / "elsewhere"
            elsewhere.mkdir()
            ledger = runtime / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "synthetic", "publish_authorized": False}, root=ROOT)
            archive_link = runtime / "ledger_archive"
            try:
                archive_link.symlink_to(elsewhere, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("directory symlinks are unavailable on this platform")

            before = ledger.read_bytes()
            with self.assertRaises(worker.LedgerIntegrityError):
                worker.rotate_ledger_if_needed(ledger, root=ROOT, max_bytes=1)

            self.assertEqual(ledger.read_bytes(), before)
            self.assertEqual(list(elsewhere.iterdir()), [])
            self.assertTrue(archive_link.is_symlink())

    def test_v11_auto_self_defense_code_tamper_http_hardening_and_owner_loyalty(self) -> None:
        import socket
        import urllib.error
        import urllib.request

        # 1) Normal evaluate_once passes self-defense & locks single-owner loyalty
        rep = worker.evaluate_once(ROOT)
        self.assertEqual(rep["schema_version"], 11)
        self.assertEqual(rep["single_owner_loyalty"], worker.SINGLE_OWNER_LOYALTY_MODE)
        sd = rep["security_posture"]["self_defense"]
        self.assertTrue(sd["ok"], sd)
        self.assertEqual(sd["state"], "SELF_DEFENSE_ARMED_GREEN")
        self.assertTrue(sd["code_integrity_verified"])
        self.assertTrue(sd["ledger_chain_verified"])
        self.assertTrue(sd["http_read_only_hardened"])
        self.assertIn("cleaner=clean", worker.format_summary_line(rep))
        self.assertIn("defense=green", worker.format_summary_line(rep))

        # 2) Worker code SHA-256 tamper MUST fail closed immediately
        tampered_sd = worker.probe_self_defense_posture(ROOT, expected_worker_sha256="0" * 64)
        self.assertFalse(tampered_sd["ok"])
        self.assertEqual(tampered_sd["state"], "SELF_DEFENSE_TAMPER_HALTED")
        self.assertIn("worker_code_tamper_detected", tampered_sd["failures"])

        # 3) Unauthorized env override hook MUST fail closed
        hijack_sd = worker.probe_self_defense_posture(ROOT, env={"AUTO_PUBLISH": "true"})
        self.assertFalse(hijack_sd["ok"])
        self.assertIn("self_defense_unauthorized_hook:AUTO_PUBLISH", hijack_sd["failures"])

        # 4) HTTP server enforces security headers, read-only 405 on POST, path guard, and /defense
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            free_port = sock.getsockname()[1]
        state_ref = {
            "ok": True,
            "cycle": 3,
            "auto_cleaner_ok": True,
            "auto_cleaner_state": "AUTO_CLEANER_ACTIVE_CLEAN",
            "self_defense_ok": True,
            "self_defense_state": "SELF_DEFENSE_ARMED_GREEN",
            "code_integrity_verified": True,
            "ledger_chain_verified": True,
            "owner_signature_bound": True,
            "khattri_gate": "KHATTRI_GATE_ESCORT_CLEARED",
        }
        server = worker._start_health_server("127.0.0.1", free_port, state_ref, worker.Lock())
        try:
            self.assertTrue(getattr(server, "_khattri_thread").is_alive())
            with urllib.request.urlopen(f"http://127.0.0.1:{free_port}/defense", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(resp.headers.get("Referrer-Policy"), "no-referrer")
                self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                self.assertIn("default-src 'self'", resp.headers.get("Content-Security-Policy", ""))
                def_data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(def_data["schema_version"], 11)
            self.assertEqual(def_data["single_owner_loyalty"], worker.SINGLE_OWNER_LOYALTY_MODE)
            self.assertTrue(def_data["self_defense_ok"])
            self.assertTrue(def_data["http_read_only_hardened"])
            self.assertIs(def_data["permanent_delete_owner_data"], False)
            self.assertIs(def_data["publish_authorized"], False)

            # POST must be rejected with 405 Method Not Allowed
            req_post = urllib.request.Request(
                f"http://127.0.0.1:{free_port}/inspector",
                data=b"{}",
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx_post:
                urllib.request.urlopen(req_post, timeout=5)
            self.assertEqual(ctx_post.exception.code, 405)

            # Oversized or traversal path must return 404
            with self.assertRaises(urllib.error.HTTPError) as ctx_trav:
                urllib.request.urlopen(f"http://127.0.0.1:{free_port}/../secret", timeout=5)
            self.assertEqual(ctx_trav.exception.code, 404)
        finally:
            server.shutdown()
            server.server_close()

    def test_v11_auto_heal_transient_recovery_and_atomic_heartbeat(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            hb = tdir / "heartbeat.json"
            scratch = tdir / "scratch"
            scratch.mkdir()

            # 1) Atomic heartbeat refuses inside-repo path
            with self.assertRaises(ValueError):
                worker.write_atomic_heartbeat(ROOT / "bad-heartbeat.json", {"ok": True}, root=ROOT)

            # 2) Transient non-security OSError in continuous loop heals automatically on next cycle
            real_eval = worker.evaluate_once
            calls = {"n": 0}

            def flaky_eval(*args, **kwargs):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise OSError("transient_io_hiccup")
                return real_eval(*args, **kwargs)

            with mock.patch.object(worker, "evaluate_once", side_effect=flaky_eval), mock.patch.object(
                worker.time, "sleep", return_value=None
            ):
                rc = worker.main(
                    [
                        "--root",
                        str(ROOT),
                        "--interval",
                        "60",
                        "--max-cycles",
                        "2",
                        "--summary-only",
                        "--clean-dir",
                        str(scratch),
                        "--heartbeat-path",
                        str(hb),
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertEqual(calls["n"], 2)
            self.assertTrue(hb.is_file())
            hb_doc = json.loads(hb.read_text(encoding="utf-8"))
            self.assertEqual(hb_doc["schema_version"], 11)
            self.assertTrue(hb_doc["ok"])
            self.assertEqual(hb_doc["auto_heal_recovered_errors"], 1)
            self.assertEqual(hb_doc["single_owner_loyalty"], worker.SINGLE_OWNER_LOYALTY_MODE)
            self.assertIs(hb_doc["publish_authorized"], False)

            # 3) LedgerIntegrityError is NEVER bypassed by Auto-Heal (immediate exit code 2)
            with mock.patch.object(
                worker, "evaluate_once", side_effect=worker.LedgerIntegrityError("tamper")
            ):
                rc_tamper = worker.main(["--root", str(ROOT), "--interval", "60", "--max-cycles", "2"])
            self.assertEqual(rc_tamper, 2)

class CH1PublishConsentScopePhase1Tests(unittest.TestCase):
    """PHASE 1: the Ed25519 gate proves identity; this decides reach. Default-deny."""

    @staticmethod
    def _slot():
        schedule = json.loads((ROOT / "config" / "ch1-youtube-launch-schedule.json").read_text(encoding="utf-8"))
        return schedule["slots"][0]

    def _scope(self, **over):
        slot = self._slot()
        now = datetime.now(timezone.utc)
        doc = {
            "authorization_id": "AUTH-TEST-0001",
            "owner_id": "KHATTRI",
            "channel_id": "UCuy4vdFV3fHUmbhXCKmSHtg",
            "slot_ids": [slot["slot_id"]],
            "not_before_utc": (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "expires_at_utc": (now + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "max_uploads": 1,
            "per_slot_sha256": {slot["slot_id"]: slot["sha256"]},
            "per_slot_thumbnail_sha256": {slot["slot_id"]: slot["v3_thumbnail"]["sha256"]},
            "trading_finance_access": False,
            "delete_authorized": False,
            "wipe_authorized": False,
            "cross_pillar_assets": False,
        }
        doc.update(over)
        return doc

    def test_absent_attestation_never_grants_reach(self):
        report = worker.evaluate_publish_consent_scope(None)
        self.assertIs(report["may_publish"], False)
        self.assertIs(report["upload_executed"], False)
        self.assertIs(report["delete_capable"], False)
        self.assertIs(report["network_call_executed"], False)

    def test_plain_owner_attestation_grants_no_publish_reach(self):
        # The current unconfigured state: identity proof with no slot scope.
        report = worker.evaluate_publish_consent_scope(
            {
                "owner_id": "KHATTRI",
                "publish_authorized": False,
                "auto_upload_enabled": False,
                "trading_finance_access": False,
                "allowed_channels": ["CH1", "CH2"],
            },
            slot_id=self._slot()["slot_id"],
        )
        self.assertIs(report["may_publish"], False)
        self.assertEqual(report["state"], "CONSENT_SCOPE_ABSENT_NO_PUBLISH_REACH")

    def test_correctly_scoped_authorization_is_accepted_in_dry_run(self):
        slot_id = self._slot()["slot_id"]
        report = worker.evaluate_publish_consent_scope(self._scope(), slot_id=slot_id)
        self.assertIs(report["may_publish"], True, report)
        self.assertEqual(report["state"], "CONSENT_SCOPE_VERIFIED_DRY_RUN")
        self.assertIs(report["upload_executed"], False)
        self.assertIs(report["delete_capable"], False)

    def test_expired_or_future_window_grants_nothing(self):
        slot_id = self._slot()["slot_id"]
        past = datetime.now(timezone.utc) - timedelta(days=30)
        expired = self._scope(
            not_before_utc=(past - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            expires_at_utc=(past - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        self.assertIs(worker.evaluate_publish_consent_scope(expired, slot_id=slot_id)["may_publish"], False)

        future = datetime.now(timezone.utc) + timedelta(days=30)
        not_yet = self._scope(
            not_before_utc=future.strftime("%Y-%m-%dT%H:%M:%SZ"),
            expires_at_utc=(future + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        self.assertIs(worker.evaluate_publish_consent_scope(not_yet, slot_id=slot_id)["may_publish"], False)

    def test_other_slot_or_wrong_hash_grants_nothing(self):
        slot_id = self._slot()["slot_id"]
        other = self._scope(slot_ids=["S99_ZZ"])
        report = worker.evaluate_publish_consent_scope(other, slot_id=slot_id)
        self.assertIs(report["may_publish"], False)
        self.assertIn("consent_slot_not_authorized", report["failures"])

        wrong_hash = self._scope(per_slot_sha256={slot_id: "0" * 64})
        report = worker.evaluate_publish_consent_scope(wrong_hash, slot_id=slot_id)
        self.assertIs(report["may_publish"], False)
        self.assertIn("consent_video_hash_differs_from_locked_schedule", report["failures"])

    def test_trading_delete_wipe_or_cross_pillar_claims_are_fatal(self):
        slot_id = self._slot()["slot_id"]
        for key in ("trading_finance_access", "delete_authorized", "wipe_authorized", "cross_pillar_assets"):
            report = worker.evaluate_publish_consent_scope(self._scope(**{key: True}), slot_id=slot_id)
            self.assertIs(report["may_publish"], False, key)


class CloudPublisherReadinessTests(unittest.TestCase):
    """The publisher structure must exist, stay isolated, and never upload.

    Every test here writes or observes a real condition. The point of the module
    is that a plan can be computed while the action remains impossible, so the
    assertions are about refusal, not about intent.
    """

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.asset = Path(self.tmp) / "master.mp4"
        self.asset.write_bytes(b"master-bytes" * 128)
        import hashlib
        self.digest = hashlib.sha256(self.asset.read_bytes()).hexdigest()
        self.ch1_env = {"YT_CREDENTIALS": "c", "YT_TOKENS_MAIN": "t",
                        "EXPECTED_CHANNEL_ID": "ch"}
        self.slot = {
            "slot_id": "S01_A",
            "primary_title": "The Quiet No | Why Over-Explaining Weakens Your Boundary",
            "backup_title": "The Quiet No | Stop Explaining Your No",
            "sha256": self.digest,
            "asset_path": str(self.asset),
            "language": "en-US",
            "dubbing": False,
            # The planner now requires an absolute/future publish moment; an
            # HH:MM clock alone cannot prove that the slot is not stale.
            "publish_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        }

    def tearDown(self) -> None:
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_four_pillars_share_no_credential_or_scope(self):
        report = worker.publisher_isolation_report()
        self.assertTrue(report["ok"], report["overlaps"])
        self.assertEqual(report["overlaps"], [])
        self.assertEqual(tuple(report["pillars"]),
                         ("CH1", "CH2", "INSTAGRAM", "FACEBOOK"))

    def test_no_pillar_requests_a_destructive_scope(self):
        for pillar in worker.PUBLISHER_PILLARS:
            with self.subTest(pillar=pillar):
                self.assertEqual(worker.publisher_scope_audit(pillar), [])
        for pillar, scopes in worker.PUBLISHER_SCOPES.items():
            for scope in scopes:
                self.assertNotIn("delete", scope.lower(), pillar)

    def test_credential_names_are_reported_without_reading_values(self):
        class NamesOnly(dict):
            def _refuse_read(self, *args, **kwargs):
                raise AssertionError("credential value was accessed")

            __getitem__ = get = values = items = _refuse_read

        report = worker.publisher_credential_readiness("CH1", env={})
        self.assertFalse(report["ready"])
        self.assertEqual(sorted(report["missing"]),
                         sorted(worker.PUBLISHER_REQUIRED_CREDENTIALS["CH1"]))
        names = worker.publisher_credential_readiness("CH1", env=NamesOnly(self.ch1_env))
        self.assertIs(names["environment_names_complete"], True)
        self.assertIs(names["values_read"], False)
        self.assertIs(names["account_binding_verified"], False)
        self.assertIs(names["ready"], False)

    def test_ch2_cannot_reuse_ch1_client_and_instagram_cannot_use_facebook_auth(self):
        youtube = worker.publisher_credential_readiness("CH2", env={
            **self.ch1_env, "YT_TOKENS_CH2": "fixture", "EXPECTED_CHANNEL_ID_CH2": "fixture",
        })
        self.assertIn("YT_CREDENTIALS_CH2", youtube["missing"])
        self.assertIs(youtube["environment_names_complete"], False)
        instagram = worker.publisher_credential_readiness("INSTAGRAM", env={
            key: "fixture" for key in worker.PUBLISHER_REQUIRED_CREDENTIALS["FACEBOOK"]
        })
        self.assertIs(instagram["environment_names_complete"], False)
        self.assertIs(instagram["ready"], False)

    def test_managed_vault_targets_stay_unverified_even_with_all_input_names(self):
        env = {name: "fixture" for pillar in ("CH2", "INSTAGRAM", "FACEBOOK")
               for name in worker.PUBLISHER_REQUIRED_CREDENTIALS[pillar]}
        readiness = worker.publisher_readiness_report(env=env)
        for pillar, scope in (("CH2", "publisher/ch2"), ("INSTAGRAM", "publisher/instagram"),
                              ("FACEBOOK", "publisher/facebook")):
            with self.subTest(pillar=pillar):
                entry = readiness["pillars"][pillar]
                self.assertIs(entry["environment_names_complete"], True)
                self.assertEqual(entry["required_vault_namespace"], scope)
                self.assertIs(entry["vault_binding_verified"], False)
                self.assertIs(entry["account_binding_verified"], False)
                self.assertIsNone(entry["credentials_present"])
                claimed = dict(self.slot, pillar=pillar, publish_authorized=True,
                               vault_binding_verified=True, owner_offline_publish_authorized=True)
                plan = worker.plan_publish(pillar, claimed, env=env)
                self.assertIn("pillar-specific managed vault binding not verified", plan["refusals"])
                self.assertIs(plan["credentials_ready"], False)
                self.assertIs(plan["owner_offline_publish_authorized"], False)
                self.assertIs(plan["publish_authorized"], False)
                self.assertIs(plan["network_attempted"], False)
        self.assertIs(readiness["ready_to_publish"], False)
        self.assertIs(readiness["owner_offline_publish_authorized"], False)

    def test_declared_credential_name_collision_is_not_reported_as_isolated(self):
        from unittest import mock

        with mock.patch.dict(worker.PUBLISHER_REQUIRED_CREDENTIALS,
                             CH2=tuple(key.lower() for key in worker.PUBLISHER_REQUIRED_CREDENTIALS["CH1"])):
            report = worker.publisher_isolation_report()
            self.assertIn("declared pillar isolation check failed",
                          worker.plan_publish("CH1", self.slot, env=self.ch1_env)["refusals"])
        self.assertFalse(report["ok"])
        self.assertFalse(report["isolated_credentials"])
        self.assertTrue(report["overlaps"])

    def test_managed_vault_namespaces_cannot_be_shared(self):
        from unittest import mock

        for pillar, colliding in (("INSTAGRAM", "PUBLISHER/CH2"), ("FACEBOOK", "PUBLISHER/INSTAGRAM")):
            with self.subTest(pillar=pillar), mock.patch.dict(worker.PUBLISHER_VAULT_NAMESPACES, {pillar: colliding}):
                report = worker.publisher_readiness_report(env={})
                self.assertIs(report["ok"], False)
                self.assertIs(report["isolation"]["isolated_vault_namespaces"], False)
                self.assertIs(report["isolation"]["live_bindings_verified"], False)

    def test_missing_or_invalid_required_vault_namespace_is_not_green(self):
        from unittest import mock

        for pillar in ("CH2", "INSTAGRAM", "FACEBOOK"):
            with self.subTest(pillar=pillar), mock.patch.dict(worker.PUBLISHER_VAULT_NAMESPACES):
                del worker.PUBLISHER_VAULT_NAMESPACES[pillar]
                invalid = worker.publisher_readiness_report(env={})
                self.assertIs(invalid["ok"], False)
                self.assertEqual(invalid["isolation"]["invalid_vault_namespaces"], [pillar])
                worker.PUBLISHER_VAULT_NAMESPACES[pillar] = ""
                invalid = worker.publisher_readiness_report(env={})
                self.assertIs(invalid["ok"], False)
                self.assertIn(pillar, invalid["isolation"]["invalid_vault_namespaces"])
                self.assertIs(invalid["publish_authorized"], False)

    def test_standalone_publisher_readiness_cli_never_enters_runtime(self):
        from unittest import mock

        denied = AssertionError("readiness must not enter monitor/trading")
        with (mock.patch.object(worker, "should_honor_halt_at_boot", side_effect=denied),
              mock.patch.object(worker, "read_trading_paper_status", side_effect=denied),
              mock.patch.object(worker, "_start_health_server", side_effect=denied),
              mock.patch.object(worker, "supervise_sidecars", side_effect=denied),
              mock.patch("builtins.print") as output):
            self.assertEqual(worker.main(["--publisher-readiness"]), 0)
            report = json.loads(output.call_args.args[0])
            self.assertIs(report["runtime_started"], False)
            self.assertIs(report["network_used"], False)
            self.assertIs(report["ready_to_publish"], False)
            self.assertEqual(worker.main(["--publisher-readiness", "--once"]), 2)
            self.assertIn("standalone_mode_required", output.call_args.args[0])

    def test_no_platform_flags_are_claimed_on_when_input_names_are_present(self):
        flags = ("publish_authorized", "auto_upload_enabled", "scheduler_active",
                 "owner_offline_publish_authorized")
        names = dict.fromkeys(key for keys in worker.PUBLISHER_REQUIRED_CREDENTIALS.values() for key in keys)
        ready = worker.publisher_readiness_report(env=names)
        absent = worker.publisher_readiness_report(env={})
        for pillar in worker.PUBLISHER_PILLARS:
            with self.subTest(pillar=pillar):
                present = ready["pillars"][pillar]
                self.assertIs(present["environment_names_complete"], True)
                self.assertIsNone(present["credentials_present"])
                self.assertEqual(present["missing_environment_names"], [])
                self.assertTrue(all(present[flag] is False for flag in flags))
                empty = absent["pillars"][pillar]
                self.assertEqual(empty["missing_environment_names"], list(worker.PUBLISHER_REQUIRED_CREDENTIALS[pillar]))
                self.assertIsNone(empty["credentials_present"])
                self.assertTrue(all(empty[flag] is False for flag in flags))

    def test_plausible_but_wrong_namespace_is_refused_and_not_echoed(self):
        from unittest import mock

        misplaced = "publisher/unrelated-qa-label"
        for pillar in ("CH2", "INSTAGRAM", "FACEBOOK"):
            with self.subTest(pillar=pillar), mock.patch.dict(worker.PUBLISHER_VAULT_NAMESPACES, {pillar: misplaced}):
                report = worker.publisher_readiness_report(env={})
                self.assertIs(report["ok"], False)
                self.assertEqual(report["isolation"]["invalid_vault_namespaces"], [pillar])
                self.assertEqual(report["pillars"][pillar]["required_vault_namespace"],
                                 f"publisher/{pillar.lower()}")
                self.assertNotIn(misplaced, json.dumps(report))
                self.assertIs(report["publish_authorized"], False)

    def test_matching_digest_and_complete_input_names_never_authorize_upload(self):
        for pillar in worker.PUBLISHER_PILLARS:
            with self.subTest(pillar=pillar):
                # Empty values still count as names, never as working credentials.
                env = dict.fromkeys(worker.PUBLISHER_REQUIRED_CREDENTIALS[pillar], "")
                slot = dict(self.slot, pillar=pillar, publish_authorized=True)
                plan = worker.plan_publish(pillar, slot, env=env)
                self.assertIs(plan["environment_names_complete"], True)
                self.assertIn("provider account binding not verified", plan["refusals"])
                for field in ("credentials_ready", "executable", "performed", "publish_authorized",
                              "owner_offline_publish_authorized", "network_attempted", "deletion_performed"):
                    self.assertIs(plan[field], False, field)
                self.assertEqual(plan["computed_sha256"], self.digest)

    def test_a_missing_backup_title_is_refused(self):
        slot = {k: v for k, v in self.slot.items() if k != "backup_title"}
        plan = worker.plan_publish("CH1", slot, env=self.ch1_env)
        self.assertTrue([r for r in plan["refusals"] if "backup title" in r])

    def test_a_digest_mismatch_is_refused(self):
        plan = worker.plan_publish("CH1", dict(self.slot, sha256="a" * 64),
                                   env=self.ch1_env)
        self.assertTrue([r for r in plan["refusals"] if "digest" in r])

    def test_an_asset_inside_the_git_tree_is_refused(self):
        plan = worker.plan_publish(
            "CH1", dict(self.slot, asset_path=str(ROOT / "config/integrations.json")),
            env=self.ch1_env)
        self.assertTrue([r for r in plan["refusals"] if "Git tree" in r])

    def test_a_missing_asset_file_is_refused(self):
        plan = worker.plan_publish(
            "CH1", dict(self.slot, asset_path=str(Path(self.tmp) / "absent.mp4")),
            env=self.ch1_env)
        self.assertTrue([r for r in plan["refusals"] if "not present" in r])

    def test_private_key_material_is_never_accepted_as_an_asset(self):
        key = Path(self.tmp) / "owner.pem"
        key.write_bytes(b"secret")
        plan = worker.plan_publish("CH1", dict(self.slot, asset_path=str(key)),
                                   env=self.ch1_env)
        self.assertTrue([r for r in plan["refusals"] if "RULE 10" in r])

    def test_missing_credentials_are_named_in_the_refusal(self):
        plan = worker.plan_publish("CH1", self.slot, env={})
        joined = " ".join(plan["refusals"])
        for name in worker.PUBLISHER_REQUIRED_CREDENTIALS["CH1"]:
            self.assertIn(name, joined)

    def test_ch1_language_and_dubbing_locks_hold(self):
        hindi = worker.plan_publish("CH1", dict(self.slot, language="hi-IN"),
                                    env=self.ch1_env)
        self.assertTrue([r for r in hindi["refusals"] if "RULE 11" in r])
        dubbed = worker.plan_publish("CH1", dict(self.slot, dubbing=True),
                                     env=self.ch1_env)
        self.assertTrue([r for r in dubbed["refusals"] if "RULE 11" in r])

    def test_trading_cannot_be_planned_at_all(self):
        with self.assertRaises(worker.PublisherRefused):
            worker.plan_publish("TRADING", self.slot, env=self.ch1_env)
        with self.assertRaises(worker.PublisherRefused):
            worker.publisher_ledger_path(ROOT, "TRADING")

    def test_each_pillar_gets_its_own_ledger(self):
        paths = {p: worker.publisher_ledger_path(ROOT, p)
                 for p in worker.PUBLISHER_PILLARS}
        self.assertEqual(len(set(paths.values())), 4)
        for pillar, path in paths.items():
            self.assertIn(pillar.lower(), path.name)

    def test_the_readiness_report_never_claims_a_deployment(self):
        env = {name: "fixture" for keys in worker.PUBLISHER_REQUIRED_CREDENTIALS.values() for name in keys}
        report = worker.publisher_readiness_report(env=env)
        self.assertIs(report["ok"], True)  # Declared structure, not live readiness.
        self.assertIs(report["ready_to_publish"], False)
        self.assertIs(report["cloud_deployed"], False)
        self.assertIs(report["publish_authorized"], False)
        self.assertIs(report["network_used"], False)
        self.assertIs(report["upload_performed"], False)
        self.assertEqual(report["state"], "STRUCTURE_BUILT_DRY_RUN_ONLY_NOT_DEPLOYED")
        for pillar, entry in report["pillars"].items():
            self.assertIs(entry["live_deployed"], False, pillar)
            self.assertIs(entry["publish_authorized"], False, pillar)
            self.assertIs(entry["structure_built"], True, pillar)
            self.assertIs(entry["environment_names_complete"], True, pillar)
            self.assertIs(entry["account_binding_verified"], False, pillar)
            self.assertIsNone(entry["credentials_present"], pillar)

    def test_the_module_contains_no_upload_call(self):
        """A structure-only module must not import a client that could upload.

        Only executable lines are inspected. The module's own prose explains that
        it contains no upload client, and a naive scan over comments would flag
        the explanation instead of the code.
        """
        import io as _io
        import tokenize
        source = WORKER_SCRIPT.read_text(encoding="utf-8")
        code_lines: list[str] = []
        for token in tokenize.generate_tokens(_io.StringIO(source).readline):
            if token.type in (tokenize.COMMENT, tokenize.STRING):
                continue
            if token.type == tokenize.NAME or token.type == tokenize.OP:
                code_lines.append(f"{token.string}")
        code = "\n".join(code_lines)
        for forbidden in ("googleapiclient", "google", "oauth2", "requests",
                          "urlopen", "HTTPConnection", "httpx", "aiohttp"):
            self.assertNotIn(forbidden, code, f"publisher module references {forbidden}")
        # No import statement may name a network client.
        import re as _re
        imports = _re.findall(r"^\s*(?:import|from)\s+([\w.]+)", source, _re.M)
        for module in imports:
            self.assertNotIn(module.split(".")[0],
                             {"googleapiclient", "requests", "httpx", "aiohttp"},
                             module)


class AutoCleanerScopeTests(unittest.TestCase):
    """RULE 36: /tmp and scratch only. Never main, never a locked vault.

    The cleaner already refused repo paths and sacred names. These tests pin the
    extra guarantee added on Owner order: a scratch directory whose path NAMES a
    protected branch, a locked vault or an archived kit is refused even though it
    sits inside /tmp and would otherwise look disposable.
    """

    def setUp(self) -> None:
        import tempfile as _tf
        self.tmp = Path(_tf.mkdtemp())

    def tearDown(self) -> None:
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_plain_scratch_dir_is_accepted(self):
        scratch = self.tmp / "scratch-work"
        scratch.mkdir()
        checked = worker._validate_safe_clean_dir(scratch, ROOT)
        self.assertEqual(checked, scratch)

    def test_nested_protected_directory_is_never_swept(self):
        import time

        scratch = self.tmp / "scratch-work"
        nested = scratch / "trading" / "cache"
        nested.mkdir(parents=True)
        protected = nested / "stale.tmp"
        protected.write_text("preserve", encoding="utf-8")
        old = time.time() - 86400
        os.utime(protected, (old, old))

        report = worker.run_safe_auto_cleaner(ROOT, clean_dir=scratch, max_age_seconds=0)
        self.assertTrue(report["ok"], report)
        self.assertTrue(protected.exists())
        self.assertEqual(protected.read_text(encoding="utf-8"), "preserve")
        self.assertGreaterEqual(report["preserved_files"], 1)

    def test_a_path_inside_the_repo_is_refused(self):
        with self.assertRaises(ValueError):
            worker._validate_safe_clean_dir(ROOT / "tmp", ROOT)

    def test_filesystem_root_and_home_are_refused(self):
        with self.assertRaises(ValueError):
            worker._validate_safe_clean_dir(Path("/"), ROOT)
        with self.assertRaises(ValueError):
            worker._validate_safe_clean_dir(Path.home(), ROOT)

    def test_sacred_name_tokens_are_refused(self):
        for name in ("trading", "finance", "credentials", "cryptomator",
                     "personal_vault", "do not touch"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    worker._validate_safe_clean_dir(self.tmp / name, ROOT)

    def test_protected_branch_and_vault_names_are_refused_even_in_tmp(self):
        """Owner order: the cleaner may never touch main or a locked file."""
        for name in ("refs/heads/main", "locked-vault", "protected", "archived-v10"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    worker._validate_safe_clean_dir(self.tmp / name, ROOT)

    def test_the_cleaner_never_returns_a_path_it_did_not_validate(self):
        """An accepted dir is returned only after every token check passed."""
        ok = self.tmp / "scratch-ok"
        ok.mkdir()
        self.assertEqual(worker._validate_safe_clean_dir(ok, ROOT), ok)
        # A refused dir raises rather than returning a usable path.
        for bad in ("trading", "refs/heads/main", "locked-vault"):
            with self.assertRaises(ValueError, msg=bad):
                worker._validate_safe_clean_dir(self.tmp / bad, ROOT)


class PublisherPillarBindingTests(unittest.TestCase):
    """RULE 15 / RULE 11 hardening: a plan cannot borrow another pillar's slot.

    Without these guards a CH1 master could be handed to the CH2 planner and
    queued under the Toonbaazi channel -- the exact cross-pillar reuse the air
    gap forbids -- and a stale slot could fire behind the Owner's back.
    """

    def setUp(self) -> None:
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="publisher-binding-")
        self.asset = Path(self.tmp) / "master.mp4"
        self.asset.write_bytes(b"master bytes")
        self.digest = worker._sha256_path(self.asset)
        self.env = {"YT_CREDENTIALS": "c", "YT_TOKENS_MAIN": "t",
                    "EXPECTED_CHANNEL_ID": "ch"}
        self.slot = {
            "slot_id": "S01_A",
            "primary_title": "The Quiet No",
            "backup_title": "Stop Explaining Your No",
            "sha256": self.digest,
            "asset_path": str(self.asset),
            "language": "en-US",
            "dubbing": False,
        }

    def tearDown(self) -> None:
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_slot_declaring_another_pillar_is_refused(self):
        plan = worker.plan_publish(
            "CH2", dict(self.slot, pillar="CH1"), env=self.env)
        joined = " ".join(plan["refusals"])
        self.assertIn("RULE 15", joined)
        self.assertIn("CH1", joined)

    def test_a_slot_declaring_its_own_pillar_is_accepted(self):
        plan = worker.plan_publish("CH1", dict(self.slot, pillar="CH1"), env=self.env)
        self.assertFalse([r for r in plan["refusals"] if "RULE 15" in r])

    def test_instagram_and_facebook_are_english_only(self):
        for pillar in ("INSTAGRAM", "FACEBOOK"):
            with self.subTest(pillar=pillar):
                plan = worker.plan_publish(
                    pillar, dict(self.slot, pillar=pillar, language="hi-IN"), env={})
                self.assertTrue([r for r in plan["refusals"] if "RULE 11" in r])

    def test_instagram_and_facebook_refuse_dubbing(self):
        for pillar in ("INSTAGRAM", "FACEBOOK"):
            with self.subTest(pillar=pillar):
                plan = worker.plan_publish(
                    pillar, dict(self.slot, pillar=pillar, dubbing=True), env={})
                self.assertTrue([r for r in plan["refusals"] if "RULE 11" in r])

    def test_ch2_refuses_dubbing_but_may_carry_hindi(self):
        dubbed = worker.plan_publish(
            "CH2", dict(self.slot, pillar="CH2", dubbing=True), env={})
        self.assertTrue([r for r in dubbed["refusals"] if "RULE 11" in r])
        hindi = worker.plan_publish(
            "CH2", dict(self.slot, pillar="CH2", language="hi-IN"), env={})
        self.assertFalse([r for r in hindi["refusals"] if "RULE 11" in r])

    def test_a_slot_whose_time_has_passed_is_refused(self):
        plan = worker.plan_publish(
            "CH1", dict(self.slot, publish_at="2020-01-01T00:00:00Z"),
            env=self.env)
        self.assertTrue([r for r in plan["refusals"] if "past" in r])

    def test_a_future_slot_is_not_refused_for_timing(self):
        plan = worker.plan_publish(
            "CH1", dict(self.slot, publish_at="2099-01-01T00:00:00Z"),
            env=self.env)
        self.assertFalse([r for r in plan["refusals"] if "past" in r])

    def test_an_unparseable_time_is_not_treated_as_a_go(self):
        """A bad date must not silently read as 'not in the past' = approved."""
        self.assertIsNone(worker._parse_slot_datetime({"publish_at": "not-a-date"}))
        self.assertIsNone(worker._parse_slot_datetime({"publish_time_iso": "??"}))
        malformed = worker.plan_publish(
            "CH1", dict(self.slot, publish_at="not-a-date"), env=self.env)
        self.assertTrue(any("missing or unparseable" in r for r in malformed["refusals"]))
        missing = worker.plan_publish("CH1", self.slot, env=self.env)
        self.assertTrue(any("missing or unparseable" in r for r in missing["refusals"]))
        # The schedule's own shape resolves correctly.
        resolved = worker._parse_slot_datetime(
            {"publish_date": "2026-12-01", "publish_time_utc": "15:00"})
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.hour, 15)

    def test_slot_time_requires_an_offset_and_any_representations_agree(self):
        for value in ("2099-01-01", "2099-01-01T15:00", "2099-01-01T15:00-00:00",
                      "2099-01-01T15:00+05:60"):
            with self.subTest(value=value):
                self.assertIsNone(worker._parse_slot_datetime({"publish_at": value}))
                plan = worker.plan_publish("CH1", dict(self.slot, publish_at=value), env=self.env)
                self.assertTrue(any("missing or unparseable" in r for r in plan["refusals"]))
                self.assertIs(plan["publish_authorized"], False)
        slot = {"publish_at": "2099-01-01T20:30+05:30", "publish_time_iso": "2099-01-01T15:00Z",
                "publish_date": "2099-01-01", "publish_time_utc": "15:00"}
        self.assertEqual(worker._parse_slot_datetime(slot), datetime(2099, 1, 1, 15, tzinfo=timezone.utc))
        self.assertIsNone(worker._parse_slot_datetime(dict(slot, publish_time_utc="15:01")))
        self.assertIsNone(worker._parse_slot_datetime(dict(slot, publish_time_iso="2099-01-01T15:01Z")))

    def test_hardening_changed_no_safety_flag_in_the_plan(self):
        plan = worker.plan_publish(
            "CH1", dict(self.slot, pillar="CH1"), env=self.env)
        self.assertIs(plan["executable"], False)
        self.assertIs(plan["performed"], False)
        self.assertIs(plan["publish_authorized"], False)
        self.assertIs(plan["network_attempted"], False)
        self.assertIs(plan["deletion_performed"], False)


class KitDeploymentWorkerRegressionTests(unittest.TestCase):
    """Pin fail-closed behavior in the launcher-selected kit worker copy."""

    @classmethod
    def setUpClass(cls) -> None:
        import importlib.util
        target = ROOT / "kit-source-v11.23/app/deployment/ch1_ch2_worker/worker.py"
        spec = importlib.util.spec_from_file_location("_kit_deployment_worker_regression", target)
        if spec is None or spec.loader is None:
            raise RuntimeError("kit deployment worker cannot be imported")
        cls.kit_worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.kit_worker)

    def test_kit_launcher_preserves_explicit_phone_lan_bind_request(self):
        # PR #182 merged this bind for same-Wi-Fi phone access. The foreground
        # supervisor now builds the real argv. This isn't firewall exposure proof.
        import importlib.util

        kit = KIT_APP_SOURCE.parent
        launcher = (kit / "1-START-LIVE-24X7-CORE-V11.cmd").read_text(encoding="utf-8")
        self.assertIn('core_supervisor.py" --watch', launcher)
        spec = importlib.util.spec_from_file_location("_kit_start_argv", KIT_APP_SOURCE / "scripts/core_supervisor.py")
        supervisor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(supervisor)
        argv = supervisor._worker_argv(kit, kit / "runtime", supervisor.WORKER_RELS[0])
        self.assertEqual(argv[argv.index("--health-host") + 1], "0.0.0.0")
        self.assertEqual(argv[argv.index("--health-port") + 1], "8090")

    def test_kit_queue_failure_is_degraded_not_raised(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "kit"
            root.mkdir()
            receipt = self.kit_worker.safe_queue_advance_plan(root=root)
        self.assertEqual(receipt["state"], "QUEUE_PLAN_UNAVAILABLE")
        self.assertIs(receipt["publish_authorized"], False)

    def test_kit_cleaner_preserves_nested_protected_disposable_file(self):
        import time
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "kit"
            root.mkdir()
            protected = base / "scratch" / "trading" / "cache" / "stale.tmp"
            protected.parent.mkdir(parents=True)
            protected.write_text("keep", encoding="utf-8")
            old = time.time() - 86400
            os.utime(protected, (old, old))
            report = self.kit_worker.run_safe_auto_cleaner(
                root, clean_dir=protected.parents[2], max_age_seconds=0,
            )
            self.assertTrue(protected.exists())
            self.assertGreaterEqual(report["preserved_files"], 1)

    def test_kit_health_api_exposes_degraded_queue_state(self):
        import socket
        import threading
        import urllib.request

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        state = {"ok": True, "ch1_queue_state": "QUEUE_PLAN_UNAVAILABLE"}
        server = self.kit_worker._start_health_server(
            "127.0.0.1", port, state, threading.Lock(),
        )
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/inspector", timeout=5,
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(payload["ch1_queue_state"], "QUEUE_PLAN_UNAVAILABLE")
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as response:
                dashboard = response.read().decode("utf-8")
            self.assertIn("d.ch1_queue_state", dashboard)
        finally:
            server.shutdown()
            server.server_close()

    def test_kit_blind_attestation_without_manifest_hash_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "kit"
            root.mkdir()
            manifest = base / "blind-manifest.json"
            manifest.write_text(json.dumps({
                "schema": "khattri-blind-laptop-manifest-v1",
                "blind_mode": True,
                "zero_file_content_read": True,
                "remote_execution_enabled": False,
                "vault_opened": False,
                "drives_checked": ["D:"],
                "important_folders": [],
            }), encoding="utf-8")
            attestation = base / "attestation.json"
            attestation.write_text("{}", encoding="utf-8")
            result = self.kit_worker.probe_kingdom_blind_inspector(
                root, manifest, {"owner_verified": True}, attestation,
            )
        self.assertFalse(result["ok"])
        self.assertIn("blind_manifest_signature_hash_missing", result["failures"])


class Rule12RenderEngineTests(unittest.TestCase):
    """RULE 12 offline render spec + queue advancer. Nothing here executes."""

    def setUp(self) -> None:
        self.slot = {
            "slot_id": "S08_X",
            "filename": "EP01-X-test.mp4",
            "sha256": "b" * 64,
            "language": "en-US",
            "dubbing": False,
        }

    def test_queue_plan_failure_returns_degraded_receipt_instead_of_raising(self):
        with tempfile.TemporaryDirectory() as tmp:
            receipt = worker.safe_queue_advance_plan(root=Path(tmp))
        self.assertEqual(receipt["state"], "QUEUE_PLAN_UNAVAILABLE")
        self.assertIsNone(receipt["next_slot_id"])
        self.assertIs(receipt["publish_authorized"], False)
        self.assertEqual(receipt["error_type"], "RenderRefused")

        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config"
            config.mkdir()
            (config / "ch1-youtube-launch-schedule.json").write_text("[]", encoding="utf-8")
            malformed = worker.safe_queue_advance_plan(root=Path(tmp))
        self.assertEqual(malformed["state"], "QUEUE_PLAN_UNAVAILABLE")
        self.assertEqual(malformed["error_type"], "AttributeError")

    def test_rule12_locks_are_the_owners_exact_values(self):
        locks = worker.RULE12_VOICE
        self.assertEqual(locks["model"], "kokoro")
        self.assertEqual(locks["voice"], "am_onyx")
        self.assertEqual(locks["speed"], 0.90)
        self.assertEqual(locks["pitch_ratio"], 0.98)
        self.assertEqual(locks["sample_rate_hz"], 44100)
        self.assertEqual(locks["loudness_lufs"], -14)
        self.assertEqual(locks["language"], "en-US")
        self.assertIs(locks["dubbing"], False)

    def test_a_conforming_slot_yields_a_spec_that_is_not_executable(self):
        spec = worker.rule12_render_spec(self.slot)
        self.assertEqual(spec["declared_sha256"], self.slot["sha256"])
        self.assertEqual(spec["loudness_target_lufs"], -14)
        self.assertIn("am_onyx", spec["kokoro_command"])
        self.assertIn("loudnorm", spec["ffmpeg_command"])
        self.assertIs(spec["executable"], False)
        self.assertIs(spec["executed"], False)
        self.assertIs(spec["network_attempted"], False)
        self.assertIs(spec["paid_api_used"], False)

    def test_a_voice_that_drifts_from_rule12_is_refused_not_corrected(self):
        for change in ({"voice": "am_adam"}, {"speed": 1.25},
                       {"pitch_ratio": 1.0}):
            with self.subTest(change=change), self.assertRaises(worker.RenderRefused):
                worker.rule12_render_spec(dict(self.slot, **change))

    def test_non_english_or_dubbed_render_is_refused(self):
        for change in ({"language": "hi-IN"}, {"dubbing": True}):
            with self.subTest(change=change), self.assertRaises(worker.RenderRefused):
                worker.rule12_render_spec(dict(self.slot, **change))

    def test_a_slot_without_a_pinnable_digest_is_refused(self):
        for bad in ("", None, "abc", "z" * 64):
            with self.subTest(bad=bad), self.assertRaises(worker.RenderRefused):
                worker.rule12_render_spec(dict(self.slot, sha256=bad))

    def test_a_non_mp4_output_is_refused(self):
        with self.assertRaises(worker.RenderRefused):
            worker.rule12_render_spec(dict(self.slot, filename="master.mov"))

    def test_readiness_reports_a_missing_tool_as_absent_never_installed(self):
        report = worker.render_readiness_report(self.slot)
        self.assertIs(report["offline_only"], True)
        self.assertIs(report["paid_api_required"], False)
        self.assertIs(report["executable"], False)
        self.assertIs(report["render_performed"], False)
        self.assertIn("ffmpeg", report["tools_present"])
        # Presence is a bool; the engine never installs or downloads anything.
        self.assertIsInstance(report["tools_present"]["ffmpeg"], bool)

    def test_the_advance_plan_never_claims_to_have_published(self):
        plan = worker.queue_advance_plan()
        self.assertIs(plan["advanced"], False)
        self.assertIs(plan["publish_authorized"], False)
        self.assertIs(plan["upload_performed"], False)
        self.assertIs(plan["delete_performed"], False)

    def test_the_plan_is_deterministic(self):
        first = worker.queue_advance_plan(today="2026-11-20")
        second = worker.queue_advance_plan(today="2026-11-20")
        self.assertEqual(json.dumps(first, sort_keys=True),
                         json.dumps(second, sort_keys=True))

    def test_only_verified_and_rights_cleared_slots_may_advance(self):
        """A digest match is not rights clearance, and a passed day is not a plan.

        This asserted 6/6 ready and S01_A first, which was the same mistake the
        module made: three slots whose state still carries RIGHTS_QC_PENDING were
        reported advanceable purely because their bytes hashed correctly.
        """
        plan = worker.queue_advance_plan(today="2026-11-20")
        ready = [r for r in plan["slots"] if r["advanceable"]]
        self.assertEqual([r["slot_id"] for r in ready],
                         ["S04_NEW", "S05_NEW", "L01_NEW"])
        self.assertEqual(plan["next_slot_id"], "S04_NEW")
        self.assertEqual(plan["slots_ready"], 3)
        # Every ready slot carries a spec, and every spec is still not executable.
        self.assertIsNotNone(plan["next_render_spec"])
        self.assertIs(plan["next_render_spec"]["executable"], False)

    def test_a_rights_pending_slot_blocks_even_with_matching_bytes(self):
        plan = worker.queue_advance_plan(today="2026-11-20")
        by_id = {r["slot_id"]: r for r in plan["slots"]}
        for slot_id in ("S01_A", "S02_B", "S03_C"):
            with self.subTest(slot=slot_id):
                self.assertFalse(by_id[slot_id]["advanceable"])
                self.assertTrue(
                    [b for b in by_id[slot_id]["blockers"] if "ready state" in b],
                    by_id[slot_id]["blockers"])

    def test_a_passed_publish_date_blocks_the_slot(self):
        """Batch-1's 18/20/22 Nov window closed; those days must not advance."""
        plan = worker.queue_advance_plan(today="2026-11-26")
        by_id = {r["slot_id"]: r for r in plan["slots"]}
        self.assertFalse(by_id["S01_A"]["advanceable"])
        self.assertTrue(
            [b for b in by_id["S01_A"]["blockers"]
             if "has already passed" in b],
            by_id["S01_A"]["blockers"])
        # S04 is 27 Nov, still ahead of the 26th, so it stays ready.
        self.assertTrue(by_id["S04_NEW"]["advanceable"])

    def test_the_calendar_can_be_pinned_for_a_deterministic_plan(self):
        first = worker.queue_advance_plan(today="2026-11-20")
        second = worker.queue_advance_plan(today="2026-11-20")
        self.assertEqual(json.dumps(first, sort_keys=True),
                         json.dumps(second, sort_keys=True))

    def test_a_slot_without_a_publish_date_does_not_advance(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "config").mkdir()
            schedule = json.loads(
                (ROOT / "config/ch1-youtube-launch-schedule.json").read_text(
                    encoding="utf-8"))
            stripped = []
            for slot in schedule["slots"]:
                copy = dict(slot)
                copy.pop("publish_date_utc", None)
                stripped.append(copy)
            (root / "config/ch1-youtube-launch-schedule.json").write_text(
                json.dumps({"slots": stripped}), encoding="utf-8")
            (root / "config/ch1-selected-assets.json").write_text(
                (ROOT / "config/ch1-selected-assets.json").read_text(
                    encoding="utf-8"), encoding="utf-8")
            plan = worker.queue_advance_plan(root=root, today="2026-11-20")
        self.assertEqual(plan["slots_ready"], 0)
        self.assertIsNone(plan["next_slot_id"])
        self.assertTrue([b for r in plan["slots"] for b in r["blockers"]
                         if "no publish date" in b])

    def test_every_master_is_cross_checked_against_a_second_record(self):
        """All six masters are now checked twice: the slot digest, and Drive.

        The block was V4-only (`CH1_V4_DRIVE_VERIFICATION_V1`) while the three
        preview masters were verified against the selected-asset lock alone. One
        download pass on 2026-11-20 covered all six, so the second record is
        recorded for every slot instead of three.
        """
        schedule = json.loads((ROOT / "config/ch1-youtube-launch-schedule.json").read_text(
            encoding="utf-8"))
        block = schedule["v4_master_drive_verification"]
        self.assertEqual(block["schema"], "CH1_MASTER_DRIVE_VERIFICATION_V2")
        by_slot = {r["slot_id"]: r for r in block["records"]}
        self.assertEqual(sorted(by_slot),
                         ["L01_NEW", "S01_A", "S02_B", "S03_C",
                          "S04_NEW", "S05_NEW"])
        for slot in schedule["slots"]:
            if slot["slot_id"] not in by_slot:
                continue
            with self.subTest(slot=slot["slot_id"]):
                record = by_slot[slot["slot_id"]]
                # The digest must agree in both places, and both must be a real
                # 64-hex sha256 -- never a placeholder or a truncated value.
                self.assertEqual(record["sha256"], slot["sha256"])
                self.assertEqual(record["filename"], slot["filename"])
                self.assertRegex(record["sha256"], r"^[a-f0-9]{64}$")
                self.assertGreater(len(set(record["sha256"])), 8)
                self.assertEqual(record["bytes"], slot["bytes"])
                self.assertRegex(record["drive_id"], r"^[A-Za-z0-9_-]{20,}$")
                self.assertRegex(record["drive_md5"], r"^[a-f0-9]{32}$")
                self.assertRegex(record["drive_parent_id"], r"^[A-Za-z0-9_-]{20,}$")

    def test_the_six_selected_preview_assets_are_untouched(self):
        """ch1_continuity pins this file's exact bytes; six is part of that pin."""
        assets = json.loads((ROOT / "config/ch1-selected-assets.json").read_text(
            encoding="utf-8"))
        self.assertEqual(len(assets["assets"]), 6)
        self.assertEqual(set(assets), {"schema", "channel", "scope", "source",
                                       "source_drive_id", "source_record_sha256",
                                       "assets"})
        self.assertTrue(worker.probe_ch1()["ok"], worker.probe_ch1()["failures"])

    def test_a_verification_record_carries_no_publish_claim(self):
        schedule = json.loads((ROOT / "config/ch1-youtube-launch-schedule.json").read_text(
            encoding="utf-8"))
        block = schedule["v4_master_drive_verification"]
        self.assertEqual(block["schema"], "CH1_MASTER_DRIVE_VERIFICATION_V2")
        self.assertIn("not an upload claim", block["truth"])
        for record in block["records"]:
            self.assertNotIn("publish_authorized", record)
            self.assertNotIn("uploaded", record)

    def test_a_digest_disagreement_blocks_the_slot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "config").mkdir()
            schedule = json.loads(
                (ROOT / "config/ch1-youtube-launch-schedule.json").read_text(encoding="utf-8"))
            tampered = [dict(s) for s in schedule["slots"]]
            tampered[0]["sha256"] = "c" * 64
            (root / "config/ch1-youtube-launch-schedule.json").write_text(
                json.dumps({"slots": tampered}), encoding="utf-8")
            (root / "config/ch1-selected-assets.json").write_text(
                (ROOT / "config/ch1-selected-assets.json").read_text(encoding="utf-8"),
                encoding="utf-8")
            plan = worker.queue_advance_plan(root=root)
        self.assertFalse(plan["slots"][0]["advanceable"])
        self.assertTrue([b for b in plan["slots"][0]["blockers"] if "digest" in b])

    def test_an_unreadable_schedule_refuses_rather_than_advancing(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(worker.RenderRefused):
                worker.queue_advance_plan(root=Path(directory))

class SecurityHaltMarkerTests(unittest.TestCase):
    """A watchdog cannot see WHY the worker exited 2; the side-band marker says so."""

    def test_ledger_tamper_cli_writes_marker_beside_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 2, "ok": True})
            lines = ledger.read_text(encoding="utf-8").splitlines()
            lines[0] = lines[0].replace('"ok": true', '"ok": false')
            ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(WORKER_SCRIPT),
                    "--root", str(ROOT), "--once", "--summary-only",
                    "--ledger-path", str(ledger),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("reason=ledger_integrity_tamper_detected", proc.stdout)

            marker = Path(tmp) / worker.SECURITY_HALT_MARKER_NAME
            self.assertTrue(marker.is_file(), "security halt marker must sit beside the ledger")
            doc = json.loads(marker.read_text(encoding="utf-8"))
            self.assertEqual(doc["schema"], "KHATTRI_SECURITY_HALT_V1")
            self.assertEqual(doc["reason"], "ledger_integrity_tamper_detected")
            self.assertIs(doc["publish_authorized"], False)
            self.assertEqual(doc["uploads_performed"], 0)
            # The marker is a fixed token: it must never leak the ledger path or payloads.
            body = marker.read_text(encoding="utf-8")
            self.assertNotIn(tmp, body)
            self.assertNotIn("readiness_cycle", body)

    def test_owner_kill_switch_exit_writes_no_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            env = dict(os.environ, CONTROL_PLANE_STOP="1")
            proc = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(WORKER_SCRIPT),
                    "--root", str(ROOT), "--once", "--summary-only",
                    "--ledger-path", str(ledger),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertFalse((Path(tmp) / worker.SECURITY_HALT_MARKER_NAME).exists())

    def test_unauthorized_env_hook_dead_man_writes_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            env = dict(os.environ, AUTO_PUBLISH="true")
            env.pop("CONTROL_PLANE_STOP", None)
            proc = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(WORKER_SCRIPT),
                    "--root", str(ROOT), "--once", "--summary-only",
                    "--ledger-path", str(ledger),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 2)
            marker = Path(tmp) / worker.SECURITY_HALT_MARKER_NAME
            self.assertTrue(marker.is_file())
            doc = json.loads(marker.read_text(encoding="utf-8"))
            self.assertEqual(doc["reason"], "dead_man_switch_env_hook")

    def test_clean_startup_clears_stale_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            marker = Path(tmp) / worker.SECURITY_HALT_MARKER_NAME
            marker.write_text('{"schema":"KHATTRI_SECURITY_HALT_V1","reason":"ledger_integrity_tamper_detected"}\n', encoding="utf-8")
            env = dict(os.environ)
            env.pop("CONTROL_PLANE_STOP", None)
            proc = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(WORKER_SCRIPT),
                    "--root", str(ROOT), "--once", "--summary-only",
                    "--ledger-path", str(ledger),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertFalse(marker.exists(), "a healthy startup must clear the stale marker")
            self.assertIn("SECURITY_HALT_MARKER_CLEARED", proc.stdout)

    def test_marker_writer_never_raises_and_rejects_freeform_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.write_security_halt_marker(ledger, "path= D:\\secret\\ledger.jsonl token=abc")
            marker = Path(tmp) / worker.SECURITY_HALT_MARKER_NAME
            doc = json.loads(marker.read_text(encoding="utf-8"))
            # A freeform reason can never reach disk: only fixed tokens are written.
            self.assertEqual(doc["reason"], "ledger_integrity_tamper_detected")
            self.assertNotIn("secret", marker.read_text(encoding="utf-8"))


class UpdateRestartMarkerTests(unittest.TestCase):
    """The bridge auto-updater drops RESTART-FOR-UPDATE.flag; the worker must
    clear it and exit 2 so the START watchdog restarts it with the new code."""

    def test_restart_flag_cleared_and_worker_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            marker = Path(tmp) / worker.UPDATE_RESTART_MARKER_NAME
            marker.write_text("auto_updater_applied\n", encoding="utf-8")
            env = dict(os.environ)
            env.pop("CONTROL_PLANE_STOP", None)
            proc = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(WORKER_SCRIPT),
                    "--root", str(ROOT), "--once", "--summary-only",
                    "--ledger-path", str(ledger),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
            self.assertIn("RESTART_FOR_UPDATE", proc.stdout)
            self.assertFalse(marker.exists(), "the worker must clear the restart flag it acted on")
            # A restart-for-update is not a security halt: no halt marker may appear.
            self.assertFalse((Path(tmp) / worker.SECURITY_HALT_MARKER_NAME).exists())

    def test_no_flag_means_normal_cycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            env = dict(os.environ)
            env.pop("CONTROL_PLANE_STOP", None)
            proc = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(WORKER_SCRIPT),
                    "--root", str(ROOT), "--once", "--summary-only",
                    "--ledger-path", str(ledger),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertNotIn("RESTART_FOR_UPDATE", proc.stdout)

    def test_clear_helper_never_raises_without_ledger(self):
        self.assertFalse(worker.clear_update_restart_marker(None))
        self.assertIsNone(worker._update_restart_marker_path(None))


class Stage1OpsSummaryTests(unittest.TestCase):
    """Kit v11.8+: the worker surfaces Stage-1 suite + E4(d) hook sidecars for
    Owner review only. It never runs the modules, never verifies consent, and
    never adopts an authorization claim as its own."""

    def test_missing_sidecars_surface_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            ops = worker.summarize_stage1_ops(ledger)
            self.assertEqual(ops["schema"], "khattri-worker-stage1-ops-v1")
            self.assertIs(ops["review_only"], True)
            self.assertEqual(ops["stage1_suite"]["state"], "report_missing")
            self.assertEqual(ops["stage1_suite"]["modules"], {})
            self.assertEqual(ops["e4d_legal_hook"]["state"], "report_missing")
            self.assertIs(ops["e4d_legal_hook"]["hook_claims_authorized"], False)
            self.assertIs(ops["e4d_legal_hook"]["hook_claims_executed"], False)
            self.assertIs(ops["e4d_legal_hook"]["worker_publish_authorized"], False)

    def test_valid_sidecars_summarized_without_adopting_claims(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            (Path(tmp) / worker.STAGE1_SUITE_REPORT_NAME).write_text(json.dumps({
                "schema": "KHATTRI_STAGE1_SUITE_V1",
                "state": "partial",
                "generated_utc": "2026-11-20T23:00:00+00:00",
                "modules": {
                    "ctr_doctor": {"state": "ok", "rescues": 1},
                    "igfb_prep": {"state": "pending"},
                    "exif_scrubber": {"state": "ok"},
                },
            }), encoding="utf-8")
            # Even a hook report that CLAIMS authorization must not move the worker.
            (Path(tmp) / worker.E4D_HOOK_REPORT_NAME).write_text(json.dumps({
                "schema": "KHATTRI_LEGAL_UPLOADER_HOOK_V1",
                "state": "READY_FOR_OWNER_LAPTOP_EXECUTION",
                "slot_id": "ch1-slot-01",
                "upload_authorized": True,
                "upload_executed": False,
            }), encoding="utf-8")
            ops = worker.summarize_stage1_ops(ledger)
            self.assertEqual(ops["stage1_suite"]["state"], "partial")
            self.assertEqual(ops["stage1_suite"]["modules"], {
                "ctr_doctor": "ok", "igfb_prep": "pending", "exif_scrubber": "ok",
            })
            self.assertEqual(ops["e4d_legal_hook"]["slot_id"], "ch1-slot-01")
            self.assertIs(ops["e4d_legal_hook"]["hook_claims_authorized"], True)
            self.assertIs(ops["e4d_legal_hook"]["hook_claims_executed"], False)
            self.assertIs(ops["e4d_legal_hook"]["worker_publish_authorized"], False)

    def test_malformed_sidecars_are_safe_and_never_raise(self):
        self.assertEqual(
            worker.summarize_stage1_ops(None)["stage1_suite"]["state"], "report_missing")
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            (Path(tmp) / worker.STAGE1_SUITE_REPORT_NAME).write_text("not json{{{", encoding="utf-8")
            (Path(tmp) / worker.E4D_HOOK_REPORT_NAME).write_text("[1,2,3]", encoding="utf-8")
            ops = worker.summarize_stage1_ops(ledger)
            self.assertEqual(ops["stage1_suite"]["state"], "report_missing")
            self.assertEqual(ops["e4d_legal_hook"]["state"], "report_missing")
            # Symlink sidecars are rejected outright.
            (Path(tmp) / worker.STAGE1_SUITE_REPORT_NAME).unlink()
            real = Path(tmp) / "real.json"
            real.write_text("{\"state\": \"ok\"}", encoding="utf-8")
            try:
                (Path(tmp) / worker.STAGE1_SUITE_REPORT_NAME).symlink_to(real)
            except OSError:
                self.skipTest("symlinks unavailable on this platform")
            ops = worker.summarize_stage1_ops(ledger)
            self.assertEqual(ops["stage1_suite"]["state"], "report_missing")

    def test_heartbeat_carries_stage1_ops_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            (Path(tmp) / worker.STAGE1_SUITE_REPORT_NAME).write_text(
                json.dumps({"state": "ok", "modules": {"ctr_doctor": {"state": "ok"}}}),
                encoding="utf-8")
            heartbeat = Path(tmp) / "heartbeat.json"
            env = dict(os.environ)
            env.pop("CONTROL_PLANE_STOP", None)
            proc = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(WORKER_SCRIPT),
                    "--root", str(ROOT), "--once", "--summary-only",
                    "--ledger-path", str(ledger),
                    "--heartbeat-path", str(heartbeat),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            hb = json.loads(heartbeat.read_text(encoding="utf-8"))
            self.assertEqual(hb["stage1_suite"]["state"], "ok")
            self.assertEqual(hb["e4d_legal_hook"]["state"], "report_missing")
            self.assertIs(hb["publish_authorized"], False)


class E4DExecutorResultTests(unittest.TestCase):
    """Kit v11.9+: the worker surfaces the Phase-2 executor receipt for Owner
    review. A missing receipt is the honest normal state; a present receipt is
    quoted, never acted on."""

    def test_missing_result_is_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            ops = worker.summarize_stage1_ops(ledger)
            self.assertEqual(ops["e4d_executor_result"]["state"], "report_missing")
            self.assertIsNone(ops["e4d_executor_result"]["video_id"])

    def test_present_receipt_is_quoted_without_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            (Path(tmp) / worker.E4D_RESULT_NAME).write_text(json.dumps({
                "schema": "KHATTRI_LEGAL_UPLOADER_RESULT_V1",
                "ok": True,
                "slot_id": "S01_A",
                "video_id": "STUBVID12345",
                "privacy": "private",
                "uploaded_utc": "2026-11-20T23:30:00+00:00",
            }), encoding="utf-8")
            ops = worker.summarize_stage1_ops(ledger)
            res = ops["e4d_executor_result"]
            self.assertEqual(res["state"], "receipt_present")
            self.assertEqual(res["video_id"], "STUBVID12345")
            self.assertEqual(res["privacy"], "private")
            # The summary must never carry secret-shaped material.
            self.assertNotIn("access_token", json.dumps(res))
            self.assertNotIn("refresh_token", json.dumps(res))

    def test_malformed_result_is_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            worker.append_ledger_entry(ledger, {"kind": "readiness_cycle", "cycle": 1, "ok": True})
            (Path(tmp) / worker.E4D_RESULT_NAME).write_text("bogus{{{", encoding="utf-8")
            ops = worker.summarize_stage1_ops(ledger)
            self.assertEqual(ops["e4d_executor_result"]["state"], "report_missing")
            (Path(tmp) / worker.E4D_RESULT_NAME).write_text(
                json.dumps({"ok": False}), encoding="utf-8")
            ops = worker.summarize_stage1_ops(ledger)
            self.assertEqual(ops["e4d_executor_result"]["state"], "report_invalid")


class ThermalThrottleTests(unittest.TestCase):
    """Kit v11.10+: the worker honors the thermal guard's THROTTLE.flag."""

    def test_no_flag_means_not_throttled(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            ledger.write_text("{}\n", encoding="utf-8")
            self.assertFalse(worker._throttle_active(ledger))
            self.assertFalse(worker._throttle_active(None))

    def test_flag_file_means_throttled(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            ledger.write_text("{}\n", encoding="utf-8")
            (Path(tmp) / worker.THROTTLE_FLAG_NAME).write_text("THROTTLED test\n", encoding="utf-8")
            self.assertTrue(worker._throttle_active(ledger))

    def test_throttled_cycle_skips_staging_audit_keeps_gate_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp) / "staging"
            staging.mkdir()
            (staging / "big.bin").write_bytes(b"\x00" * 1024)
            report = worker.evaluate_once(ROOT, cycle=1, staging_dir=staging, throttled=True)
            staging_assets = report["security_posture"]["staging_assets"]
            self.assertEqual(staging_assets["state"], "SKIPPED_THROTTLED")
            self.assertTrue(staging_assets["ok"])
            self.assertTrue(report["throttled"])
            self.assertTrue(report["ok"], report)
            self.assertEqual(report["state"], "READY_MONITORING_PUBLISH_LOCKED")

    def test_unthrottled_cycle_still_audits_staging(self):
        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp) / "staging"
            staging.mkdir()
            (staging / "big.bin").write_bytes(b"\x00" * 1024)
            report = worker.evaluate_once(ROOT, cycle=1, staging_dir=staging, throttled=False)
            self.assertNotEqual(
                report["security_posture"]["staging_assets"]["state"], "SKIPPED_THROTTLED")
            self.assertFalse(report["throttled"])

    def test_skip_stub_keeps_keys_every_consumer_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp) / "staging"
            staging.mkdir()
            report = worker.evaluate_once(ROOT, cycle=1, staging_dir=staging, throttled=True)
            stub = report["security_posture"]["staging_assets"]
            for key in ("state", "ok", "configured"):
                self.assertIn(key, stub)
            # Consumer paths used in heartbeat + escort line must not crash.
            self.assertTrue(report["ok"])
            line = worker.format_vip_escort_line(report)
            self.assertIn("throttled", line)


class SovereignLayersTests(unittest.TestCase):
    """Kit v11.11+: the 7-layer command-center summary quotes sidecars honestly."""

    def test_missing_sidecars_are_not_reported_never_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            ledger.write_text("{}\n", encoding="utf-8")
            snap = worker.summarize_sovereign_layers(
                ledger, {"ledger_chain_verified": True, "ok": True, "cycle": 3})
            self.assertEqual(snap["schema"], "khattri-worker-sovereign-layers-v1")
            for key in ("integrity", "governor", "backup", "firewall", "updater", "health"):
                self.assertEqual(snap["layers"][key]["state"], "not_reported")
                self.assertFalse(snap["layers"][key]["reported"])
            self.assertIn("integrity", snap["unreported"])
            # Layer 2 chain verdict is live (this cycle), TPM quoted separately.
            self.assertEqual(snap["layers"]["vajra_trust"]["state"], "chained")
            self.assertTrue(snap["layers"]["vajra_trust"]["ledger_chain_verified_this_cycle"])
            self.assertEqual(snap["layers"]["command_center"]["state"], "live")

    def test_present_sidecars_are_quoted_verbatim(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            ledger.write_text("{}\n", encoding="utf-8")
            (Path(tmp) / "integrity-guard.json").write_text(
                json.dumps({"state": "verified"}), encoding="utf-8")
            (Path(tmp) / "thermal-guard.json").write_text(
                json.dumps({"state": "normal"}), encoding="utf-8")
            (Path(tmp) / "tpm-readiness.json").write_text(
                json.dumps({"readiness": "ready"}), encoding="utf-8")
            snap = worker.summarize_sovereign_layers(
                ledger, {"ledger_chain_verified": False, "ok": False, "cycle": 1})
            self.assertEqual(snap["layers"]["integrity"]["state"], "verified")
            self.assertEqual(snap["layers"]["governor"]["state"], "normal")
            self.assertEqual(snap["layers"]["vajra_trust"]["state"], "ledger_unverified")
            self.assertEqual(snap["layers"]["vajra_trust"]["detail"], "tpm:ready")
            self.assertEqual(snap["layers"]["command_center"]["state"], "live_degraded")

    def test_rollback_flag_and_health_marker_drive_updater_layer(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            ledger.write_text("{}\n", encoding="utf-8")
            (Path(tmp) / worker.ROLLBACK_REQUESTED_NAME).write_text("{}\n", encoding="utf-8")
            snap = worker.summarize_sovereign_layers(ledger, {})
            self.assertEqual(snap["layers"]["updater"]["state"], "rollback_requested")
            (Path(tmp) / worker.ROLLBACK_REQUESTED_NAME).unlink()
            (Path(tmp) / worker.UPDATE_HEALTH_REQUIRED_NAME).write_text("{}\n", encoding="utf-8")
            snap = worker.summarize_sovereign_layers(ledger, {})
            self.assertEqual(snap["layers"]["updater"]["state"], "health_pending")

    def test_oversized_and_symlink_sidecars_are_not_adopted(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            ledger.write_text("{}\n", encoding="utf-8")
            big = Path(tmp) / "health.json"
            big.write_text('{"state": "healthy", "pad": "' + "x" * 300000 + '"}', encoding="utf-8")
            real = Path(tmp) / "real-integrity.json"
            real.write_text(json.dumps({"state": "verified"}), encoding="utf-8")
            os.symlink(real, Path(tmp) / "integrity-guard.json")
            snap = worker.summarize_sovereign_layers(ledger, {"ok": True})
            self.assertEqual(snap["layers"]["health"]["state"], "not_reported")
            self.assertEqual(snap["layers"]["integrity"]["state"], "not_reported")

    def test_sovereign_endpoint_serves_layers_read_only(self):
        import socket
        import urllib.request

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            free_port = sock.getsockname()[1]
        layers = {"layers": {"integrity": {"state": "verified", "reported": True}},
                  "unreported": ["backup"], "generated_utc": "2026-11-21T00:00:00+00:00"}
        state_ref = {"ok": True, "cycle": 9, "sovereign_layers": layers}
        server = worker._start_health_server("127.0.0.1", free_port, state_ref, worker.Lock())
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{free_port}/sovereign", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                doc = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(doc["layers"]["integrity"]["state"], "verified")
            self.assertEqual(doc["unreported"], ["backup"])
            self.assertFalse(doc["publish_authorized"])
            self.assertEqual(doc["uploads_performed"], 0)
            with urllib.request.urlopen(f"http://127.0.0.1:{free_port}/", timeout=5) as resp:
                html = resp.read().decode("utf-8")
            self.assertIn("Sovereign layers", html)
            self.assertIn("/sovereign", html)
            self.assertNotIn("127.0.0.1", html)
        finally:
            server.shutdown()
            server.server_close()


class BootProbeTests(unittest.TestCase):
    """Kit v11.11+: post-update boot probe is silent outside a real kit."""

    def _fake_kit(self, tmp: str, *, check_code: int = 0) -> Path:
        kit = Path(tmp) / "kit"
        (kit / "app" / "scripts").mkdir(parents=True)
        (kit / "runtime").mkdir(parents=True)
        (kit / "VERSION.json").write_text(json.dumps({"version": "99.0.0"}), encoding="utf-8")
        (kit / "app" / "scripts" / "kit_version.py").write_text(
            "from pathlib import Path\n"
            "def check_kit(kit_root):\n"
            f"    return ({check_code}, ['note'])\n",
            encoding="utf-8",
        )
        ledger = kit / "runtime" / "audit.jsonl"
        ledger.write_text("{}\n", encoding="utf-8")
        return ledger

    def test_no_marker_is_not_applicable(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = self._fake_kit(tmp)
            decision, _ = worker.evaluate_boot_probe(ledger)
            self.assertEqual(decision, "not_applicable")
            self.assertEqual(worker.evaluate_boot_probe(None), ("not_applicable", "no_ledger_path"))

    def test_marker_outside_kit_layout_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            ledger.write_text("{}\n", encoding="utf-8")
            (Path(tmp) / worker.UPDATE_HEALTH_REQUIRED_NAME).write_text("{}\n", encoding="utf-8")
            decision, detail = worker.evaluate_boot_probe(ledger)
            self.assertEqual(decision, "not_applicable")
            self.assertEqual(detail, "not_a_kit_layout")

    def test_healthy_kit_passes_and_failed_kit_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = self._fake_kit(tmp, check_code=0)
            (ledger.parent / worker.UPDATE_HEALTH_REQUIRED_NAME).write_text(
                json.dumps({"to_version": "99.0.0"}), encoding="utf-8")
            self.assertEqual(worker.evaluate_boot_probe(ledger)[0], "healthy")
        with tempfile.TemporaryDirectory() as tmp:
            ledger = self._fake_kit(tmp, check_code=1)
            (ledger.parent / worker.UPDATE_HEALTH_REQUIRED_NAME).write_text(
                json.dumps({"to_version": "99.0.0"}), encoding="utf-8")
            self.assertEqual(worker.evaluate_boot_probe(ledger)[0], "failed")

    def test_rollback_marker_writer_is_best_effort(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            ledger.write_text("{}\n", encoding="utf-8")
            self.assertTrue(worker.write_rollback_requested_marker(ledger, "kit_check_failed"))
            doc = json.loads((Path(tmp) / worker.ROLLBACK_REQUESTED_NAME).read_text(encoding="utf-8"))
            self.assertEqual(doc["reason"], "boot_probe_failed")
            self.assertFalse(worker.write_rollback_requested_marker(None))


class ForeignHaltHonorTests(unittest.TestCase):
    """Kit v11.11+: foreign halts stop boot; own halts stay clearable."""

    def test_absent_marker_never_halts(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            ledger.write_text("{}\n", encoding="utf-8")
            self.assertFalse(worker.should_honor_halt_at_boot(ledger))
            self.assertIsNone(worker.peek_security_halt_reason(ledger))
            self.assertFalse(worker.should_honor_halt_at_boot(None))

    def test_own_reasons_stay_clearable(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            ledger.write_text("{}\n", encoding="utf-8")
            for reason in ("ledger_integrity_tamper_detected", "dead_man_switch_env_hook"):
                worker.write_security_halt_marker(ledger, reason)
                self.assertFalse(worker.should_honor_halt_at_boot(ledger))
                self.assertEqual(worker.peek_security_halt_reason(ledger), reason)
                (Path(tmp) / worker.SECURITY_HALT_MARKER_NAME).unlink()

    def test_integrity_guard_halt_is_honored(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            ledger.write_text("{}\n", encoding="utf-8")
            worker.write_security_halt_marker(ledger, "kit_integrity_tamper_unrecoverable")
            self.assertEqual(worker.peek_security_halt_reason(ledger),
                             "kit_integrity_tamper_unrecoverable")
            self.assertTrue(worker.should_honor_halt_at_boot(ledger))

    def test_unknown_and_garbled_markers_halt_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "audit.jsonl"
            ledger.write_text("{}\n", encoding="utf-8")
            marker = Path(tmp) / worker.SECURITY_HALT_MARKER_NAME
            marker.write_text(json.dumps({"reason": "something_else"}), encoding="utf-8")
            self.assertTrue(worker.should_honor_halt_at_boot(ledger))
            marker.write_text("bogus{{{", encoding="utf-8")
            self.assertTrue(worker.should_honor_halt_at_boot(ledger))


class BootProbeLegacyTests(unittest.TestCase):
    """Pre-v11.11 updaters wrote no health marker; the probe still fires once."""

    def _fake_kit(self, tmp: str, *, check_code: int = 0, version: str = "11.11.0") -> Path:
        kit = Path(tmp) / "kit"
        (kit / "app" / "scripts").mkdir(parents=True)
        (kit / "runtime").mkdir(parents=True)
        (kit / "VERSION.json").write_text(json.dumps({"version": version}), encoding="utf-8")
        (kit / "app" / "scripts" / "kit_version.py").write_text(
            "from pathlib import Path\n"
            "def check_kit(kit_root):\n"
            f"    return ({check_code}, ['note'])\n",
            encoding="utf-8",
        )
        ledger = kit / "runtime" / "audit.jsonl"
        ledger.write_text("{}\n", encoding="utf-8")
        return ledger

    def test_legacy_applied_unconfirmed_probes_healthy(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = self._fake_kit(tmp, check_code=0)
            (ledger.parent / worker.UPDATE_APPLIED_NAME).write_text(
                json.dumps({"to_version": "11.11.0"}), encoding="utf-8")
            decision, detail = worker.evaluate_boot_probe(ledger)
            self.assertEqual(decision, "healthy")
            self.assertEqual(detail, "legacy_applied_unconfirmed")

    def test_legacy_applied_failed_kit_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = self._fake_kit(tmp, check_code=1)
            (ledger.parent / worker.UPDATE_APPLIED_NAME).write_text(
                json.dumps({"to_version": "11.11.0"}), encoding="utf-8")
            self.assertEqual(worker.evaluate_boot_probe(ledger)[0], "failed")

    def test_confirmed_version_is_one_shot(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = self._fake_kit(tmp, check_code=0)
            (ledger.parent / worker.UPDATE_APPLIED_NAME).write_text(
                json.dumps({"to_version": "11.11.0"}), encoding="utf-8")
            self.assertTrue(worker.write_update_health_confirmed(ledger, "11.11.0"))
            decision, _ = worker.evaluate_boot_probe(ledger)
            self.assertEqual(decision, "not_applicable")

    def test_stale_applied_for_other_version_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = self._fake_kit(tmp, check_code=0, version="11.10.0")
            (ledger.parent / worker.UPDATE_APPLIED_NAME).write_text(
                json.dumps({"to_version": "11.11.0"}), encoding="utf-8")
            decision, _ = worker.evaluate_boot_probe(ledger)
            self.assertEqual(decision, "not_applicable")


class OneRoofWorkerIntegrationTests(unittest.TestCase):
    """Fail-closed tests for One Roof 6-pillar probe and HTTP endpoint."""

    def test_probe_one_roof_reports_six_lanes_without_publishing(self):
        probe = worker.probe_one_roof(ROOT)
        self.assertEqual(probe["schema"], worker.ONE_ROOF_PROBE_SCHEMA)
        self.assertIs(probe["ok"], True)
        self.assertIs(probe["contracts_valid"], True)
        self.assertIs(probe["publish_authorized"], False)
        self.assertIs(probe["trading_unlocked"], False)
        self.assertEqual(probe["external_network_calls"], 0)
        self.assertEqual(set(probe["lanes"]), {"CH1", "CH2", "CH3", "FACEBOOK", "INSTAGRAM", "TRADING"})
        self.assertEqual(probe["lanes"]["TRADING"]["state"], "LOCKED_CANON")
        self.assertEqual(probe["channel_readiness_pct"]["ch1"], 0.0)
        self.assertEqual(probe["channel_readiness_pct"]["trade"], 0.0)
        self.assertGreater(probe["channel_readiness_pct"]["ch3"], 0.0)
        cloud24 = probe["no_laptop_24x7"]
        self.assertEqual(cloud24["schema"], "NO_LAPTOP_24X7_READINESS_V1")
        self.assertIs(cloud24["laptop_required"], False)
        self.assertEqual(cloud24["external_network_calls"], 0)
        self.assertEqual(cloud24["total"], 10)
        self.assertIs(cloud24["checkpoints"]["github_ch1_and_notifier_workflows"], True)
        # Attestation must follow the recorded probe, never a constant. When a
        # fresh keepalive record shows a real 200 from the host, the checkpoint
        # is true; when the record is absent, stale or non-200, it is false.
        keepalive_path = ROOT / "state" / "one-roof-keepalive.json"
        expected_attested = False
        if keepalive_path.is_file():
            record = json.loads(keepalive_path.read_text(encoding="utf-8"))
            answered = record.get("answered") or {}
            if record.get("up") is True and answered.get("status") == 200:
                from datetime import datetime, timedelta, timezone
                observed = datetime.fromisoformat(
                    record["observed_at_utc"].replace("Z", "+00:00"))
                age = datetime.now(timezone.utc) - observed
                expected_attested = timedelta(0) <= age <= timedelta(hours=2)
        self.assertIs(
            cloud24["checkpoints"]["live_cloud_host_heartbeat_attested"],
            expected_attested,
        )
        self.assertIs(cloud24["surfaces"]["cloud_worker"]["keepalive_workflow_wired"], True)
        self.assertEqual(
            cloud24["surfaces"]["cloud_worker"]["render_healthcheck_url"],
            "https://youtube-uploader-qbs4.onrender.com/one-roof",
        )
        self.assertIn('healthcheckPath: "/one-roof"', RAILWAY_TS.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            missing = worker.probe_one_roof(Path(tmp))
            self.assertIs(missing["ok"], False)
            self.assertEqual(missing["state"], "NOT_PACKAGED_IN_CONTAINER")
            self.assertIs(missing["publish_authorized"], False)
            self.assertEqual(missing["no_laptop_24x7"]["passed"], 0)

    def test_http_one_roof_endpoint_and_live_readiness_integration(self):
        import socket
        import threading
        import urllib.error
        import urllib.request

        report = worker.evaluate_once(ROOT, cycle=1)
        self.assertIn("one_roof", report)
        readiness = worker._build_live_readiness(report, 1, ROOT)
        self.assertIn("one_roof", readiness)
        self.assertIn("ch3", readiness["per_pillar_percent"])
        self.assertEqual(readiness["per_pillar_percent"]["trade"], 0.0)

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe_sock:
            probe_sock.bind(("127.0.0.1", 0))
            port = probe_sock.getsockname()[1]

        lock = threading.Lock()
        state = {
            "ok": True,
            "cycle": 1,
            "one_roof": report["one_roof"],
            "live_readiness": readiness,
        }
        srv = worker._start_health_server("127.0.0.1", port, state, lock, pwa_dir=ROOT)
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/one-roof", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(body["schema"], worker.ONE_ROOF_PROBE_SCHEMA)
            self.assertIs(body["publish_authorized"], False)
            self.assertIs(body["trading_unlocked"], False)
            self.assertEqual(body["one_roof"]["contracts_valid"], True)

            req_head = urllib.request.Request(f"http://127.0.0.1:{port}/one-roof", method="HEAD")
            with urllib.request.urlopen(req_head, timeout=5) as resp:
                self.assertEqual(resp.status, 200)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/inspector", timeout=5) as resp:
                insp = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(insp["one_roof"]["state"], "ONE_ROOF_CONTRACTS_VALID_NOT_LIVE")

            req_post = urllib.request.Request(f"http://127.0.0.1:{port}/one-roof", data=b"{}", method="POST")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req_post, timeout=5)
            self.assertEqual(ctx.exception.code, 405)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
