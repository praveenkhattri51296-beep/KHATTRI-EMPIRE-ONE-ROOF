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


if __name__ == "__main__":
    unittest.main()
