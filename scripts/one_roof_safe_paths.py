"""Repository-boundary checks for One Roof report destinations."""
from __future__ import annotations

import os
from pathlib import Path


def safe_report_output_path(path: Path, *, repository_root: Path) -> Path:
    """Return an absolute export path, refusing lexical or symlinked repo paths."""
    requested = Path(os.path.abspath(Path(path).expanduser()))
    repository = repository_root.resolve(strict=True)
    resolved = requested.resolve(strict=False)
    if requested.is_relative_to(repository) or resolved.is_relative_to(repository):
        raise ValueError("One Roof output path must be outside the repository")
    return requested
