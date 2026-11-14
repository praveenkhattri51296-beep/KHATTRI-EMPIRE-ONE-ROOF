#!/usr/bin/env python3
"""Build a deterministic SHA-256 manifest for bounded CI status inputs."""
import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

try:
    from scripts import snapshot_budget_gate
except ModuleNotFoundError:
    import snapshot_budget_gate

ROOT = Path(__file__).resolve().parents[1]
FIXED = [
    ROOT / "config/retention-policy.json",
    ROOT / "state/rights-manifest.json",
    ROOT / "state/toonbaazi-development.json",
]
CONTINUITY_INPUTS = [ROOT / "state/agent-resume-ledger.json", ROOT / "config/canon-continuity-registry.json", ROOT / "config/ch1-subline-canon.json", ROOT / "state/tracked-archive-provenance-2026-11-13.json"]
MAX_CONTINUITY_BYTES = 200_000


def candidates():
    return sorted(set((ROOT / "reports").glob("*.json")) | set(FIXED), key=lambda p: p.as_posix())


def build():
    failures = []
    files = []
    paths = candidates()
    if len(paths) > 256:
        failures.append("too many artifact inputs")
        paths = []
    for path in paths:
        if not path.is_file() or path.is_symlink() or path.parent.is_symlink() or path.stat().st_size > 2_000_000:
            failures.append("missing or unsafe artifact input: " + path.relative_to(ROOT).as_posix())
            continue
        resolved = path.resolve()
        if ROOT not in resolved.parents:
            failures.append("artifact input escapes repository: " + path.as_posix())
            continue
        data = path.read_bytes()
        files.append({
            "path": path.relative_to(ROOT).as_posix(),
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        })
    continuity_inputs = []
    for path in CONTINUITY_INPUTS:
        if path.is_symlink() or path.parent.is_symlink() or not path.is_file() or path.stat().st_size > MAX_CONTINUITY_BYTES:
            failures.append("missing, unsafe or oversized continuity input: " + path.relative_to(ROOT).as_posix())
            continue
        data = path.read_bytes()
        continuity_inputs.append({"path": path.relative_to(ROOT).as_posix(), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    return {
        "version": 1,
        "name": "ULTIMATE EXTREME GOD-TIER — Status Proof Manifest",
        "ok": not failures,
        # PR workflows check out the authorized head, whereas GITHUB_SHA may
        # refer to GitHub's synthetic merge commit instead of that checkout.
        "commit": os.environ.get("OWNER_VALIDATION_HEAD") or os.environ.get("GITHUB_SHA") or None,
        "run_id": os.environ.get("GITHUB_RUN_ID") or None,
        "algorithm": "sha256",
        "files": files,
        "continuity_input_digests": continuity_inputs,
        "failures": failures,
        "truth": "This manifest binds bounded job-controlled status inputs and hashes continuity inputs. The current workflow uploads no status artifact; the redacted scan summary does not authenticate owner/external evidence or grant mutation authority."
    }


def write_output(path, payload):
    """Write a bounded manifest via a same-directory temporary file; never overwrite inputs."""
    if len(payload) > 2_000_000:
        raise ValueError('manifest output exceeds limit')
    path = Path(os.path.abspath(path))
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError('symlinked output path')
    if path in candidates() or path in CONTINUITY_INPUTS or path in FIXED or (path.parent == ROOT / 'reports' and path.suffix == '.json'):
        raise ValueError('output overlaps manifest input')
    # Reserve the full temporary output and final output, not just their difference.
    if path.is_relative_to(ROOT):
        _, failures = snapshot_budget_gate.evaluate(ROOT, reserve_bytes=max(len(payload) * 2, 1),
                                                     reserve_files=2, reserve_largest_file_bytes=max(len(payload), 1))
        if failures:
            raise ValueError('snapshot reservation failed')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.status-proof-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as output:
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        # Linking creates the final name atomically and fails if it already exists.
        os.link(tmp, path, follow_symlinks=False)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    report = build()
    if args.output and report['ok']:
        try:
            write_output(args.output, (json.dumps(report, indent=2) + "\n").encode('utf-8'))
        except (OSError, ValueError):
            report['ok'] = False
            report['failures'].append('manifest output unavailable or unsafe')
    print(json.dumps(report, indent=2))
    if not args.verify and not args.output:
        parser.error("use --verify or --output")
    return 1 if not report["ok"] else 0


if __name__ == "__main__":
    sys.exit(main())
