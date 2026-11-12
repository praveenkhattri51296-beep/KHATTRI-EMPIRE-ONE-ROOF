"""Fail-closed local/CI safety controls."""
from __future__ import annotations

import os
from pathlib import Path


def stop_requested(root: Path) -> tuple[bool,str | None]:
    if (root/"STOP").is_file():
        return True,"STOP file present"
    if os.environ.get("CONTROL_PLANE_STOP","").strip().lower() in {"1","true","yes","stop"}:
        return True,"CONTROL_PLANE_STOP requested"
    return False,None
