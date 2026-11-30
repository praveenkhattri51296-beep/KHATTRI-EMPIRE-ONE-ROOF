"""Stage-1 suite runner — wires the kit Stage-1 modules into one report.

Runs, in order, the modules that take Owner-supplied inputs and records a
per-module verdict in ``runtime/stage1-suite.json`` for the worker heartbeat
and ``nightly_status.py`` to surface (Owner review only):

    * ctr_doctor    — needs ``runtime/analytics.json`` (Owner-pasted Studio CSV
                      converted to JSON, or the repo analytics_import shape)
    * igfb_prep     — needs ``runtime/stage1-topics.json`` (``{"topics": [...]}``)
    * exif_scrubber — needs ``runtime/stage1-images/`` (image files to scrub;
                      scrubbed copies land in ``runtime/stage1-scrubbed/``,
                      originals are never touched)
    * pillar_package — needs ``runtime/stage1-ideas.json``
                      (``{"ideas": ["word1 word2 word3", ...]}`` — exactly
                      3 words each); one ``runtime/pillar-package-<slug>.json``
                      per idea
    * tax_reserve   — needs ``runtime/stage1-tax.json``
                      (``{"gross_receipts_inr": ...}``, Owner-typed annual
                      figure); writes ``runtime/tax-reserve-ledger.json``
    * ch2_prep      — needs nothing from the Owner: it quotes the episode
                      boards shipped in the kit (always runs)

Every module is optional: a missing input records ``pending`` with a named
reason instead of failing. The suite runs the local sibling recipes only;
it does not call providers or publish. The topic/idea jobs share a
pending-only writer with V1 One-Tap, which uses the original input and output
names and holds conflicts rather than overwriting. Matching outputs count as
reused only if the same file, input, route and halt checks still pass after
readback. Only an unchanged staged payload is eligible for promotion.
An initial transient read/sharing error can retry the same file twice, with
input identity and halt/route rechecks; an exhausted read does not block the
other recipe. A local render error defers that output slug, not the other
prep. The next pass revalidates the same route before trying it again.
Writes and authorization failures are never retried that way.
Only this pass's own scratch is removed.

v11.16 staggers the run for low-RAM laptops: modules execute sequentially with
a short settle pause between them, and when memory pressure is at/above 85% the
suite enters low-RAM mode — heavy modules whose Owner inputs are present are
deferred honestly (``pending``/``ram_deferred``, inputs untouched, retried next
run) while the lightweight ch2 quote still runs. The ``ram`` block records the
mode, the readings, and every deferral.

Exit code is always 0 when the summary is written (truth lives in the
``state`` field: ``ok`` / ``partial`` / ``pending``); 1 only when the summary
itself cannot be written.

Usage (Owner laptop):
    python -I -B app/scripts/stage1_suite.py
    python -I -B app/scripts/stage1_suite.py --runtime runtime --kit-root .
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType

SCHEMA = "KHATTRI_STAGE1_SUITE_V1"
REPORT_NAME = "stage1-suite.json"
TOPICS_NAME = "stage1-topics.json"
IMAGES_DIR_NAME = "stage1-images"
SCRUBBED_DIR_NAME = "stage1-scrubbed"
MAX_TOPICS_BYTES = 64 * 1024
MAX_TOPICS = 20
STAGGER_SECONDS = 10
LOW_RAM_PCT = 85.0
RAM_WAIT_SECONDS = 60
RAM_MAX_WAITS = 2
# Heavy (spawn-capable) modules and the trigger whose presence means a spawn.
HEAVY_MODULE_INPUTS = {
    "ctr_doctor": "analytics.json",
    "igfb_prep": TOPICS_NAME,
    "exif_scrubber": IMAGES_DIR_NAME,
    "pillar_package": "stage1-ideas.json",
    "tax_reserve": "stage1-tax.json",
}


def clean_path_arg(raw: object) -> str:
    return str(raw or "").strip().strip("\"'")


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except (TypeError, ValueError):
        return "\"<unprintable-path>\""


def _read_json(path: Path, limit: int = 1024 * 1024) -> tuple[object, str]:
    try:
        if path.is_symlink() or not path.is_file():
            return None, "missing"
        if path.stat().st_size > limit:
            return None, "oversized"
        return json.loads(path.read_text(encoding="utf-8")), "ok"
    except (OSError, ValueError):
        return None, "unreadable"


def _run_module(scripts_dir: Path, name: str, args: list[str]) -> tuple[int, str]:
    """Run an isolated-Python sibling without terminal input or output capture."""
    import subprocess

    target = scripts_dir / name
    if target.is_symlink() or not target.is_file():
        return 127, "module_missing_in_kit"
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(target), *args],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=300, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 126, f"module_launch_failed:{type(exc).__name__}"
    # Structured local reports and the actual exit code carry the result.
    # Never buffer arbitrary/private child output merely to retain one line.
    return proc.returncode, "output withheld"


def _run_ctr(scripts_dir: Path, runtime: Path) -> dict:
    verdict: dict = {"module": "ctr_doctor", "state": "pending", "reason": "analytics_missing"}
    analytics = runtime / "analytics.json"
    if analytics.is_symlink() or not analytics.is_file():
        verdict["detail"] = "Owner has not supplied runtime/analytics.json yet"
        return verdict
    code, tail = _run_module(
        scripts_dir, "ctr_doctor.py",
        ["--runtime", str(runtime), "--analytics", str(analytics), "--once"])
    plan, state = _read_json(runtime / "ctr-rescue-plan.json")
    verdict["exit_code"] = code
    verdict["tail"] = tail
    if code != 0 or state != "ok" or not isinstance(plan, dict):
        verdict["state"] = "error"
        verdict["reason"] = "ctr_plan_unreadable"
        return verdict
    verdict["state"] = "ok"
    verdict.pop("reason", None)
    verdict["analytics_state"] = plan.get("analytics_state")
    verdict["videos_evaluated"] = plan.get("videos_evaluated")
    verdict["rescues_needed"] = plan.get("rescues_needed")
    return verdict


def _slug(topic: str) -> str:
    keep = "".join(c.lower() if (c.isascii() and c.isalnum()) else "-" for c in topic.strip())
    keep = "-".join(p for p in keep.split("-") if p)[:40]
    return keep or "topic"


# No work registry or scheduler is created for One-Tap. These are the same
# two input-driven content recipes used by the regular Stage-1 suite.
_CONTENT = {
    "igfb_prep": (TOPICS_NAME, "topics", "igfb-prep", "build_spec", "topics_prepared"),
    "pillar_package": ("stage1-ideas.json", "ideas", "pillar-package", "build_package", "ideas_packaged"),
}
_CONTENT_HALT_FLAGS = (
    "STOP", "PAUSE", "PAUSE.flag", "SECURITY-HALT", "SECURITY-HALT.flag",
    "ROLLBACK-REQUESTED", "ROLLBACK-REQUESTED.flag",
    "RESTART-FOR-UPDATE.flag", "UPDATE-HEALTH-REQUIRED.json", "THROTTLE.flag",
)


def _plain_identity(info, kind):
    if (not kind(info.st_mode) or getattr(info, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
        raise ValueError("unsafe_stage1_entry")
    return info.st_dev, info.st_ino, info.st_mode


def _dir_identity(path: Path) -> tuple:
    if not path.is_absolute() or path.drive.startswith("\\\\") or ".." in path.parts:
        raise ValueError("unsafe_stage1_route")
    return tuple(_plain_identity(p.lstat(), stat.S_ISDIR) for p in (*reversed(path.parents), path))


# The existing Windows startup passes its canonical task path to Stage-1.
# Recognize only the supervisor's established pair, not arbitrary reparse
# points. One-Tap already passes the independently checked physical paths.
_CORE_LIVE_SLOT = r"D:\Khattri-Supreme-V1\CORE-LIVE"


def _native_windows() -> bool:
    return os.name == "nt" and sys.platform == "win32"


def _scheduled_kit_root(root: Path) -> Path:
    if not _native_windows() or root != Path(_CORE_LIVE_SLOT) / "KHATTRI-SUPREME-V1":
        return root

    def junction_id(info):
        if (stat.S_ISDIR(info.st_mode) and getattr(info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
                and getattr(info, "st_reparse_tag", None) == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
                and info.st_ino > 0):
            return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns
        return None

    parent_route = _dir_identity(root.parent)
    entry = root.lstat()
    before = junction_id(entry)
    if before is None:
        _plain_identity(entry, stat.S_ISDIR)  # Reject symlinks and all other reparse points.
        return root
    physical = root.with_name("Khattri-Sovereign-Core-v11")
    if (os.readlink(root).removeprefix("\\\\?\\").casefold() != str(physical).casefold()
            or _dir_identity(physical)[:-1] != parent_route or before != junction_id(root.lstat())):
        raise ValueError("unsafe_canonical_stage1_route")
    return physical


def _file_identity(info, *, cross_view: bool = False, links: int = 1) -> tuple:
    if info.st_nlink != links or info.st_ino <= 0:
        raise ValueError("unconfirmed_stage1_file")
    timestamp = info.st_ctime_ns
    if cross_view and hasattr(info, "st_file_attributes"):
        # CPython's Windows path and descriptor ctime differ from 3.12 on.
        timestamp = getattr(info, "st_birthtime_ns", timestamp)
    return (*_plain_identity(info, stat.S_ISREG), info.st_size, info.st_mtime_ns, timestamp)


def _read_stable_file(path: Path, limit: int) -> tuple[bytes, tuple]:
    info = path.lstat()
    before = _file_identity(info)
    if not 0 < before[3] <= limit:
        raise ValueError("stage1_bytes_out_of_range")
    flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
             | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if _file_identity(opened, cross_view=True) != _file_identity(info, cross_view=True):
            raise ValueError("stage1_file_changed")
        raw = stream.read(limit + 1)
        if (_file_identity(os.fstat(stream.fileno())) != _file_identity(opened) or len(raw) != before[3]
                or _file_identity(path.lstat()) != before):
            raise ValueError("stage1_file_changed")
    return raw, before


def _unique_content_fields(pairs):
    doc = dict(pairs)
    if len(doc) != len(pairs):
        raise ValueError("duplicate_stage1_field")
    return doc


def _content_document(raw: bytes) -> dict:
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_content_fields)
    if not isinstance(doc, dict):
        raise ValueError("stage1_object_required")
    return doc


def _existing_content(path: Path, expected: dict) -> tuple[str, tuple | None]:
    try:
        raw, identity = _read_stable_file(path, MAX_TOPICS_BYTES)
        doc = _content_document(raw)
        stamp = doc.pop("generated_utc", None)
        if (not isinstance(stamp, str) or len(stamp) > 48
                or stamp.endswith(('-00:00', '-0000', '-00'))):
            return "conflict", None
        # ISO parsing normalizes out-of-range offset minutes/seconds. Do not
        # count an ambiguous output as reusable merely because it parses.
        offset = re.search(r'[+-]([0-9]{2})(?::?([0-9]{2}))?(?::?([0-9]{2})(?:\.[0-9]{1,6})?)?$', stamp)
        if offset and (int(offset[1]) > 23 or int(offset[2] or '0') > 59
                       or int(offset[3] or '0') > 59):
            return "conflict", None
        parsed = datetime.fromisoformat(stamp)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return "conflict", None
        # Compare typed JSON (Python dict equality equates false and 0).
        left = json.dumps(doc, sort_keys=True)
        right = json.dumps({k: v for k, v in expected.items() if k != "generated_utc"}, sort_keys=True)
        return ("reused", identity) if left == right else ("conflict", None)
    except FileNotFoundError:
        # A missing destination is safe to try only with create-if-absent.
        return "missing", None
    except (OSError, ValueError, RecursionError):
        return "conflict", None


def _write_pending_content(path: Path, doc: dict, allowed, route) -> str:
    def readback() -> str:
        if not allowed():
            return "held"
        state, seen = _existing_content(path, doc)
        # Count reuse only for the same output generation, with current input
        # and route after the readback, not for a replacement at the same name.
        if state == "reused" and (not allowed() or _file_identity(path.lstat()) != seen):
            return "held"
        return state

    if (state := readback()) != "missing":
        return state
    raw = (json.dumps(doc, sort_keys=True, indent=2) + "\n").encode("utf-8")
    if len(raw) > MAX_TOPICS_BYTES or _dir_identity(path.parent) != route:
        return "held"
    # Stage and close the complete, isolated payload before publication. A
    # name race with another Stage-1 pass never replaces the winner's file.
    fd, scratch = tempfile.mkstemp(prefix=".stage1-", suffix=".tmp", dir=path.parent)
    temporary = Path(scratch)
    staged = None
    linked = False

    def stage_current() -> bool:
        if staged is None or _dir_identity(path.parent) != route:
            return False
        entry = temporary.lstat()
        if not linked:
            return _file_identity(entry) == staged
        # POSIX publication adds exactly one link and changes ctime. Clean up
        # only if those two names are still the expected pair for our bytes.
        after_link = _file_identity(entry, links=2)
        return after_link[:-1] == staged[:-1] and _file_identity(path.lstat(), links=2) == after_link

    try:
        with os.fdopen(fd, "wb") as stream:
            opened = os.fstat(stream.fileno())
            created = _file_identity(opened, cross_view=True)
            if (opened.st_size != 0 or _dir_identity(path.parent) != route
                    or _file_identity(temporary.lstat(), cross_view=True) != created):
                return "held"
            stream.write(raw)
        if _dir_identity(path.parent) != route or _file_identity(temporary.lstat())[:3] != created[:3]:
            return "held"
        observed, identity = _read_stable_file(temporary, MAX_TOPICS_BYTES)
        if observed != raw or identity[:3] != created[:3]:
            return "held"
        staged = identity
        if not allowed() or not stage_current():
            return "held"
        try:
            if os.name == "nt":
                os.rename(temporary, path)  # Windows rename refuses an existing target.
            else:
                os.link(temporary, path, follow_symlinks=False)  # Atomic no-clobber publication.
                linked = True
        except FileExistsError:
            return readback()
        return "created"
    finally:
        # Leave changed/linked scratch or a replaced directory alone. Never
        # infer ownership of an old file from its suffix, age or duplicate name.
        try:
            if stage_current():
                temporary.unlink()
        except (OSError, ValueError):
            pass


def _load_content_builder(scripts_dir: Path, name: str, function: str, pins: dict | None):
    path = scripts_dir / f"{name}.py"
    route = _dir_identity(scripts_dir)
    raw, _ = _read_stable_file(path, MAX_TOPICS_BYTES)
    if _dir_identity(scripts_dir) != route:
        raise ValueError("content_recipe_route_changed")
    if pins is not None and hashlib.sha256(raw).hexdigest() != pins.get(name):
        raise ValueError("content_recipe_pin_mismatch")
    # Run the bytes just checked, never a cached .pyc or a PATH module.
    mod = ModuleType(f"_stage1_{name}")
    mod.__file__ = str(path)
    exec(compile(raw, str(path), "exec"), mod.__dict__)
    build = getattr(mod, function)
    # Preserve the original recipe CLI's input rules without starting a
    # process or interpreting any input as an option or output path.
    def prepare(text: str) -> dict | None:
        if mod.path_problem(mod.clean_path_arg(text)) is not None:
            return None
        result, _ = build(text)
        return result

    return prepare


def _content_running(kit_root: Path, runtime: Path) -> bool:
    if os.environ.get("CONTROL_PLANE_STOP", "").strip().lower() in {"1", "true", "yes", "stop"}:
        return False
    for folder in (kit_root, kit_root / "app", runtime):
        for flag in _CONTENT_HALT_FLAGS:
            try:
                (folder / flag).lstat()
            except FileNotFoundError:
                continue
            return False
    return True


_INPUT_RETRY_DELAYS = (0.05, 0.10)


class _ContentInputBusy(OSError):
    pass


class _ContentContextChanged(ValueError):
    pass


def _read_content_input(path: Path, context_current) -> tuple[bytes, tuple]:
    """Retry only an initial read of the same local input, never a write."""
    identity = _file_identity(path.lstat())
    for attempt in range(len(_INPUT_RETRY_DELAYS) + 1):
        # The caller checked context before the first attempt. Recheck after
        # every backoff, before reopening the same file.
        if attempt and (not context_current() or _file_identity(path.lstat()) != identity):
            raise _ContentContextChanged
        try:
            raw, current = _read_stable_file(path, MAX_TOPICS_BYTES)
        except OSError as exc:
            win_error = getattr(exc, "winerror", None)
            busy = (win_error in (32, 33) if win_error is not None else
                    exc.errno in (errno.EAGAIN, errno.EINTR, errno.EBUSY))
            if not busy:
                raise
            if attempt == len(_INPUT_RETRY_DELAYS):
                raise _ContentInputBusy from None
            time.sleep(_INPUT_RETRY_DELAYS[attempt])
            continue
        if current != identity:
            raise _ContentContextChanged
        return raw, current
    raise AssertionError("unreachable input retry state")


def _run_content(scripts_dir: Path, runtime: Path, name: str, *, guard=None, pins=None) -> dict:
    filename, key, prefix, function, count = _CONTENT[name]
    verdict = {"module": name, "state": "pending", "created": 0, "reused": 0,
               "conflict": 0, "invalid": 0, "held": 0, count: 0}

    # Dispatch or outputs are never controlled by user-supplied paths.
    input_path = runtime / filename

    def local_route_current():
        return _dir_identity(runtime) == route and _dir_identity(scripts_dir) == scripts_route

    def context_current():
        return (local_route_current() and _content_running(kit_root, runtime)
                and (guard is None or guard()))

    try:
        route = _dir_identity(runtime)
        kit_root = scripts_dir.parents[1]
        scripts_route = _dir_identity(scripts_dir)
        if not context_current():
            return {**verdict, "held": 1, "reason": "halt_or_route_unconfirmed"}
        input_bytes, input_id = _read_content_input(input_path, context_current)
        doc = _content_document(input_bytes)
    except FileNotFoundError:
        return {**verdict, "reason": f"{key}_missing"}
    except _ContentInputBusy:
        return {**verdict, "held": 1, "reason": "content_input_busy"}
    except _ContentContextChanged:
        return {**verdict, "held": 1, "reason": "halt_or_input_drift"}
    except (OSError, ValueError, RecursionError):
        return {**verdict, "state": "error", "reason": "unsafe_or_unreadable_content_input"}
    values = doc.get(key)
    if not isinstance(values, list) or len(values) > MAX_TOPICS:
        return {**verdict, "state": "error", "reason": "content_list_invalid_or_over_limit"}
    if not values:
        return {**verdict, "reason": f"{key}_missing"}

    def allowed():
        try:
            # Check the canonical alias or One-Tap evidence after the bounded
            # input read. A slow guard must not mask newer local drift either.
            return (local_route_current() and _content_running(kit_root, runtime)
                    and _read_stable_file(input_path, MAX_TOPICS_BYTES) == (input_bytes, input_id)
                    and (guard is None or guard())
                    and local_route_current() and _file_identity(input_path.lstat()) == input_id
                    and _content_running(kit_root, runtime))
        except (OSError, ValueError):
            return False

    try:
        if not allowed():
            return {**verdict, "held": len(values), "reason": "halt_or_input_drift"}
        build = _load_content_builder(scripts_dir, name, function, pins)
    except (OSError, ValueError, ImportError, SyntaxError, AttributeError):
        return {**verdict, "state": "error", "reason": "content_recipe_unavailable"}

    # Validate before grouping. A malformed candidate should not block a
    # valid input with the same historic slug. Compare exact recipe inputs
    # (pillar ideas have always collapsed whitespace in the output).
    groups: dict[str, dict[str, dict]] = {}
    seen: set[str] = set()
    deferred_slugs: set[str] = set()
    for value in values:
        if not isinstance(value, str) or not (text := value.strip()) or len(text) > 200:
            verdict["invalid"] += 1
            continue
        identity = " ".join(text.split()) if name == "pillar_package" else text
        slug = _slug(text)
        if text in seen or slug in deferred_slugs:
            continue
        seen.add(text)
        try:
            result = build(text)
        except (ArithmeticError, RuntimeError, TypeError, ValueError):
            # This recipe call only renders local data. Do not leak exception
            # text, retry writes or let a competing input claim this slug.
            deferred_slugs.add(slug)
            continue
        if (not isinstance(result, dict) or result.get("publish_authorized") is not False
                or result.get("zero_mix") is not True
                or any(type(result.get(k)) is not int or result[k] != 0
                       for k in ("network_calls", "uploads_performed"))):
            verdict["invalid"] += 1
            continue
        groups.setdefault(slug, {})[identity] = result

    verdict["held"] += len(deferred_slugs)
    shortfalls = set()
    for slug, items in groups.items():
        if slug in deferred_slugs:
            continue
        if len(items) != 1:
            verdict["conflict"] += 1
            continue
        result = next(iter(items.values()))
        try:
            state = _write_pending_content(runtime / f"{prefix}-{slug}.json", result, allowed, route)
        except (OSError, ValueError):
            state = "held"
        # A racing publication may disappear before readback. Never retry by
        # overwriting anything; the existing scheduler can revisit next pass.
        verdict[state if state != "missing" else "held"] += 1
        if state in {"created", "reused"}:
            shortfalls.update(result.get("hashtag_shortfalls", ()))
    verdict[count] = verdict["created"] + verdict["reused"]
    blocked = sum(verdict[k] for k in ("invalid", "conflict", "held"))
    verdict["state"] = (("partial" if blocked else "ok") if verdict[count] else
                        ("pending" if verdict["held"] else "error"))
    if blocked:
        verdict["reason"] = "some_content_items_unresolved"
    if name == "igfb_prep":
        verdict["hashtag_shortfalls"] = sorted(shortfalls)
        if shortfalls and verdict["state"] == "ok":
            verdict["state"] = "partial"
            verdict["reason"] = "hashtag_shortfalls"
    return verdict


def _run_igfb(scripts_dir: Path, runtime: Path, *, guard=None) -> dict:
    return _run_content(scripts_dir, runtime, "igfb_prep", guard=guard)


def resume_pending_content(kit_root: Path, runtime: Path, *, guard, pins: dict) -> dict:
    """Only the existing local topic/idea recipes; no supervisor or other jobs."""
    scripts_dir = kit_root / "app" / "scripts"
    return {name: _run_content(scripts_dir, runtime, name, guard=guard, pins=pins) for name in _CONTENT}


def _run_exif(scripts_dir: Path, runtime: Path) -> dict:
    verdict: dict = {"module": "exif_scrubber", "state": "pending", "reason": "images_missing"}
    src = runtime / IMAGES_DIR_NAME
    try:
        files = sorted(p for p in src.iterdir()
                       if p.is_file() and not p.is_symlink()
                       and p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    except OSError:
        files = []
    if not files:
        verdict["detail"] = "Owner has not supplied runtime/stage1-images/ yet"
        return verdict
    out_dir = runtime / SCRUBBED_DIR_NAME
    code, tail = _run_module(
        scripts_dir, "exif_scrubber.py",
        ["--dir", str(src), "--runtime", str(runtime), "--out-dir", str(out_dir)])
    receipts, state = _read_json(runtime / "counter-proof-receipts.json")
    verdict["exit_code"] = code
    verdict["tail"] = tail
    if code != 0 or state != "ok" or not isinstance(receipts, dict):
        verdict["state"] = "error"
        verdict["reason"] = "receipts_unreadable"
        return verdict
    items = receipts.get("receipts") or []
    verdict["state"] = "ok" if items else "partial"
    verdict.pop("reason", None)
    verdict["files_seen"] = len(files)
    verdict["receipts"] = len(items) if isinstance(items, list) else 0
    return verdict


def _run_pillar(scripts_dir: Path, runtime: Path, *, guard=None) -> dict:
    return _run_content(scripts_dir, runtime, "pillar_package", guard=guard)


def _run_tax(scripts_dir: Path, runtime: Path) -> dict:
    verdict: dict = {"module": "tax_reserve", "state": "pending", "reason": "tax_input_missing"}
    income_file = runtime / "stage1-tax.json"
    if income_file.is_symlink() or not income_file.is_file():
        verdict["detail"] = "Owner has not supplied runtime/stage1-tax.json yet"
        return verdict
    out = runtime / "tax-reserve-ledger.json"
    code, tail = _run_module(
        scripts_dir, "tax_reserve.py",
        ["--income-file", str(income_file), "--runtime", str(runtime), "--out", str(out)])
    ledger, state = _read_json(out)
    verdict["exit_code"] = code
    verdict["tail"] = tail
    if code != 0 or state != "ok" or not isinstance(ledger, dict):
        verdict["state"] = "error"
        verdict["reason"] = "tax_ledger_failed"
        return verdict
    verdict["state"] = "ok"
    verdict.pop("reason", None)
    verdict["gross_receipts_inr"] = ledger.get("gross_receipts_inr")
    verdict["tax_reserve_inr"] = ledger.get("tax_reserve_inr")
    return verdict


def _run_ch2(scripts_dir: Path, kit_root: Path, runtime: Path) -> dict:
    verdict: dict = {"module": "ch2_prep", "state": "pending", "reason": "ch2_boards_missing"}
    code, tail = _run_module(
        scripts_dir, "ch2_prep.py",
        ["--kit-root", str(kit_root), "--runtime", str(runtime)])
    prep, state = _read_json(runtime / "ch2-prep.json")
    verdict["exit_code"] = code
    verdict["tail"] = tail
    if code != 0 or state != "ok" or not isinstance(prep, dict):
        verdict["state"] = "error"
        verdict["reason"] = "ch2_prep_failed"
        return verdict
    if (prep.get("schema") != "KHATTRI_CH2_PREP_V1"
            or prep.get("publish_authorized") is not False
            or type(prep.get("uploads_performed")) is not int or prep["uploads_performed"] != 0
            or type(prep.get("network_calls")) is not int or prep["network_calls"] != 0
            or prep.get("zero_mix") is not True):
        verdict["state"] = "error"
        verdict["reason"] = "ch2_prep_boundary_unconfirmed"
        return verdict
    prep_state = prep.get("state")
    if prep_state not in ("prepared", "partial", "pending", "blocked"):
        verdict["state"] = "error"
        verdict["reason"] = "ch2_prep_state_invalid"
        return verdict
    verdict["state"] = {"prepared": "ok", "partial": "partial", "pending": "pending", "blocked": "error"}[prep_state]
    if prep_state == "blocked":
        verdict["state"] = "error"
        verdict["reason"] = "ch2_publish_claim_detected"
        return verdict
    verdict.pop("reason", None)
    verdict["episode"] = prep.get("episode")
    verdict["checklist_state"] = prep_state
    return verdict


def _mem_percent(scripts_dir: Path) -> float | None:
    """Current memory pressure via the thermal guard's sampler. Never raises."""
    try:
        import importlib.util

        target = scripts_dir / "thermal_guard.py"
        if target.is_symlink() or not target.is_file():
            return None
        spec = importlib.util.spec_from_file_location("_stage1_thermal", target)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        value = mod.sample().get("mem_percent")
        return float(value) if isinstance(value, (int, float)) else None
    except Exception:  # noqa: BLE001 - a failed probe means no gate, never a crash
        return None


def _heavy_input_present(name: str, runtime: Path) -> bool:
    """True when a heavy module's trigger exists (cheap peek, no spawn)."""
    trigger = HEAVY_MODULE_INPUTS.get(name)
    if trigger is None:
        return False
    try:
        candidate = runtime / trigger
        if candidate.is_symlink():
            return False
        if name == "exif_scrubber":
            return (candidate.is_dir()
                    and any(p.is_file() and not p.is_symlink()
                            for p in candidate.iterdir()))
        return candidate.is_file()
    except OSError:
        return False


def _decide_ram_mode(scripts_dir: Path) -> dict:
    """Suite-start RAM decision: sample, wait bounded, then commit to a mode."""
    mem_start = _mem_percent(scripts_dir)
    waits = 0
    mem_decision = mem_start
    while (isinstance(mem_decision, (int, float)) and mem_decision >= LOW_RAM_PCT
           and waits < RAM_MAX_WAITS):
        try:
            time.sleep(RAM_WAIT_SECONDS)
        except Exception:  # noqa: BLE001 - sleep is best effort
            break
        waits += 1
        mem_decision = _mem_percent(scripts_dir)
    low_ram = (isinstance(mem_decision, (int, float)) and mem_decision >= LOW_RAM_PCT)
    return {"low_ram_mode": bool(low_ram), "mem_at_start": mem_start,
            "mem_at_decision": mem_decision, "waits": waits,
            "stagger_s": STAGGER_SECONDS, "deferred": []}


def build_summary(kit_root: Path, runtime: Path, *, content_guard=None) -> dict:
    scripts_dir = kit_root / "app" / "scripts"
    ram = _decide_ram_mode(scripts_dir)
    runners = (
        ("ctr_doctor", lambda: _run_ctr(scripts_dir, runtime)),
        ("igfb_prep", lambda: _run_igfb(scripts_dir, runtime, guard=content_guard)),
        ("exif_scrubber", lambda: _run_exif(scripts_dir, runtime)),
        ("pillar_package", lambda: _run_pillar(scripts_dir, runtime, guard=content_guard)),
        ("tax_reserve", lambda: _run_tax(scripts_dir, runtime)),
        ("ch2_prep", lambda: _run_ch2(scripts_dir, kit_root, runtime)),
    )
    modules: dict[str, dict] = {}
    for index, (name, run) in enumerate(runners):
        if index > 0:
            try:
                time.sleep(STAGGER_SECONDS)
            except Exception:  # noqa: BLE001 - stagger is best effort
                pass
        if (ram["low_ram_mode"] and name in HEAVY_MODULE_INPUTS
                and _heavy_input_present(name, runtime)):
            modules[name] = {
                "module": name, "state": "pending", "reason": "ram_deferred",
                "detail": (f"mem {ram['mem_at_decision']}% >= {LOW_RAM_PCT}; "
                           "Owner inputs untouched, retried next run"),
            }
            ram["deferred"].append(name)
            continue
        try:
            verdict = run()
            if not isinstance(verdict, dict) or verdict.get("state") not in ("ok", "pending", "partial", "error"):
                verdict = {"module": name, "state": "error", "reason": "module_result_unconfirmed"}
        except Exception as exc:
            # One local prep failure must not discard independent reports.
            # Interrupts/SystemExit still propagate; never publish raw errors.
            verdict = {"module": name, "state": "error", "reason": "module_failed:" + type(exc).__name__}
        modules[name] = verdict
    states = {m["state"] for m in modules.values()}
    if states <= {"ok"}:
        state = "ok"
    elif states <= {"pending"}:
        state = "pending"
    elif states <= {"pending", "error"} and "error" in states:
        state = "pending"
    elif "ok" in states or "partial" in states:
        state = "partial"
    else:
        state = "pending"
    return {
        "schema": SCHEMA,
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "state": state,
        "modules": modules,
        "ram": ram,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }


def _summary_build_observation(kit_root: Path, runtime: Path) -> tuple[str, tuple, tuple] | None:
    # Identify only the build that produced these observations. This is not
    # signature, installation or execution authority, and it cannot gate prep.
    if runtime != kit_root / "runtime":
        return None
    try:
        route = _dir_identity(runtime)
        if not _content_running(kit_root, runtime):
            return None
        raw, identity = _read_stable_file(kit_root / "VERSION.json", 256 * 1024)
        if route == _dir_identity(runtime):
            return hashlib.sha256(raw).hexdigest(), identity, route
    except (OSError, ValueError):
        pass
    return None


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).absolute()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="Run the kit Stage-1 modules and summarize.")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--out", default=None,
                    help="Output path (default <runtime>/stage1-suite.json)")
    args = ap.parse_args(argv)

    requested_root = Path(clean_path_arg(args.kit_root)).expanduser().absolute()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = requested_root / runtime
    try:
        kit_root = _scheduled_kit_root(requested_root)
        if kit_root != requested_root:
            if args.out is not None or runtime not in (requested_root / "runtime", kit_root / "runtime"):
                raise ValueError("noncanonical_scheduled_paths")
            runtime = kit_root / "runtime"
    except (OSError, ValueError):
        print("STAGE1_SUITE_HOLD reason=canonical_install_route_unconfirmed", flush=True)
        return 2
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / REPORT_NAME)

    def alias_unchanged() -> bool:
        return _scheduled_kit_root(requested_root) == kit_root

    build_before = _summary_build_observation(kit_root, runtime)
    summary = build_summary(kit_root, runtime, content_guard=alias_unchanged if kit_root != requested_root else None)
    if build_before is not None:
        try:
            if alias_unchanged() and build_before == _summary_build_observation(kit_root, runtime):
                summary["kit_manifest_sha256"] = build_before[0]
        except (OSError, ValueError):
            pass  # Report without a build match. Do not suppress unrelated prep.
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"STAGE1_SUITE_WRITE_FAILED err={type(exc).__name__}", flush=True)
        return 1

    states = ", ".join(f"{k}={v['state']}" for k, v in summary["modules"].items())
    print(f"STAGE1_SUITE_OK state={summary['state']} {states} "
          f"network_calls=0 path={_diag_path(out)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
