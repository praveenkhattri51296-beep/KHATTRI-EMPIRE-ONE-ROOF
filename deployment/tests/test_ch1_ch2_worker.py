"""Fail-closed unit tests for the air-gapped CH1 + CH2 24/7 readiness worker."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from deployment.ch1_ch2_worker import worker

WORKER_SCRIPT = ROOT / "deployment/ch1_ch2_worker/worker.py"
DOCKERFILE = ROOT / "deployment/ch1_ch2_worker/Dockerfile"
DOCKERIGNORE = ROOT / "deployment/ch1_ch2_worker/.dockerignore"
SYSTEMD_UNIT = ROOT / "deployment/vps/ch1-ch2-worker.service.example"
RAILWAY_TS = ROOT / "deployment/railway/ch1-ch2-worker.ts"


class CH1CH2WorkerTests(unittest.TestCase):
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

        ignore = DOCKERIGNORE.read_text(encoding="utf-8")
        self.assertTrue(ignore.startswith("*\n"))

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


if __name__ == "__main__":
    unittest.main()
