"""CH2 pre-voice prep reporter — report-only Stage-1 evaluator for Toonbaazi.

Reads the episode boards already shipped in this kit
(``app/toonbaazi/production/episodes/<episode>/``) and writes one checklist to
``runtime/ch2-prep.json`` for the Stage-1 suite and ``nightly_status.py``.

Truth rules:
* It only quotes what the board files say. A missing file reports ``pending``,
  never ``ok``; an unclear value reports ``unknown``, never green.
* ``prepared`` means Stage-1 prep is complete on paper — it NEVER authorizes
  anything. Stage 2 still needs the Owner's per-pillar
  ``OWNER-FINAL-GO-CH2.flag``, and even then this kit uploads nothing by
  itself (CH2 has no executor; detection is report-only).
* Any ``authorizes_*`` boundary found true anywhere is reported as a red
  ``publish_claim_detected`` item instead of being trusted.
* Zero network. It reads board JSON and writes one local file.

Usage (Owner laptop):
    python -I -B app/scripts/ch2_prep.py
    python -I -B app/scripts/ch2_prep.py --episode tb-s01e01 --out runtime/ch2-prep.json
"""
from __future__ import annotations

import json
import math
import os
import stat
import tempfile
import re
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_CH2_PREP_V1"
REPORT_NAME = "ch2-prep.json"
DEFAULT_EPISODE = "tb-s01e01"


def clean_path_arg(raw: object) -> str:
    return str(raw or "").strip().strip("\"'")


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except (TypeError, ValueError):
        return "\"<unprintable-path>\""


def _read_json(path: Path) -> tuple[dict | None, str]:
    def unique(pairs):
        doc = dict(pairs)
        if len(doc) != len(pairs):
            raise ValueError('ambiguous board')
        return doc
    def finite(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError('nonfinite board')
        return number
    def identity(info):
        return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
                info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    def route():
        rows = []
        for parent in reversed(path.parents):
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise OSError('unsafe board route')
            rows.append((info.st_dev, info.st_ino, info.st_mode))
        return tuple(rows)
    try:
        path = path.absolute()
        parents = route()
        named = path.lstat()
        if (not stat.S_ISREG(named.st_mode) or named.st_nlink != 1
                or getattr(named, 'st_file_attributes', 0) & 0x400
                or not 0 < named.st_size <= 262144):
            return None, 'unreadable'
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            opened = os.fstat(stream.fileno())
            if identity(opened)[:6] != identity(named)[:6]:
                return None, 'unreadable'
            raw = stream.read(262145)
            if identity(os.fstat(stream.fileno())) != identity(opened):
                return None, 'unreadable'
        if len(raw) != named.st_size or identity(path.lstat()) != identity(named) or route() != parents:
            return None, 'unreadable'
        doc = json.loads(raw.decode('utf-8'), object_pairs_hook=unique, parse_float=finite, parse_constant=finite)
    except FileNotFoundError:
        return None, 'missing'
    except (OSError, ValueError, RecursionError):
        return None, 'unreadable'
    if not isinstance(doc, dict):
        return None, 'not_object'
    return doc, 'ok'


def _boundary_publish_claims(doc: dict) -> list[str]:
    bounds = doc.get("boundaries")
    if not isinstance(bounds, dict):
        return []
    return sorted(k for k, v in bounds.items() if k.startswith("authorizes_") and v is True)


def build_checklist(episode_dir: Path) -> dict:
    items: list[dict] = []
    publish_claims: list[str] = []

    def _item(name: str, state: str, detail: str) -> None:
        items.append({"name": name, "state": state, "detail": detail})

    selection, sel_state = _read_json(episode_dir / "active-selection.json")
    if selection is None:
        _item("selection_locked", "pending", f"active-selection.json {sel_state}")
    else:
        publish_claims.extend(f"active-selection:{c}" for c in _boundary_publish_claims(selection))
        sha = selection.get("active_script_sha256")
        if isinstance(sha, str) and re.fullmatch(r"[0-9a-fA-F]{64}", sha):
            _item("selection_locked", "ready", "canonical script pinned by sha256")
        else:
            _item("selection_locked", "unknown", "selection present but script hash unpinned")

    casting, cast_state = _read_json(episode_dir / "voice-casting-lock.json")
    if casting is None:
        _item("cast_identity", "pending", f"voice-casting-lock.json {cast_state}")
        _item("golu_take", "pending", "casting board missing")
        _item("table_read", "pending", "casting board missing")
    else:
        publish_claims.extend(f"voice-casting-lock:{c}" for c in _boundary_publish_claims(casting))
        status = casting.get("status")
        _item("cast_identity",
              "ready" if status == "FULL_CAST_IDENTITY_LOCK" else "unknown",
              f"casting status={status}")
        bounds = casting.get("boundaries") if isinstance(casting.get("boundaries"), dict) else {}
        _item("golu_take",
              "ready" if bounds.get("claims_golu_performance_take_locked") is True else "pending",
              "Golu exact take locked" if bounds.get("claims_golu_performance_take_locked") is True
              else "waiting on Owner take selection")
        _item("table_read",
              "ready" if bounds.get("claims_table_read_passed") is True else "pending",
              "table read passed" if bounds.get("claims_table_read_passed") is True
              else "table read not yet passed")

    rights, rights_state = _read_json(episode_dir / "rights-evidence-intake-board.json")
    if rights is None:
        _item("rights_routed", "pending", f"rights-evidence-intake-board.json {rights_state}")
        _item("rights_cleared", "pending", "rights board missing")
    else:
        publish_claims.extend(f"rights-board:{c}" for c in _boundary_publish_claims(rights))
        process = rights.get("process_state")
        _item("rights_routed",
              "ready" if isinstance(process, str) and process.startswith("GREEN_") else "unknown",
              f"rights process={process}")
        rights_bounds = rights.get("boundaries")
        cleared = isinstance(rights_bounds, dict) and rights_bounds.get("claims_rights_cleared") is True
        _item("rights_cleared", "ready" if cleared else "pending",
              "rights cleared" if cleared else "rights intake routed, clearance not claimed")

    if publish_claims:
        _item("publish_claim_detected", "blocked",
              f"board claims publish authority (never trusted): {', '.join(publish_claims)}")

    states = {i["state"] for i in items}
    if "blocked" in states:
        state = "blocked"
    elif states <= {"ready"}:
        state = "prepared"
    elif "ready" in states:
        state = "partial"
    else:
        state = "pending"
    return {"items": items, "state": state}


def _write_report(out: Path, report: dict) -> None:
    """Owned atomic prep publication; preserve foreign output and scratch paths."""
    out = out.absolute()
    def route(allow_missing=False):
        rows = []
        for parent in reversed(out.parents):
            try:
                info = parent.lstat()
            except FileNotFoundError:
                if allow_missing:
                    continue
                raise
            if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise OSError('unsafe prep output route')
            rows.append((info.st_dev, info.st_ino, info.st_mode))
        return tuple(rows)
    def target():
        try:
            info = out.lstat()
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise OSError('unsafe prep output')
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    encoded = (json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + '\n').encode('utf-8')
    if len(encoded) > 262144:
        raise OSError('prep report too large')
    route(allow_missing=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    parents, original = route(), target()
    fd, name = tempfile.mkstemp(prefix='.ch2-prep-', suffix='.tmp', dir=out.parent)
    scratch, created = Path(name), None
    def owned():
        try:
            info = scratch.lstat()
            return (created is not None and route() == parents and stat.S_ISREG(info.st_mode)
                    and info.st_nlink == 1 and not getattr(info, 'st_file_attributes', 0) & 0x400
                    and os.path.samestat(info, created))
        except OSError:
            return False
    try:
        with os.fdopen(fd, 'wb') as stream:
            created = os.fstat(stream.fileno())
            stream.write(encoded);stream.flush();os.fsync(stream.fileno())
        # Strict bounded reader also detects scratch mutation and unsafe route.
        staged, state = _read_json(scratch)
        if not owned() or state != 'ok' or staged != report or target() != original:
            raise OSError('prep publication changed')
        os.replace(scratch, out)
    finally:
        if owned():
            scratch.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="CH2 pre-voice prep checklist (report-only).")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--episode", default=DEFAULT_EPISODE, help="Episode id under app/toonbaazi/production/episodes")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--out", default=None, help="Output path (default <runtime>/ch2-prep.json)")
    args = ap.parse_args(argv)

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / REPORT_NAME)
    episode = clean_path_arg(args.episode) or DEFAULT_EPISODE
    if "/" in episode or "\\" in episode or ".." in episode:
        print("CH2_PREP_REFUSED reason=unsafe_episode_id", flush=True)
        return 1
    episode_dir = kit_root / "app" / "toonbaazi" / "production" / "episodes" / episode

    checklist = build_checklist(episode_dir)
    report = {
        "schema": SCHEMA,
        "generated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "episode": episode,
        "state": checklist["state"],
        "items": checklist["items"],
        "needs_owner_go": True,
        "go_flag": "OWNER-FINAL-GO-CH2.flag",
        "stage2_effect": "report_only_no_ch2_executor",
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }
    try:
        _write_report(out, report)
    except OSError as exc:
        print(f"CH2_PREP_WRITE_FAILED err={type(exc).__name__}", flush=True)
        return 1

    states = ", ".join(f"{i['name']}={i['state']}" for i in checklist["items"])
    print(f"CH2_PREP_OK state={checklist['state']} episode={episode} {states} "
          f"network_calls=0 path={_diag_path(out)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
