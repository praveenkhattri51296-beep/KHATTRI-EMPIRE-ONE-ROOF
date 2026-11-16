#!/usr/bin/env python3
"""Run selected personal-vault tests on explicit disposable synthetic inputs.

No historical package, checksum, real secret, user vault, or project data is
read. Only the fixed source paths below are copied; this is not Windows testing,
production authorization, or a security audit.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    from scripts.test_guardian_fixtures import read_exact
except ModuleNotFoundError:
    from test_guardian_fixtures import read_exact

ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILES = (
    "personal-vault/vault.js", "personal-vault/START-HERE.cmd",
    "personal-vault/Remove-Automation.cmd", "personal-vault/vault-gui.ps1",
    "personal-vault/auto-backup.ps1", "scripts/legacy_package_verifier.py",
    "scripts/snapshot_budget_gate.py", "tests/test_personal_vault.py",
)


def main() -> int:
    node = shutil.which("node")
    if not node:
        print("Node.js unavailable; synthetic vault tests not run.", file=sys.stderr)
        return 2
    try:
        with tempfile.TemporaryDirectory(prefix="personal-vault-source-fixture-") as temp:
            base = Path(temp)
            fixture, home = base / "source", base / "fixture-home"
            fixture.mkdir(mode=0o700)
            home.mkdir(mode=0o700)
            for relative in SOURCE_FILES:
                target = fixture / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(read_exact(ROOT, relative))
            (fixture / "scripts/__init__.py").write_text("", encoding="utf-8")
            env = {"PATH": str(Path(node).parent) + os.pathsep + os.defpath,
                   "HOME": str(home), "TMPDIR": str(home), "PYTHONPATH": str(fixture),
                   "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}
            process = subprocess.Popen([sys.executable, "-B", "tests/test_personal_vault.py", "-q"],
                                       cwd=fixture, env=env, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True, start_new_session=True)
            try:
                stdout, stderr = process.communicate(timeout=120)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                print("Synthetic vault test run timed out.", file=sys.stderr)
                return 2
            print(stdout, end="")
            print(stderr, end="", file=sys.stderr)
            return process.returncode
    except (OSError, ValueError):
        print("Synthetic vault fixture setup failed; no live vault was opened.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
