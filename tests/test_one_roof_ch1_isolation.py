from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class OneRoofCH1IsolationTests(unittest.TestCase):
    def test_one_roof_and_non_ch1_imports_allow_only_ch1_metadata_bridge(self) -> None:
        script = r'''
import importlib
import importlib.abc
import sys

allowed_metadata = {
    "scripts.ch1_workflow_status",
    "ch1_workflow_status",
}

class RejectProtectedCH1ModuleImports(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(("scripts.ch1_", "ch1_")) and fullname not in allowed_metadata:
            raise AssertionError(f"protected CH1 module import attempted: {fullname}")
        return None

sys.meta_path.insert(0, RejectProtectedCH1ModuleImports())
for name in (
    "scripts.content_safety_checks",
    "scripts.one_roof_safe_paths",
    "scripts.one_roof_publish_outbox",
    "scripts.ch3_quality_gate",
    "scripts.facebook_quality_gate",
    "scripts.instagram_quality_gate",
    "scripts.channel_kit_operations_gate",
    "scripts.channel_kit_lane_gate",
    "scripts.one_roof_lane_status",
    "scripts.master_control_panel_gate",
    "scripts.supreme_v1_system_audit",
    "scripts.one_roof_github_summary",
    "scripts.pillar_control_plane_report",
):
    importlib.import_module(name)

loaded_ch1 = {
    name for name in sys.modules
    if name.startswith(("scripts.ch1_", "ch1_"))
}
assert loaded_ch1 <= allowed_metadata, loaded_ch1
assert "scripts.ch1_workflow_status" in loaded_ch1
'''
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
            env={
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONPATH": str(ROOT),
            },
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)


if __name__ == "__main__":
    unittest.main()
