"""Keeps scripts/_known_preexisting_test_failures.txt honest: every line in
it must be a real, currently-collectible test node id. This does not re-run
the full suite (slow, and would be pytest-inside-pytest); it only confirms
the baseline file was not typo'd and does not silently point at a renamed or
deleted test, which would make scripts/deploy_all_channels.sh's regression
gate either too strict (false "new failure" on a renamed-away test) or too
loose (a stale entry quietly masking nothing real).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = ROOT / "scripts" / "_known_preexisting_test_failures.txt"


def _baseline_node_ids() -> list[str]:
    lines = []
    for raw in BASELINE_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        lines.append(line)
    return lines


def test_baseline_file_exists_and_is_nonempty():
    assert BASELINE_PATH.is_file()
    assert _baseline_node_ids()


def test_every_baseline_node_id_is_real_and_collectible():
    node_ids = _baseline_node_ids()
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", *node_ids],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, (
        "One or more lines in scripts/_known_preexisting_test_failures.txt "
        f"no longer resolve to a real test (fix or remove the stale line):\n{proc.stdout}\n{proc.stderr}"
    )
    for node_id in node_ids:
        assert node_id in proc.stdout, f"{node_id} was not collected -- check for a typo"


def test_no_duplicate_lines():
    node_ids = _baseline_node_ids()
    assert len(node_ids) == len(set(node_ids))
