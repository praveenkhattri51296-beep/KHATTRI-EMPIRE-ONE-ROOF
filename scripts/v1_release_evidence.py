#!/usr/bin/env python3
"""Eight release-evidence checkpoints; not a publisher, runner or health probe.

The dashboard only reads one private local review receipt and rechecks its
bindings. An agent may record fresh Master observations and run the fixed
regression profile in an isolated development checkout. Local evidence cannot
clear any of the six external release checkpoints, even if a file claims it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import v1_delete_audit
from autopilot.safety import stop_requested
from tools.build_laptop_kit import MIRRORED_POLICY_RELS

ROOT = Path(__file__).resolve().parents[1]
KIT = "kit-source-v11.23"
RECEIPT = Path("reports/v1-release-evidence.json")
SCHEMA = "v1-local-release-evidence-v1"
PROFILE = "v1-offline-predeploy-v1"
# Raised to fit the owner-selected CH2 EP01 evidence PNGs (up to ~11MB each,
# ~145MB tree). Caps bound digest work, not trust.
MAX_FILE = 12_000_000
MAX_BYTES = 220_000_000
MAX_FILES = 1200
MAX_AGE = timedelta(hours=24)
SHA256 = re.compile(r"[a-f0-9]{64}\Z")
UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)\Z")
CHECKS = (
    ("exact_master_and_policy_mirrors", "Exact Master & kit policies", "Local review needed", "predeploy"),
    ("local_predeploy_regression_baseline", "Local predeploy regression", "Local review needed", "predeploy"),
    ("exact_head_trusted_scope", "Exact-head trusted scope", "Independent exact-head scope check needed", "predeploy"),
    ("exact_head_hosted_ci", "Exact-head hosted CI", "Current required hosted checks needed", "predeploy"),
    ("reviewed_unattended_publisher", "Reviewed unattended publisher", "One shared dispatch authority across root and kit is unverified", "predeploy"),
    ("exact_signed_scope_asset_rights_qc_and_provider_binding", "Exact signed scope, assets & account", "Signed scope, rights, QC and provider/account evidence needed", "predeploy"),
    ("pinned_native_one_tap_and_rollback_proof", "Native One-Tap & rollback", "Pinned Windows run and rollback proof needed", "predeploy"),
    ("verified_cutover_and_24x7_operation", "Cutover & 24×7 operation", "Live cutover and sustained observation needed", "post_cutover"),
)
TEST_MODULES = tuple(f"tests/test_{name}.py" for name in (
    "v1_delete_audit", "command_gate", "toonbaazi", "analytics_import_safety", "kit_v1123",
    "kit_v1123_loop", "core_supervisor_autoheal", "guardian_retry_policy", "telegram_status_notifier",
    "ch1_launch_schedule_gate", "ch1_owner_receipt_gate", "laptop_bridge_contract",
    "owner_intervention_gate", "disaster_recovery_drill", "repository_hygiene", "config_safety",
    "unattended_safety_gate", "scoped_pr_validation", "main_scoped_audit", "operations",
    "control_plane", "cycle_process_safety", "fail_closed_regressions", "ch1_dispatch_continuity_gate",
    "dashboard_ch1_quickstart", "live_status_truth_safety", "phone_pwa_bridge_v1139", "v1140_extreme_core",
    "v1_release_evidence", "system_manifest", "auto_updater_discovery", "heartbeat_watchdog_v1140",
    "run_bounded_tests", "validate_project", "ch2_plan_continuity",
    "safe_improvement_runner", "resume_ledger_gate", "v1_vision_prep", "snapshot_budget_gate",
    "autonomy_control_gate", "bridge_device_agent_safety", "trinetra_sovereign_mesh_gate", "supreme_v1_naming",
    "dashboard_cycle_regressions", "free_local_preflight",
))
EXPECTED_SKIPS = frozenset({
    ("test_kit_v1123", "test_scripts_match_v1121_baseline_or_explicitly_pinned_drift"),
    ("test_core_supervisor_autoheal", "test_owner_death_drains_child_and_grandchild_not_an_unrelated_python"),
})
# Only working-tree source/controls under these existing project paths are read.
# Immutable HEAD is an additional binding, not a claim about the hosted head or
# about datasets, media, recovery archives, deployed files or private state.
SOURCE_DIRS = frozenset({".github", "app", "autopilot", "config", "dashboard", "deployment",
                         KIT, "policy", "scripts", "tests", "tools"})
# Exact existing verifier dependency only: do not scan the mixed bridge archives.
VERIFIER_SOURCE = "bridge/ch1-verifier-v10/verifier.py"
# Exact public planning dependencies of package parity AND CH2 continuity.
# Scripts/dashboard dependencies already fall under SOURCE_DIRS; bind these
# nonrecursive inputs/outputs too, never provider/rights receipt directories.
CH2_PLANNING_SOURCES = frozenset(
    "toonbaazi/production/episodes/tb-s01e01/" + name for name in (
        "active-selection.json", "voice-casting-lock.json", "rights-evidence-intake-board.json",
        "active-scene-board.json", "active-dialogue-cues.json", "active-animatic-plan.json",
        "active-dialogue-timing.json", "active-subtitles.srt", "active-subtitles.json",
        "active-animatic-assets.json", "active-asset-board.json", "active-language-pass.json",
        "active-packaging.json", "active-evidence-readiness.json", "active-table-read-packet.json",
        "active-animatic-retention-packet.json", "ultimate-battle/version-b-event-level.md",
        "review-status.json",
    )) | frozenset({"docs/TOONBAAZI-SERIES-CANON.md",
                    "toonbaazi/characters.json", "toonbaazi/production/receipt-contract.json",
                    "toonbaazi/production/rights-clearance-contract.json"})
SOURCE_FILES = CH2_PLANNING_SOURCES | frozenset({".gitignore", "AGENTS.md", "CLAUDE.md", "main.py",
                          "live-status.html", "manifest.json", "requirements-render.txt",
                          VERIFIER_SOURCE})
PRIVATE_PARTS = frozenset({".git", ".secure", "credentials", "private-vault", "personal-vault", "runtime",
                           "trading", "09-version-history", "google_drive", "dropbox"})


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _stamp(info: os.stat_result, kind) -> tuple:
    if (not kind(info.st_mode) or not info.st_ino or getattr(info, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
        raise ValueError("unsafe_evidence_path")
    if kind is stat.S_ISREG and info.st_nlink != 1:
        raise ValueError("linked_evidence_file")
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _plain_dirs(directory: Path) -> None:
    if (not directory.is_absolute() or ".." in directory.parts or directory.drive.startswith("\\\\")):
        raise ValueError("nonlocal_evidence_path")
    for piece in (*reversed(directory.parents), directory):
        _stamp(piece.lstat(), stat.S_ISDIR)


def _read(path: Path, cap: int) -> tuple[bytes, tuple]:
    _plain_dirs(path.parent)
    info = path.lstat()
    before = _stamp(info, stat.S_ISREG)
    if not 0 <= info.st_size <= cap:
        raise ValueError("evidence_size_limit")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        opened_stamp = _stamp(opened, stat.S_ISREG)
        # CPython on Windows can report different ctime on path and fd.
        if (opened_stamp[:5] != before[:5] or
                getattr(opened, "st_birthtime_ns", opened.st_ctime_ns) != getattr(info, "st_birthtime_ns", info.st_ctime_ns)):
            raise ValueError("evidence_changed_during_open")
        raw = stream.read(cap + 1)
        if len(raw) != before[3] or _stamp(os.fstat(stream.fileno()), stat.S_ISREG) != opened_stamp:
            raise ValueError("evidence_changed_during_read")
    _plain_dirs(path.parent)
    if _stamp(path.lstat(), stat.S_ISREG) != before:
        raise ValueError("evidence_changed_during_readback")
    return raw, before


def _object(raw: bytes) -> dict:
    def unique(pairs):
        doc = dict(pairs)
        if len(doc) != len(pairs):
            raise ValueError("duplicate_evidence_key")
        return doc

    def reject(_):
        raise ValueError("non_json_evidence")

    def finite(raw_number):
        number = float(raw_number)
        if not math.isfinite(number):
            raise ValueError("non_json_evidence")
        return number

    doc = json.loads(raw, object_pairs_hook=unique, parse_constant=reject, parse_float=finite)
    if type(doc) is not dict:
        raise ValueError("evidence_object_required")
    return doc


def _instant(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not UTC.fullmatch(raw):
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _age(raw: object, now: datetime) -> str:
    at = _instant(raw)
    if at is None or at > now:
        return "TIME_UNCONFIRMED"
    return "STALE" if now - at > MAX_AGE else "CURRENT"


def _recheck_file_stamps(reads: list[tuple[Path, tuple]]) -> None:
    for path, stamp in reads:
        _plain_dirs(path.parent)
        if _stamp(path.lstat(), stat.S_ISREG) != stamp:
            raise ValueError("evidence_inputs_changed")


def _mirror_observation(root: Path) -> tuple[str, dict, list[tuple[Path, tuple]]]:
    observations, reads = {}, []
    for rel in MIRRORED_POLICY_RELS:
        source, mirror = root / rel, root / KIT / "app" / rel
        raw, source_stamp = _read(source, 128_000)
        mirrored, mirror_stamp = _read(mirror, 128_000)
        if raw != mirrored:
            raise ValueError("policy_mirror_drift")
        _object(raw)  # Two identical malformed policies do not count as a match.
        observations[rel] = raw
        reads.extend(((source, source_stamp), (mirror, mirror_stamp)))
    _, pin, _, _ = v1_delete_audit._rules(_object(observations[v1_delete_audit.CONTRACT]),
                                           _object(observations[v1_delete_audit.RETENTION]))
    _recheck_file_stamps(reads)
    digest = _sha(json.dumps({k: _sha(v) for k, v in observations.items()}, sort_keys=True).encode())
    return digest, pin, reads


def _git_inventory(root: Path) -> tuple[bytes, tuple[str, ...]]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0",
               GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0")

    def git(*args):
        return subprocess.run(["git", "--no-optional-locks", *args], cwd=root, env=env,
                              check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5).stdout

    if Path(os.fsdecode(git("rev-parse", "--show-toplevel").rstrip(b"\r\n"))) != root:
        raise ValueError("not_exact_checkout")
    head = git("rev-parse", "--verify", "HEAD").strip()
    if not re.fullmatch(rb"[a-f0-9]{40}", head):
        raise ValueError("head_unconfirmed")
    raw = git("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *sorted(SOURCE_DIRS | SOURCE_FILES))
    if len(raw) > 256_000:
        raise ValueError("source_inventory_limit")
    names = sorted({os.fsdecode(part) for part in raw.split(b"\0") if part})
    if not names or len(names) > MAX_FILES:
        raise ValueError("source_inventory_limit")
    scoped = []
    for name in names:
        parts = name.split("/")
        if any(not part or part in (".", "..") or "\\" in part or ":" in part for part in parts):
            raise ValueError("unsafe_source_name")
        # Skip known private prefixes and intake filenames before any content read.
        if any(part.casefold() in PRIVATE_PARTS or part.startswith(".env") for part in parts):
            continue
        if (parts[-1] == "credentials.json" or parts[-1].startswith("tokens-") or
                Path(name).suffix.lower() in {".key", ".pem", ".p12", ".pfx", ".zip", ".db", ".log"}):
            continue
        if name in SOURCE_FILES or len(parts) > 1 and parts[0] in SOURCE_DIRS:
            scoped.append(name)
    return head, tuple(scoped)


def _source_fingerprint(root: Path) -> str:
    _plain_dirs(root)
    head, names = _git_inventory(root)
    if not (set(TEST_MODULES) | CH2_PLANNING_SOURCES | {"main.py", VERIFIER_SOURCE}) <= set(names):
        raise ValueError("predeploy_profile_incomplete")
    digest = hashlib.sha256(PROFILE.encode() + b"\0" + head)
    receipts, size = [], 0
    for name in names:
        path = root / name
        raw, stamp = _read(path, min(MAX_FILE, MAX_BYTES - size))
        size += len(raw)
        digest.update(b"\0" + os.fsencode(name) + b"\0" + hashlib.sha256(raw).digest())
        receipts.append((path, stamp))
    if _git_inventory(root) != (head, names):
        raise ValueError("source_inventory_changed")
    _recheck_file_stamps(receipts)
    return digest.hexdigest()


def _read_receipt(root: Path) -> tuple[dict, str | None, tuple | None]:
    try:
        raw, stamp = _read(root / RECEIPT, 8192)
        doc = _object(raw)
        if (set(doc) != {"schema", "master", "regression"} or doc["schema"] != SCHEMA
                or any(row is not None and type(row) is not dict for row in (doc["master"], doc["regression"]))):
            return {}, "EVIDENCE_INVALID", None
        return doc, None, stamp
    except FileNotFoundError:
        return {}, "NOT_REPORTED", None
    except (OSError, ValueError, RecursionError):
        return {}, "EVIDENCE_INVALID", None


def _local_states(root: Path, snapshot: tuple[dict, str | None, tuple | None], now: datetime) -> tuple[str, str]:
    receipt, issue, _ = snapshot
    if issue:
        return issue, issue
    master, regression = (receipt[key] for key in ("master", "regression"))
    master_state = regression_state = "NOT_REPORTED"
    mirrors_read = []
    if master is not None:
        master_state = _age(master.get("observed_utc"), now)
        if master_state == "CURRENT":
            try:
                mirrors, pin, mirrors_read = _mirror_observation(root)
                if (set(master) != {"observed_utc", "mirrors_sha256", "master_export_sha256"}
                        or master["mirrors_sha256"] != mirrors or master["master_export_sha256"] != pin["export_sha256"]):
                    raise ValueError("master_or_mirrors_changed")
                master_state = "VERIFIED"
            except (KeyError, OSError, ValueError, RecursionError):
                master_state = "MASTER_OR_POLICY_DRIFT"
    if regression is not None:
        regression_state = _age(regression.get("observed_utc"), now)
        if regression_state == "CURRENT":
            fingerprint = regression.get("source_sha256")
            if (set(regression) != {"profile", "observed_utc", "source_sha256", "passed"}
                    or regression["profile"] != PROFILE or type(regression["passed"]) is not bool
                    or not isinstance(fingerprint, str) or not SHA256.fullmatch(fingerprint)):
                regression_state = "EVIDENCE_INVALID"
            else:
                try:
                    regression_state = ("SOURCE_DRIFT" if _source_fingerprint(root) != fingerprint else
                                        "VERIFIED" if regression["passed"] else "REGRESSION_NOT_PASSED")
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                    regression_state = "SOURCE_UNAVAILABLE"
    if _read_receipt(root) != snapshot:
        return "EVIDENCE_CHANGED", "EVIDENCE_CHANGED"
    if master_state == "VERIFIED":
        try:
            _recheck_file_stamps(mirrors_read)
        except (OSError, ValueError):
            master_state = "MASTER_OR_POLICY_DRIFT"
    return master_state, regression_state


def review(root: Path = ROOT, *, now: datetime | None = None) -> dict:
    """Current local evidence only. Never contacts a provider, starts a job or writes."""
    snapshot = _read_receipt(root)
    states = _local_states(root, snapshot, now if now is not None else datetime.now(timezone.utc))
    # Recheck age after all reads so a slow check does not extend a receipt's life.
    final_now = now if now is not None else datetime.now(timezone.utc)
    receipt = snapshot[0]
    states = tuple((_age(receipt[key]["observed_utc"], final_now) if state == "VERIFIED" else state)
                   for key, state in zip(("master", "regression"), states))
    states = tuple("VERIFIED" if state == "CURRENT" else state for state in states)
    rows = [{"id": key, "label": label, "phase": phase,
             "state": states[i] if i < len(states) else "EXTERNAL_NOT_VERIFIED", "next": reason}
            for i, (key, label, reason, phase) in enumerate(CHECKS)]
    required = [row for row in rows if row["phase"] == "predeploy"]
    verified = sum(row["state"] == "VERIFIED" for row in rows)
    state_counts = {}
    for row in rows:
        state_counts[row["state"]] = state_counts.get(row["state"], 0) + 1
    # This denominator is the fixed evidence checklist, not feature completion.
    # Explicit zero coverage is measurable even when legacy percent is null.
    measurement = {"id": "v1_release_evidence_coverage", "verified": verified,
                   "required": len(rows), "not_verified": len(rows) - verified,
                   "percent": 100 * verified / len(rows), "state_counts": state_counts,
                   "functionality_completion_percent": None,
                   "definition": "Verified current release-evidence checkpoints / required checkpoints; not functionality or test-pass percentage"}
    return {"scope": "release_evidence_coverage", "verified": verified, "total": len(rows),
            "measurement": measurement,
            "percent": 100 * verified / len(rows) if verified else None, "checkpoints": rows,
            "deployment_precheck": {"state": "HOLD", "required": len(required),
                                    "verified": sum(row["state"] == "VERIFIED" for row in required)},
            "publish_authorized": False, "one_tap": "HOLD", "live_operation_verified": False}


def _profile_passed(report: bytes) -> bool:
    names = {Path(rel).stem for rel in TEST_MODULES}
    document = ElementTree.fromstring(report)
    if document.tag not in {"testsuites", "testsuite"}:
        return False
    # Traverse only a recognized JUnit tree. A testcase embedded in output or
    # metadata is data, not execution evidence, even if its module name matches.
    children = {
        "testsuites": {"testsuite"},
        "testsuite": {"testsuite", "testcase", "properties", "system-out", "system-err"},
        "testcase": {"skipped", "failure", "error", "properties", "system-out", "system-err"},
        "properties": {"property"},
        "property": set(), "system-out": set(), "system-err": set(),
        "skipped": set(), "failure": set(), "error": set(),
    }
    if any(node.tag not in children or any(child.tag not in children[node.tag] for child in node)
           for node in document.iter()):
        return False
    # Collection/setup failures may be recorded outside individual test cases.
    if any(True for _ in document.iter("failure")) or any(True for _ in document.iter("error")):
        return False
    for suite in document.iter():
        if suite.tag not in {"testsuites", "testsuite"}:
            continue
        for field in ("errors", "failures"):
            value = suite.attrib.get(field, "0")
            if not re.fullmatch(r"0+", value):
                return False
    ran, seen = set(), set()
    for case in document.iter("testcase"):
        identity = (case.attrib.get("classname", ""), case.attrib.get("name", ""))
        if not all(identity) or identity in seen:
            return False
        seen.add(identity)
        parts = identity[0].split(".")
        if parts[0] == "tests":
            parts = parts[1:]
        if not parts or parts[0] not in names:
            return False
        module = parts[0]
        # Only standard direct JUnit children are observations we understand.
        # Unknown outcomes or status elements hidden inside output cannot count
        # as successful tests. Pytest emits output/properties as direct children.
        allowed = {"skipped", "failure", "error", "system-out", "system-err", "properties"}
        if any(child.tag not in allowed for child in case):
            return False
        statuses = [node for node in case.iter() if node is not case
                    and node.tag in {"skipped", "failure", "error"}]
        if (len(statuses) > 1 or any(node not in list(case) for node in statuses)
                or case.find("failure") is not None or case.find("error") is not None):
            return False
        if case.find("skipped") is None:
            ran.add(module)
        elif (module, case.attrib.get("name")) not in EXPECTED_SKIPS:
            return False
    return ran == names


def _profile_failure_modules(report: bytes) -> list[str]:
    """Only fixed profile module identifiers; never forward raw test output."""
    document = ElementTree.fromstring(report)
    known = {Path(rel).stem for rel in TEST_MODULES}
    failed = set()
    for case in document.iter('testcase'):
        if case.find('failure') is None and case.find('error') is None:
            continue
        parts = case.attrib.get('classname', '').split('.')
        if parts and parts[0] == 'tests':
            parts = parts[1:]
        if parts and parts[0] in known:
            failed.add(parts[0])
    return sorted(failed)


def _profile_stopped(root: Path) -> bool:
    return stop_requested(root)[0]


def _run_profile(root: Path) -> bool:
    # Reuse the existing queue's credential-stripping child environment instead
    # of maintaining a second broad environment policy for unattended checks.
    from scripts.safe_improvement_runner import _task_environment
    if _profile_stopped(root):
        return False
    env = _task_environment()
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1")
    with tempfile.TemporaryDirectory(prefix="v1-regressions-") as tmp:
        report = Path(tmp).resolve() / "results.xml"
        try:
            result = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider",
                                     "--junitxml", str(report), *TEST_MODULES],
                                    cwd=root, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
            raw = _read(report, MAX_FILE)[0]
            passed = not _profile_stopped(root) and result.returncode == 0 and _profile_passed(raw)
            if not passed:
                modules = _profile_failure_modules(raw)
                print("V1_PROFILE_NOT_PASSED modules=" + (','.join(modules) if modules else 'unclassified_or_contract_hold'))
            return passed
        except (OSError, ValueError, ElementTree.ParseError, subprocess.TimeoutExpired):
            print("V1_PROFILE_NOT_PASSED reason=execution_or_report_unavailable")
            return False


def _record(root: Path, metadata: dict, exported: bytes) -> dict:
    """Agent-only. Invoke only in a trusted, isolated development checkout."""
    started = datetime.now(timezone.utc)
    at = _instant(metadata.get("observed_utc"))
    modified = _instant(metadata.get("modified_time"))
    master = regression = None
    mirrors_read = []
    try:
        mirrors, pin, mirrors_read = _mirror_observation(root)
        if (at is not None and modified is not None and modified <= at
                and _age(metadata["observed_utc"], started) == "CURRENT" and v1_delete_audit._version(metadata.get("version"))
                and v1_delete_audit.verify_source(pin, metadata, exported)):
            master = {"observed_utc": at.isoformat(), "mirrors_sha256": mirrors,
                      "master_export_sha256": pin["export_sha256"]}
    except (OSError, ValueError, RecursionError):
        pass  # Withdraw the old Master observation, but the test evidence is independent.
    try:
        before = _source_fingerprint(root)
        passed = _run_profile(root)
        finished = datetime.now(timezone.utc)
        if finished >= started and _source_fingerprint(root) == before:
            regression = {"profile": PROFILE, "observed_utc": finished.isoformat(), "source_sha256": before,
                          "passed": passed}
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        pass  # No old pass carried forward at record time.
    if master is not None:
        try:
            _recheck_file_stamps(mirrors_read)
            if _age(master["observed_utc"], datetime.now(timezone.utc)) != "CURRENT":
                master = None
        except (OSError, ValueError):
            master = None
    return {"schema": SCHEMA, "master": master, "regression": regression}


def _store(root: Path, receipt: dict) -> None:
    if stop_requested(root)[0]:
        raise ValueError("STOP active")
    path = root / RECEIPT
    _plain_dirs(root)
    path.parent.mkdir(exist_ok=True, mode=0o700)
    _plain_dirs(path.parent)
    try:
        _stamp(path.lstat(), stat.S_ISREG)
    except FileNotFoundError:
        pass
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".v1-release-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(receipt, out, sort_keys=True, allow_nan=False)
            out.write("\n")
        if stop_requested(root)[0]:
            raise ValueError("STOP active")
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record-local", action="store_true", help="Agent-only: use the fixed local regression profile")
    parser.add_argument("--master-export", type=Path, help="Exact previously observed text/plain bytes; not committed")
    parser.add_argument("--master-metadata", type=Path, help="Exact provider observation with observed UTC; not committed")
    args = parser.parse_args(argv)
    if args.record_local != bool(args.master_export and args.master_metadata) or (
            not args.record_local and (args.master_export or args.master_metadata)):
        parser.error("recording requires both read-only Master artifacts")
    if args.record_local:
        try:
            observation = _object(_read(args.master_metadata.absolute(), 8192)[0])
            exported = _read(args.master_export.absolute(), 64_000)[0]
            _store(ROOT, _record(ROOT, observation, exported))
        except (OSError, ValueError, RuntimeError, KeyError, RecursionError, subprocess.SubprocessError):
            print("V1_EVIDENCE_RECORD_REFUSED: source or local evidence could not be verified", file=sys.stderr)
            return 1
    result = review(ROOT)
    print(json.dumps(result, sort_keys=True))
    return 2  # Review only; never a GO signal even if every available local check passes.


if __name__ == "__main__":
    raise SystemExit(main())
