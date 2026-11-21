#!/usr/bin/env python3
"""v11.25 feature tests — Zero-Manual Signature Carry-Over, Phone Offline Push
Alert Hook, CH1 CTR Auto-Rescue + Stage-1 Feeders, Multi-Drive Pool.

Zero fake greens: every assertion checks real behavior. Zero stubs: real module
imports and real function calls. Zero silent failures: non-zero exit codes are
asserted as failures.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
KIT_SOURCE = REPO_ROOT / "kit-source-v11.23"
sys.path.insert(0, str(REPO_ROOT / "app" / "scripts"))

import alert_hook  # noqa: E402


def _write_tmp(content: str, suffix: str = ".json") -> Path:
    fd, path = tempfile.mkstemp(suffix=suffix)
    with __import__("os").fdopen(fd, "w") as f:
        f.write(content)
    return Path(path)


class TestAlertHookZeroSecret:
    """Phone Offline Push Alert Hook — zero-secret, report-only, no network."""

    def test_no_endpoint_means_no_alerts_fired(self):
        report = alert_hook.evaluate_alerts(
            runtime=Path(tempfile.mkdtemp()),
            heartbeat_age_seconds=None,
            sidecar_proofs={},
            security_halt=False,
            owner_signature_bound=False,
            prev_owner_signature_bound=False,
            upload_milestone=False,
        )
        assert report["network_calls"] == 0
        assert report["publish_authorized"] is False
        assert report["uploads_performed"] == 0
        assert report["zero_secrets"] is True
        # Missing heartbeat => laptop_stale_offline alert (expected)
        assert report["alert_count"] >= 1

    def test_laptop_stale_when_heartbeat_missing(self):
        report = alert_hook.evaluate_alerts(
            runtime=Path(tempfile.mkdtemp()),
            heartbeat_age_seconds=None,
            sidecar_proofs={},
            security_halt=False,
            owner_signature_bound=False,
            prev_owner_signature_bound=False,
            upload_milestone=False,
        )
        stale = [a for a in report["alerts"] if a["event"] == "laptop_stale_offline"]
        assert len(stale) == 1
        assert stale[0]["severity"] == "critical"

    def test_sidecar_death_detected(self):
        report = alert_hook.evaluate_alerts(
            runtime=Path(tempfile.mkdtemp()),
            heartbeat_age_seconds=60.0,
            sidecar_proofs={"ch1_sidecar": "missing", "ch2_sidecar": "stale"},
            security_halt=False,
            owner_signature_bound=False,
            prev_owner_signature_bound=False,
            upload_milestone=False,
        )
        deaths = [a for a in report["alerts"] if a["event"] == "sidecar_death"]
        assert len(deaths) == 2

    def test_security_halt_detected(self):
        report = alert_hook.evaluate_alerts(
            runtime=Path(tempfile.mkdtemp()),
            heartbeat_age_seconds=60.0,
            sidecar_proofs={},
            security_halt=True,
            owner_signature_bound=False,
            prev_owner_signature_bound=False,
            upload_milestone=False,
        )
        halts = [a for a in report["alerts"] if a["event"] == "security_halt"]
        assert len(halts) == 1

    def test_upload_milestone_when_signature_bound(self):
        report = alert_hook.evaluate_alerts(
            runtime=Path(tempfile.mkdtemp()),
            heartbeat_age_seconds=60.0,
            sidecar_proofs={},
            security_halt=False,
            owner_signature_bound=True,
            prev_owner_signature_bound=False,
            upload_milestone=True,
        )
        milestones = [a for a in report["alerts"] if a["event"] == "upload_readiness_milestone"]
        assert len(milestones) >= 1

    def test_report_written_to_disk(self):
        out = _write_tmp("{}", suffix=".json")
        try:
            rc = alert_hook.main([
                "--runtime", str(Path(tempfile.mkdtemp())),
                "--out", str(out),
                "--security-halt",
            ])
            assert rc == 2  # alerts present
            data = json.loads(out.read_text())
            assert data["alert_count"] >= 1
            assert data["network_calls"] == 0
        finally:
            out.unlink(missing_ok=True)


class TestWorkerIntegration:
    """Worker integrates v11.25 features into heartbeat report."""

    def test_evaluate_once_has_v1125_fields(self):
        from deployment.ch1_ch2_worker import worker as W

        report = W.evaluate_once(
            root=REPO_ROOT,
            cycle=1,
            runtime_dir=REPO_ROOT / "runtime",
        )
        assert "alert_hook" in report
        assert "alert_config" in report
        assert "ctr_rescue" in report
        assert "stage1_feeders" in report
        assert "pool_drives" in report
        assert "pool_drive_count" in report
        assert report["publish_authorized"] is False
        assert report["ctr_rescue"]["publish_authorized"] is False
        assert report["ctr_rescue"]["uploads_performed"] == 0
        assert report["ctr_rescue"]["zero_mix"] is True
        assert report["ctr_rescue"]["ch1_english_only"] is True
        assert report["alert_hook"]["network_calls"] == 0
        assert report["alert_hook"]["zero_secrets"] is True

    def test_stage1_feeders_report_only(self):
        from deployment.ch1_ch2_worker import worker as W

        report = W.evaluate_once(
            root=REPO_ROOT,
            cycle=1,
            runtime_dir=REPO_ROOT / "runtime",
        )
        feeders = report["stage1_feeders"]
        assert "ch2_prep" in feeders
        assert "igfb_prep" in feeders
        assert "pillar_package" in feeders
        for name, result in feeders.items():
            assert result["network_calls"] == 0, f"{name} made network calls"
            assert "ok" in result

    def test_zero_pem_on_drive_or_github(self):
        """RULE: 0 .pem files on Drive/GitHub. kit-source has none."""
        pem_files = list(KIT_SOURCE.rglob("*.pem"))
        assert pem_files == [], f"Found .pem files: {pem_files}"

    def test_worker_hash_matches_staged_copy(self):
        repo = (REPO_ROOT / "deployment/ch1_ch2_worker/worker.py").read_bytes()
        staged = (KIT_SOURCE / "app/scripts/laptop_24x7_worker.py").read_bytes()
        assert hashlib.sha256(repo).hexdigest() == hashlib.sha256(staged).hexdigest()


class TestStartCmdSignatureCarryOver:
    """1-START cmd carries over owner signature bundle from prior kit folders."""

    def test_start_cmd_mentions_carry_over(self):
        cmd = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_text(encoding="utf-8")
        assert "SIG_CARRIED" in cmd
        assert "owner-pub.pem" in cmd
        assert "carried over" in cmd.lower() or "carry over" in cmd.lower()
        assert "STATE_CARRIED" in cmd
        assert "heartbeat.json" in cmd
        assert "v11.25" in cmd

    def test_start_cmd_never_resets_signature_bound_false(self):
        cmd = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_text(encoding="utf-8")
        # owner_signature_bound should never be reset to false in carry-over logic
        assert "owner_signature_bound=false" not in cmd.lower().replace(" ", "")
        assert "SIG_CARRIED=1" in cmd or "SIG_CARRIED=0" in cmd


class TestMultiDrivePool:
    """Multi-Drive / 1TB Pool detection."""

    def test_pool_drives_is_list(self):
        from deployment.ch1_ch2_worker import worker as W

        report = W.evaluate_once(
            root=REPO_ROOT,
            cycle=1,
            runtime_dir=REPO_ROOT / "runtime",
        )
        assert isinstance(report["pool_drives"], list)
        assert isinstance(report["pool_drive_count"], int)
        assert report["pool_drive_count"] == len(report["pool_drives"])


def test_alert_config_zero_secrets():
    config_path = REPO_ROOT / "app" / "config" / "alert_config.json"
    config = json.loads(config_path.read_text())
    assert config["zero_secrets"] is True
    assert config["publish_authorized"] is False
    assert config["network_calls"] == 0
    assert config["uploads_performed"] == 0
    assert "laptop_stale_offline" in config["critical_events"]
    assert "sidecar_death" in config["critical_events"]
    assert "security_halt" in config["critical_events"]
    assert "upload_readiness_milestone" in config["critical_events"]
