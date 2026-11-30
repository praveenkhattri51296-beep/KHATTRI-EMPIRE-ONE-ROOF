#!/usr/bin/env python3
"""v11.25 feature tests — Zero-Manual Signature Carry-Over, Phone Offline Push
Alert Hook, CH1 CTR Auto-Rescue + Stage-1 Feeders, Multi-Drive Pool.

Zero fake greens: every assertion checks real behavior. Zero stubs: real module
imports and real function calls. Zero silent failures: non-zero exit codes are
asserted as failures.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
KIT_SOURCE = REPO_ROOT / "kit-source-v11.23"
sys.path.insert(0, str(REPO_ROOT / "app" / "scripts"))

import alert_hook  # noqa: E402


def _load_current_supervisor():
    path = KIT_SOURCE / "app/scripts/core_supervisor.py"
    spec = importlib.util.spec_from_file_location("_t1125_current_supervisor", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_tmp(content: str, suffix: str = ".json") -> Path:
    fd, path = tempfile.mkstemp(suffix=suffix)
    with __import__("os").fdopen(fd, "w") as f:
        f.write(content)
    return Path(path)


class TestAlertHookZeroSecret:
    """Phone Offline Push Alert Hook — zero-secret, report-only, no network."""

    def test_future_heartbeat_is_unknown_in_root_and_kit(self):
        for path in (REPO_ROOT / "app/scripts/alert_hook.py",
                     KIT_SOURCE / "app/scripts/alert_hook.py"):
            spec = importlib.util.spec_from_file_location("_future_heartbeat_alert", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            report = module.evaluate_alerts(
                runtime=Path("unused"), heartbeat_age_seconds=-10,
                sidecar_proofs={}, security_halt=False,
                owner_signature_bound=False, prev_owner_signature_bound=False,
                upload_milestone=False,
            )
            assert any(a.get("reason") == "heartbeat_timestamp_in_future"
                       for a in report["alerts"]), str(path)
            assert report["network_calls"] == 0
            assert report["publish_authorized"] is False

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

    def test_release_builder_overlays_repo_worker_into_both_kit_paths(self):
        repo = (REPO_ROOT / "deployment/ch1_ch2_worker/worker.py").read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "dist"
            result = subprocess.run(
                [sys.executable, str(REPO_ROOT / "tools/build_laptop_kit.py"),
                 "--version", "11.34.0", "--kit-source", str(KIT_SOURCE),
                 "--main-commit", "worker-overlay-test",
                 "--notes", "worker overlay test",
                 "--timestamp", "2026-11-21T00:00:00+00:00",
                 "--out-dir", str(out_dir)],
                capture_output=True, text=True, check=False, timeout=60,
            )
            assert result.returncode == 0, result.stdout + result.stderr
            archive = out_dir / "KHATTRI-SUPREME-V1.34-Laptop-Kit.zip"
            with zipfile.ZipFile(archive) as package:
                for relative in (
                    "app/deployment/ch1_ch2_worker/worker.py",
                    "app/scripts/laptop_24x7_worker.py",
                ):
                    assert package.read(f"KHATTRI-SUPREME-V1/{relative}") == repo


class TestStartCmdSignatureBinding:
    """The single runtime owner reuses only its own install's public bundle."""

    def test_start_delegates_and_does_not_copy_state_or_signature(self):
        cmd = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_text(encoding="utf-8")
        assert 'core_supervisor.py" --watch' in cmd
        assert not any(token in cmd for token in ("SIG_CARRIED", "STATE_CARRIED", "heartbeat.json"))

    def test_signature_arguments_require_the_complete_same_install_bundle(self):
        sup = _load_current_supervisor()
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp).resolve() / "kit"
            rel = sup.WORKER_RELS[0]
            worker = kit / rel
            worker.parent.mkdir(parents=True)
            worker.touch()
            runtime = kit / "runtime"
            public = kit / "KHATTRI-BLIND-OUTPUT" / "SAFE-UPLOAD-TO-DRIVE"
            public.mkdir(parents=True)
            pairs = {"--owner-pubkey": "owner-pub.pem", "--owner-attestation": "owner-attestation.json",
                     "--owner-signature": "owner-attestation.sig", "--blind-manifest-path": "blind-manifest.json"}
            for name in pairs.values():
                (public / name).write_bytes(b"synthetic argv fixture")
            argv = sup._worker_argv(kit, runtime, rel)
            assert "--require-owner-signature" in argv
            for flag, name in pairs.items():
                assert argv[argv.index(flag) + 1] == str(public / name)
            assert not runtime.exists()
            (public / "owner-attestation.sig").unlink()
            incomplete = sup._worker_argv(kit, runtime, rel)
            assert "--require-owner-signature" not in incomplete
            assert not any(flag in incomplete for flag in pairs)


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


class TestV1127PWA:
    """v11.27: iPhone PWA live status + glassmorphism + local network bind."""

    def test_live_status_html_has_pwa_meta(self):
        html = (REPO_ROOT / "live-status.html").read_text(encoding="utf-8")
        assert 'apple-mobile-web-app-capable' in html
        assert 'apple-mobile-web-app-status-bar-style' in html
        assert 'apple-mobile-web-app-title' in html
        assert 'viewport-fit=cover' in html
        assert 'backdrop-filter' in html or 'blur(' in html
        assert 'live-readiness.json' in html

    def test_live_status_html_has_progress_rings(self):
        html = (REPO_ROOT / "live-status.html").read_text(encoding="utf-8")
        for pillar in ("ch1", "ch2", "ig", "fb", "trade"):
            assert f'id="ring_{pillar}"' in html
            assert f'id="p_{pillar}"' in html
            assert f'id="txt_{pillar}"' in html

    def test_live_status_html_has_seven_locks(self):
        html = (REPO_ROOT / "live-status.html").read_text(encoding="utf-8")
        for lock in ("lock_publish", "lock_upload", "lock_wipe", "lock_delete",
                     "lock_finance", "lock_pem", "lock_zeromix"):
            assert lock in html

    def test_live_status_html_has_system_pills(self):
        html = (REPO_ROOT / "live-status.html").read_text(encoding="utf-8")
        for pill in ("pill_laptop", "pill_drive", "pill_bridge", "pill_pool"):
            assert pill in html

    def test_build_live_readiness_honest_only(self):
        from deployment.ch1_ch2_worker import worker as W

        report = {
            "ok": True,
            "cycle": 37,
            "publish_authorized": False,
            "auto_upload_enabled": False,
            "wipe_authorized": False,
            "delete_existing_videos": False,
            "trading_finance_access": False,
            "owner_signature_bound": False,
            "bridge_contract_verified": False,
            "pool_drives": [],
            "pool_drive_count": 0,
            "alert_hook": {
                "alert_count": 0,
                "alerts": [],
            },
            "ctr_rescue": {
                "analytics_state": "pending",
                "rescues_needed": 0,
            },
            "stage1_feeders": {},
            "stage1_ops": {},
            "trading_paper": {"state": "not_reported"},
            "checked_at_utc": "2026-11-20T00:00:00Z",
        }
        readiness = W._build_live_readiness(report, 37, REPO_ROOT)
        assert readiness["schema"] == "KHATTRI_LIVE_READINESS_V1"
        assert readiness["kit_version"] is None
        assert readiness["publish_authorized"] is False
        assert readiness["owner_signature_bound"] is False
        assert readiness["pem_in_kit"] == 0
        assert readiness["zero_mix"] is True
        assert readiness["ch1_english_only"] is True
        assert readiness["network_calls"] == 0
        assert readiness["uploads_performed"] == 0
        assert readiness["laptop_live"] is None
        assert readiness["pool_drive_count"] == 0
        assert readiness["per_pillar_percent"]["ch1"] == 0.0
        assert readiness["alerts"]["laptop_stale_offline"] is False
        assert readiness["alerts"]["security_halt"] is False
        assert readiness["stage2"]["all_locked"] is True
        assert readiness["stage1"]["ch2"] == "pre_go_prepared_report_only"
        assert readiness["stage1"]["instagram"] == "igfb_prep_pending"
        assert readiness["stage1"]["facebook"] == "igfb_prep_pending"

    def test_build_live_readiness_reflects_alerts(self):
        from deployment.ch1_ch2_worker import worker as W

        report = {
            "ok": True,
            "cycle": 37,
            "publish_authorized": False,
            "auto_upload_enabled": False,
            "wipe_authorized": False,
            "delete_existing_videos": False,
            "trading_finance_access": False,
            "owner_signature_bound": False,
            "bridge_contract_verified": False,
            "pool_drives": [],
            "pool_drive_count": 0,
            "alert_hook": {
                "alert_count": 2,
                "alerts": [
                    {"event": "laptop_stale_offline", "message": "Heartbeat stale"},
                    {"event": "security_halt", "message": "SECURITY-HALT.flag present"},
                ],
            },
            "ctr_rescue": {"analytics_state": "pending", "rescues_needed": 0},
            "stage1_feeders": {},
            "stage1_ops": {},
            "trading_paper": {"state": "not_reported"},
            "checked_at_utc": "2026-11-20T00:00:00Z",
        }
        readiness = W._build_live_readiness(report, 37, REPO_ROOT)
        assert readiness["alert_count"] == 2
        assert readiness["alerts"]["laptop_stale_offline"] is True
        assert readiness["alerts"]["security_halt"] is True
        assert readiness["last_alert"] == "SECURITY-HALT.flag present"

    def test_mirror_includes_live_status_files(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "_t1126_mirror",
            REPO_ROOT / "kit-source-v11.23" / "app" / "scripts" / "laptop_runtime_mirror.py",
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert "live-status.html" in mod.MIRRORABLE
        assert "live-readiness.json" in mod.MIRRORABLE

    def test_supervisor_preserves_explicit_local_network_bind(self):
        """Check argv without starting a worker or listening socket."""
        sup = _load_current_supervisor()
        argv = sup._worker_argv(KIT_SOURCE, KIT_SOURCE / "runtime", sup.WORKER_RELS[0])
        assert argv[argv.index("--health-host") + 1] == "0.0.0.0"
        assert argv[argv.index("--health-port") + 1] == "8090"

    def test_pwa_meta_tags_present(self):
        html = (REPO_ROOT / "live-status.html").read_text(encoding="utf-8")
        assert 'apple-mobile-web-app-capable' in html
        assert 'viewport-fit=cover' in html
        assert 'Local network only' in html
