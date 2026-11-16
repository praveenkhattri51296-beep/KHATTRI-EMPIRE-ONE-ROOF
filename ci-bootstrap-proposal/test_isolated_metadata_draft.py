#!/usr/bin/env python3
"""Test the unapplied PR #73 metadata draft in a constrained synthetic root.

By default, only six explicitly named working files whose bytes match trusted
base metadata and the pinned local draft are read. With --full-current-tree,
only the trusted scoped current-HEAD blobs are materialized after checking the
HEAD/base tree metadata and known protected aliases. No historical-version,
protected or instruction-file blobs, tokens or cloud data are copied. The
child runs in Linux user/mount/network namespaces and a temporary chroot.
This is a test fixture, not an approval, hosted CI result or production sandbox.
"""
from __future__ import annotations

import ast
import hashlib
import os
import re
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.test_guardian_fixtures import read_exact  # noqa: E402

BASE = "e881ac15e04655d2e4cf9601bc1e523a503e5cb4"
HEAD = "90204b24939c993d30f759ae7ab44e0458db96dc"
BRANCH = "arena/4d8f4850-youtube-uploader"
DRAFT = "ci-bootstrap-proposal/PR73-METADATA-ONLY-OWNER-RECONCILED-DRAFT.patch"
DRAFT_SHA256 = "cdbe3ff0cefa04b598b300e062b67edd855f5582acc405aa4681bbdb49a1aaf3"
FILES = (
    ".github/workflows/control-plane.yml",
    "scripts/scoped_pr_validation.py",
    "tests/test_scoped_pr_validation.py",
    "docs/scoped-pr-validation.md",
    "scripts/owner_validation_authorization.py",
    "scripts/protected_checkout_scope.py",
)
SAFE_ENV = {
    "PATH": os.defpath, "HOME": "/tmp", "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
    "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1",
    "GIT_NO_REPLACE_OBJECTS": "1", "GIT_OPTIONAL_LOCKS": "0",
}

# The larger explicit selection matches test_metadata_proposal.py, not test
# discovery. Even the full mode runs only inside the temporary isolated root.
FULL_TESTS = (
    "test_ch1_owner_receipt_gate", "test_ch1_receipt_path_safety", "test_command_gate",
    "test_control_plane", "test_dashboard_cycle_regressions", "test_fail_closed_regressions",
    "test_operations", "test_owner_validation_authorization", "test_scoped_pr_validation",
    "test_ci_checkout_scope.CICheckoutScopeTests.test_main_full_audit_fails_before_any_checkout_or_api_call",
    "test_ci_checkout_scope.CICheckoutScopeTests.test_owner_authorized_checkout_has_full_history_and_exact_event_head",
    "test_ci_checkout_scope.CICheckoutScopeTests.test_precheckout_guard_and_postcheckout_live_binding_are_both_required",
    "test_ci_checkout_scope.CICheckoutScopeTests.test_precheckout_guard_accepts_only_exact_owner_delegation",
    "test_ci_checkout_scope.CICheckoutScopeTests.test_no_artifact_upload_and_no_post_checkout_git_transport",
    "test_owner_doctor.OwnerDoctorTests.test_status_attestation_requires_fail_closed_same_step_wiring_and_no_upload",
    "test_control_plane_coverage_gate.ControlPlaneCoverageGateTests.test_both_lanes_have_independent_bounded_timeouts",
    "test_control_plane_coverage_gate.ControlPlaneCoverageGateTests.test_meta_gate_with_nonprotected_synthetic_queue",
    "test_validate_project.ProjectValidationTests.test_local_steps_cover_workflow_python_commands_in_order",
    "test_unattended_safety_gate",
)

# Written only into the fixture. The two checks below are smoke checks, not a
# general proof that the isolation would contain malicious code.
HARNESS = r'''import contextlib, errno, io, os, re, socket, unittest
from pathlib import Path
if Path("/home/user/youtube-uploader").exists() or Path("/proc/self/root/home/user/youtube-uploader").exists():
    raise SystemExit("repository visible in fixture")
if Path("/src/.git").exists():
    raise SystemExit("unexpected git checkout in fixture")
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.settimeout(2)
try:
    result = s.connect_ex(("192.0.2.1", 443))
finally:
    s.close()
if result not in {errno.ENETUNREACH, errno.ENETDOWN, errno.EHOSTUNREACH, errno.EADDRNOTAVAIL}:
    raise SystemExit("external network isolation not confirmed")
selection = os.environ["FIXTURE_SELECTION"]
if selection == "full-current-tree":
    names = FULL_TEST_NAMES
    expected = 138
elif selection == "targeted":
    names = ("tests.test_scoped_pr_validation.Pr73MetadataOnlyTests",)
    expected = 11
else:
    raise SystemExit("unexpected fixture selection")
suite = unittest.defaultTestLoader.loadTestsFromNames(names)
if suite.countTestCases() != expected:
    raise SystemExit("unexpected test selection")
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=1).run(suite)
for test, trace in result.failures + result.errors:
    print("FAILED:", test.id())
    kind = re.match(r"(?:[A-Za-z_]\w*\.)*[A-Za-z_]\w*(?:Error|Failure|Exception)(?=:|$)", trace.splitlines()[-1])
    if kind:
        print("ERROR TYPE:", kind.group(0))
for test, _ in result.skipped:
    print("SKIPPED:", test.id())
print(f"Fixture result: {result.testsRun} tests, {len(result.failures)} failures, {len(result.errors)} errors, {len(result.skipped)} skipped.")
if not result.wasSuccessful() or result.skipped or result.testsRun != expected:
    raise SystemExit(1)
print("Fixture checked repository invisibility and an unreachable external network route.")
'''

# All mounts occur inside the new mount namespace and target only the new
# temporary root. /usr is read-only; /dev/null supports subprocess.DEVNULL,
# and /dev/urandom is needed by synthetic Git repositories. After entering the
# chroot, drop capabilities and prohibit new privileges.
SANDBOX = r'''set -eu
root="$1"
mount --make-rprivate /
mount --bind /usr "$root/usr"
mount -o remount,bind,ro "$root/usr"
mount --bind /dev/null "$root/dev/null"
mount --bind /dev/urandom "$root/dev/urandom"
mount -o remount,bind,ro "$root/dev/urandom"
exec /usr/sbin/chroot "$root" /usr/bin/setpriv --bounding-set=-all --inh-caps=-all --ambient-caps=-all --no-new-privs /usr/bin/env -i PATH=/usr/bin:/bin HOME=/tmp TMPDIR=/tmp PYTHONPATH=/src:/src/tests PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 FIXTURE_SELECTION="$2" /usr/bin/python3 -B /src/run_isolated.py
'''


def git(*args: str) -> bytes:
    result = subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
                             "-c", "core.hooksPath=/dev/null", *args], cwd=ROOT, env=SAFE_ENV,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=15, check=False)
    if result.returncode:
        raise RuntimeError("local current-tree Git input unavailable")
    return result.stdout


def tree_entries(commit: str, names: tuple[str, ...]) -> dict[str, tuple[str, str, str]]:
    result = {}
    for item in git("ls-tree", "-r", "-z", commit, "--", *names).split(b"\0"):
        if not item:
            continue
        metadata, name = item.split(b"\t", 1)
        path = name.decode("utf-8")
        if path in result:
            raise RuntimeError("ambiguous tree metadata")
        mode, kind, oid = metadata.decode("ascii").split()
        result[path] = (mode, kind, oid)
    if set(result) != set(names):
        raise RuntimeError("tree metadata incomplete")
    return result


def blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


def full_current_inputs() -> tuple[tuple[str, ...], dict[str, tuple[str, str, str]]]:
    # Parse only the trusted-base-verified verifier, never execute a PR file.
    verifier = "scripts/scoped_pr_validation.py"
    verifier_data = read_exact(ROOT, verifier)
    identity = tree_entries(BASE, (verifier,))[verifier]
    if identity != ("100644", "blob", blob_id(verifier_data)):
        raise RuntimeError("trusted verifier bytes changed")
    module = ast.parse(verifier_data)

    def literal_set(name: str) -> set[str]:
        nodes = [node for node in module.body if isinstance(node, ast.Assign)
                 and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                 and node.targets[0].id == name]
        if len(nodes) != 1:
            raise RuntimeError("unexpected scoped policy")
        call = nodes[0].value
        if (not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name)
                or call.func.id != "frozenset" or len(call.args) != 1 or call.keywords):
            raise RuntimeError("unexpected scoped policy")
        value = ast.literal_eval(call.args[0])
        if type(value) is not set or any(type(item) is not str or not re.fullmatch(r"[A-Za-z0-9._/ -]+", item)
                                         or item.startswith("/") or ".." in Path(item).parts for item in value):
            raise RuntimeError("unexpected scoped path")
        return value

    scoped = literal_set("SCOPED_PATHS")
    excluded = literal_set("EXCLUDED_PATHS")
    if (len(scoped) != 55 or scoped & excluded or {"AGENTS.md", "CLAUDE.md"} & scoped
            or not set(FILES) <= scoped):
        raise RuntimeError("unexpected scoped policy")
    names = tuple(sorted(scoped | excluded))
    base = tree_entries(BASE, names)
    head = tree_entries(HEAD, names)
    if base != head:
        raise RuntimeError("scoped or excluded current-tree metadata differs from trusted base")
    protected_ids = {head[name][2] for name in excluded}
    for name in scoped:
        mode, kind, oid = head[name]
        if kind != "blob" or mode not in {"100644", "100755"} or oid in protected_ids:
            raise RuntimeError("unsafe scoped current-tree metadata")
    return tuple(sorted(scoped)), head


def main() -> int:
    if not sys.platform.startswith("linux"):
        raise RuntimeError("Linux isolation primitives are unavailable")
    if (git("branch", "--show-current").strip().decode() != BRANCH
            or git("rev-parse", "HEAD").strip().decode() != HEAD):
        raise RuntimeError("branch or candidate head changed")
    args = sys.argv[1:]
    if args == []:
        selection = "targeted"
    elif args == ["--full-current-tree"]:
        selection = "full-current-tree"
    else:
        raise RuntimeError("unsupported fixture arguments")
    draft = read_exact(ROOT, DRAFT)
    if hashlib.sha256(draft).hexdigest() != DRAFT_SHA256:
        raise RuntimeError("draft changed; review required")
    if selection == "targeted":
        names, entries = FILES, tree_entries(BASE, FILES)
    else:
        names, entries = full_current_inputs()

    with tempfile.TemporaryDirectory(prefix="pr73-offline-fixture-") as tmp:
        fs = Path(tmp) / "root"
        source = fs / "src"
        source.mkdir(parents=True, mode=0o700)
        for name in names:
            mode, kind, expected = entries[name]
            if selection == "targeted":
                data = read_exact(ROOT, name)
            else:
                # Only current HEAD paths that matched trusted-base metadata
                # and the known protected-alias check are read as blob bytes.
                size = int(git("cat-file", "-s", HEAD + ":" + name).strip())
                if not 0 <= size <= 2_000_000:
                    raise RuntimeError("current scoped blob exceeds fixture limit")
                data = git("cat-file", "blob", HEAD + ":" + name)
                if len(data) != size:
                    raise RuntimeError("current scoped blob length changed")
            if kind != "blob" or mode not in {"100644", "100755"} or blob_id(data) != expected:
                raise RuntimeError("scoped source differs from trusted-base metadata")
            target = source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            target.chmod(0o755 if mode == "100755" else 0o644)
        for package in ("scripts", "tests"):
            (source / package / "__init__.py").write_text("", encoding="utf-8")
        applied = subprocess.run(["patch", "--batch", "--forward", "-s", "-p1", "-d", str(source)],
                                 input=draft, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 env=SAFE_ENV, timeout=20, check=False)
        if applied.returncode:
            raise RuntimeError("draft did not apply in the fixture")
        (fs / "usr").mkdir()
        (fs / "tmp").mkdir(mode=0o777)
        (fs / "dev").mkdir()
        (fs / "dev/null").touch()
        (fs / "dev/urandom").touch()
        for link, target in (("bin", "usr/bin"), ("lib", "usr/lib"), ("lib64", "usr/lib64")):
            (fs / link).symlink_to(target, target_is_directory=True)
        (source / "run_isolated.py").write_text("FULL_TEST_NAMES = " + repr(FULL_TESTS) + "\n" + HARNESS,
                                                 encoding="utf-8")

        process = subprocess.Popen(
            ["/usr/bin/unshare", "--user", "--map-root-user", "--mount", "--net", "--fork",
             "/bin/bash", "-c", SANDBOX, "fixture", str(fs), selection],
            cwd="/", env={"PATH": os.defpath, "HOME": "/tmp"}, start_new_session=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            out, err = process.communicate(timeout=180 if selection == "full-current-tree" else 60)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate(timeout=5)
            raise RuntimeError("isolated fixture timed out") from None
        print(out, end="")
        print(err, end="", file=sys.stderr)
        if process.returncode:
            raise RuntimeError("isolated proposal fixture failed")
        if git("rev-parse", "HEAD").strip().decode() != HEAD:
            raise RuntimeError("candidate head changed during the fixture")
        total = 138 if selection == "full-current-tree" else 11
        print(f"Unapplied proposal: {total} synthetic tests passed, including the embedded guard.")
        print("Not hosted CI, owner review, protected-data authorization or permission to merge.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"BLOCKED: {exc}; no live controls changed.", file=sys.stderr)
        raise SystemExit(2)
