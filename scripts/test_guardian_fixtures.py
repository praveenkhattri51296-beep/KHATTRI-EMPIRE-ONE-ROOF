#!/usr/bin/env python3
"""Run a fixed safety regression selection in a disposable source fixture.

Only the exact files in SOURCE_FILES are read. This is not full discovery,
hosted CI, production execution, or permission to access protected artifacts.
"""
from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_SOURCE_BYTES = 2_000_000
SOURCE_FILES = (
    "autopilot/__init__.py", "autopilot/agents.py", "autopilot/backtest.py",
    "autopilot/command_gate.py", "autopilot/config.py", "autopilot/controller.py",
    "autopilot/creative_engine.py", "autopilot/guardian_probe.py", "autopilot/guardian_retry_policy.py", "autopilot/memory.py",
    "autopilot/operations.py", "autopilot/project_registry.py", "autopilot/safety.py", "autopilot/secret_vault.py", "autopilot/server.py", "autopilot/toonbaazi.py",
    "main.py", "config/operator-command-contract.json", "config/ch1-selected-assets.json", "config/ch1-candidate.example.json",
    "config/laptop-owner-approval-bridge-contract.json", "config/laptop-wipe-readiness-contract.json",
    "dashboard/index.html", "dashboard/lock-screen.html", "dashboard/access.js",
    ".github/workflows/control-plane.yml", ".github/workflows/envcheck.yml", ".github/workflows/upload.yml",
    # Windows/package source only; historical archives and manifests are excluded.
    "owner-guardian/guardian.ps1", "owner-guardian/install.ps1", "owner-guardian/remove.ps1",
    "owner-guardian/storage-inventory.ps1", "owner-guardian/storage-plan.ps1",
    "owner-guardian/Disable-Guardian.cmd", "owner-guardian/README.md",
    "owner-control-center/control-center.ps1", "owner-control-center/README.md",
    "owner-safe-archive/build_archive.py", "owner-safe-archive/README.md",
    "bridge/ch1-policy-diagnostic/START-DIAGNOSTIC.cmd",
    "bridge/ch1-verifier/verifier.ps1", "bridge/ch1-verifier/install.ps1", "bridge/ch1-verifier/remove.ps1",
    "bridge/ch1-verifier/build_package.py", "bridge/ch1-verifier/README.md",
    "bridge/ch1-verifier/START-HERE.cmd", "bridge/ch1-verifier/Run-Once.cmd",
    "bridge/ch1-verifier/Disable-Bridge.cmd", "bridge/ch1-verifier/Remove-Bridge.cmd",
    "bridge/ch1-verifier-v10/APPROVE-READONLY.cmd", "bridge/ch1-verifier-v10/README.md",
    "bridge/ch1-verifier-v10/RUN-READONLY.cmd", "bridge/ch1-verifier-v10/START-HERE.cmd",
    "bridge/ch1-verifier-v10/verifier.py",
    "scripts/ci_artifact_secret_gate.py", "scripts/ci_digest_evidence.py", "scripts/release_gate.py",
    "scripts/ch1_continuity.py", "scripts/ch1_provider_observations.py", "scripts/ch1_session_observer.py",
    "scripts/owner_doctor.py", "scripts/vault_control.py", "scripts/legacy_package_verifier.py",
    "scripts/snapshot_budget_gate.py", "scripts/laptop_bridge_contract_gate.py", "scripts/laptop_wipe_readiness_gate.py",
    "scripts/laptop_secret_candidates.py",
    # The CH2 planner and its explicit, non-media planning inputs/outputs.
    "scripts/build_ep01_active_package.py", "scripts/build_active_table_read.py",
    "scripts/build_animatic_retention_packet.py", "scripts/build_active_animatic_review.py",
    "scripts/build_ep01_rough_timing_player.py", "scripts/build_rights_intake_board.py",
    "scripts/rights_intake_board_gate.py", "toonbaazi/characters.json",
    "toonbaazi/production/receipt-contract.json", "toonbaazi/production/rights-clearance-contract.json",
    "toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md",
    "toonbaazi/production/episodes/tb-s01e01/active-selection.json",
    "toonbaazi/production/episodes/tb-s01e01/active-scene-board.json",
    "toonbaazi/production/episodes/tb-s01e01/active-dialogue-cues.json",
    "toonbaazi/production/episodes/tb-s01e01/active-animatic-plan.json",
    "toonbaazi/production/episodes/tb-s01e01/active-dialogue-timing.json",
    "toonbaazi/production/episodes/tb-s01e01/active-subtitles.srt",
    "toonbaazi/production/episodes/tb-s01e01/active-subtitles.json",
    "toonbaazi/production/episodes/tb-s01e01/active-animatic-assets.json",
    "toonbaazi/production/episodes/tb-s01e01/active-asset-board.json",
    "toonbaazi/production/episodes/tb-s01e01/active-language-pass.json",
    "toonbaazi/production/episodes/tb-s01e01/active-packaging.json",
    "toonbaazi/production/episodes/tb-s01e01/active-evidence-readiness.json",
    "toonbaazi/production/episodes/tb-s01e01/active-table-read-packet.json",
    "toonbaazi/production/episodes/tb-s01e01/active-animatic-retention-packet.json",
    "toonbaazi/production/episodes/tb-s01e01/rights-evidence-intake-board.json",
    "toonbaazi/production/episodes/tb-s01e01/review-status.json",
    "dashboard/table-read.html", "dashboard/retention-review.html", "dashboard/animatic-review.html",
    "dashboard/rough-timing-player.html", "docs/TOONBAAZI-SERIES-CANON.md",
    "scripts/test_guardian_fixtures.py", "tests/test_config_safety.py", "tests/test_cycle_process_safety.py",
    "tests/test_guardian_probe.py", "tests/test_guardian_retry_policy.py", "tests/test_guardian_fixture_runner.py",
    "tests/test_dashboard_cycle_regressions.py", "tests/test_dashboard_ch1_quickstart.py", "tests/test_control_plane.py",
    "tests/test_fail_closed_regressions.py", "tests/test_operations.py", "tests/test_command_gate.py",
    "tests/test_project_registry.py", "tests/test_ch1_session_observer.py",
    "tests/test_ch1_continuity.py", "tests/test_ch1_provider_observations.py",
    "tests/test_secret_vault.py", "tests/test_owner_doctor.py", "tests/test_windows_cleanup_safety.py",
    "tests/test_ch1_policy_diagnostic.py", "tests/test_ch1_verifier.py", "tests/test_ch1_verifier_v10.py",
    "tests/test_owner_control_center.py", "tests/test_owner_guardian.py", "tests/test_owner_safe_archive.py",
    "tests/test_owner_safe_archive_resilience.py", "tests/test_legacy_package_resilience.py",
    "tests/test_ch2_plan_continuity.py", "tests/test_rights_intake_board.py",
    "tests/test_laptop_bridge_contract.py", "tests/test_laptop_wipe_readiness_gate.py", "tests/test_laptop_secret_candidates.py",
    "deployment/shadow/shadow_probe.py", "deployment/shadow/Dockerfile",
    "deployment/shadow/.dockerignore", "deployment/legacy/railway.toml.example",
    "deployment/railway/railway.ts", "deployment/railway/ch1-observer.ts",
    "deployment/ch1_observer/Dockerfile", "deployment/ch1_observer/.dockerignore",
    "deployment/ch1_observer/stage_context.py", "deployment/vps/creator-shadow.service.example",
    "deployment/vps/ch1-local-observer.service.example", "deployment/tests/test_shadow_probe.py",
    "deployment/tests/test_ch1_observer_context.py",
)
TESTS = (
    "tests.test_config_safety", "tests.test_cycle_process_safety", "tests.test_guardian_probe", "tests.test_guardian_retry_policy", "tests.test_guardian_fixture_runner",
    "tests.test_dashboard_cycle_regressions", "tests.test_dashboard_ch1_quickstart", "tests.test_control_plane", "tests.test_fail_closed_regressions",
    "tests.test_operations", "tests.test_command_gate", "tests.test_project_registry", "tests.test_ch1_session_observer",
    "tests.test_ch1_continuity", "tests.test_ch1_provider_observations", "tests.test_secret_vault",
    "tests.test_owner_doctor", "tests.test_windows_cleanup_safety",
    "tests.test_ch1_policy_diagnostic", "tests.test_ch1_verifier", "tests.test_ch1_verifier_v10",
    "tests.test_owner_control_center", "tests.test_owner_guardian", "tests.test_owner_safe_archive",
    "tests.test_owner_safe_archive_resilience", "tests.test_legacy_package_resilience",
    "tests.test_ch2_plan_continuity", "tests.test_rights_intake_board",
    "tests.test_laptop_bridge_contract", "tests.test_laptop_wipe_readiness_gate", "tests.test_laptop_secret_candidates",
    "deployment.tests.test_shadow_probe", "deployment.tests.test_ch1_observer_context",
)


def read_exact(root: Path, relative: str) -> bytes:
    """Read one bounded regular file without following any path-component link."""
    if (not sys.platform.startswith("linux") or not hasattr(os, "O_NOFOLLOW")
            or not hasattr(os, "O_DIRECTORY") or os.open not in os.supports_dir_fd):
        raise ValueError("safe fixture reads unavailable")
    path = Path(relative)
    if path.is_absolute() or not path.parts or any(part in {".", ".."} for part in path.parts):
        raise ValueError("invalid fixture path")
    directory = file_fd = -1
    try:
        dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        directory = os.open(root, dir_flags)
        for part in path.parts[:-1]:
            next_fd = os.open(part, dir_flags, dir_fd=directory)
            os.close(directory)
            directory = next_fd
        flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)
        file_fd = os.open(path.parts[-1], flags, dir_fd=directory)
        before = os.fstat(file_fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > MAX_SOURCE_BYTES:
            raise ValueError("unsafe fixture source")
        chunks = []
        size = 0
        while True:
            chunk = os.read(file_fd, min(65536, MAX_SOURCE_BYTES + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            if size > MAX_SOURCE_BYTES:
                raise ValueError("fixture source exceeds byte limit")
        after = os.fstat(file_fd)
        identity = lambda item: (item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns, item.st_ctime_ns)
        if identity(before) != identity(after) or size != before.st_size:
            raise ValueError("fixture source changed while copying")
        return b"".join(chunks)
    finally:
        if file_fd >= 0:
            os.close(file_fd)
        if directory >= 0:
            os.close(directory)


def stage_sources(root: Path, destination: Path) -> None:
    for relative in SOURCE_FILES:
        data = read_exact(root, relative)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    # Never import a user-installed tests/scripts/deployment package.
    for package in ("tests", "scripts", "deployment", "deployment/tests"):
        (destination / package).mkdir(parents=True, exist_ok=True)
        (destination / package / "__init__.py").write_text("", encoding="utf-8")


def main() -> int:
    try:
        with tempfile.TemporaryDirectory(prefix="guardian-fixture-") as temp:
            # Test data must be a sibling of copied source, not inside it: the
            # fixture-only guardian refuses to inspect its own source checkout.
            base = Path(temp)
            fixture = base / "source"
            fixture.mkdir(mode=0o700)
            stage_sources(ROOT, fixture)
            home = base / "fixture-home"
            home.mkdir(mode=0o700)
            env = {"PATH": os.defpath, "HOME": str(home), "TMPDIR": str(home),
                   "PYTHONPATH": str(fixture), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}
            result = subprocess.run([sys.executable, "-B", "-m", "unittest", "-q", *TESTS],
                                    cwd=fixture, env=env, capture_output=True, text=True, timeout=90)
            print(result.stdout, end="")
            print(result.stderr, end="", file=sys.stderr)
            return result.returncode
    except (OSError, ValueError, subprocess.TimeoutExpired):
        print("Fixture setup or bounded test run failed; no production cycle was started.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
