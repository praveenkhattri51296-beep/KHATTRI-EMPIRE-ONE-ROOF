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
reason instead of failing. A module crash records ``error`` with the exit code
and never aborts the remaining modules. This runner changes nothing live,
publishes nothing, and makes zero network calls — it only shells out to the
sibling scripts with ``python -I -B``.

Exit code is always 0 when the summary is written (truth lives in the
``state`` field: ``ok`` / ``partial`` / ``pending``); 1 only when the summary
itself cannot be written.

Usage (Owner laptop):
    python -I -B app/scripts/stage1_suite.py
    python -I -B app/scripts/stage1_suite.py --runtime runtime --kit-root .
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_STAGE1_SUITE_V1"
REPORT_NAME = "stage1-suite.json"
TOPICS_NAME = "stage1-topics.json"
IMAGES_DIR_NAME = "stage1-images"
SCRUBBED_DIR_NAME = "stage1-scrubbed"
MAX_TOPICS_BYTES = 64 * 1024
MAX_TOPICS = 20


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
    """Run one sibling module hermetically. Returns (exit_code, tail)."""
    import subprocess

    target = scripts_dir / name
    if target.is_symlink() or not target.is_file():
        return 127, "module_missing_in_kit"
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(target), *args],
            capture_output=True, text=True, timeout=300, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 126, f"module_launch_failed:{type(exc).__name__}"
    tail = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()
    return proc.returncode, (tail[-1][:300] if tail else "")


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
    if state != "ok" or not isinstance(plan, dict):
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


def _run_igfb(scripts_dir: Path, runtime: Path) -> dict:
    verdict: dict = {"module": "igfb_prep", "state": "pending", "reason": "topics_missing"}
    doc, state = _read_json(runtime / TOPICS_NAME, MAX_TOPICS_BYTES)
    topics = (doc.get("topics") if isinstance(doc, dict) else None)
    if state != "ok" or not isinstance(topics, list) or not topics:
        verdict["detail"] = "Owner has not supplied runtime/stage1-topics.json yet"
        return verdict
    done = 0
    shortfalls: list[str] = []
    for raw in topics[:MAX_TOPICS]:
        if not isinstance(raw, str) or not raw.strip() or len(raw.strip()) > 200:
            continue
        out = runtime / f"igfb-prep-{_slug(raw)}.json"
        code, tail = _run_module(
            scripts_dir, "igfb_prep.py",
            ["--topic", raw.strip(), "--runtime", str(runtime), "--out", str(out)])
        if code != 0:
            verdict.setdefault("errors", []).append({"topic": raw.strip()[:60], "exit_code": code})
            continue
        spec, spec_state = _read_json(out)
        if spec_state != "ok" or not isinstance(spec, dict):
            verdict.setdefault("errors", []).append({"topic": raw.strip()[:60], "exit_code": code,
                                                     "reason": "spec_unreadable"})
            continue
        done += 1
        shortfalls.extend(f"{raw.strip()[:40]}:{p}" for p in (spec.get("hashtag_shortfalls") or []))
    verdict["topics_prepared"] = done
    verdict["hashtag_shortfalls"] = shortfalls
    if done <= 0:
        verdict["state"] = "error"
        verdict["reason"] = "no_topic_prepared"
        return verdict
    verdict["state"] = "ok" if not verdict.get("errors") else "partial"
    verdict.pop("reason", None)
    return verdict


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
    if state != "ok" or not isinstance(receipts, dict):
        verdict["state"] = "error"
        verdict["reason"] = "receipts_unreadable"
        return verdict
    items = receipts.get("receipts") or []
    verdict["state"] = "ok" if items else "partial"
    verdict.pop("reason", None)
    verdict["files_seen"] = len(files)
    verdict["receipts"] = len(items) if isinstance(items, list) else 0
    return verdict


def _run_pillar(scripts_dir: Path, runtime: Path) -> dict:
    verdict: dict = {"module": "pillar_package", "state": "pending", "reason": "ideas_missing"}
    doc, state = _read_json(runtime / "stage1-ideas.json", MAX_TOPICS_BYTES)
    ideas = (doc.get("ideas") if isinstance(doc, dict) else None)
    if state != "ok" or not isinstance(ideas, list) or not ideas:
        verdict["detail"] = "Owner has not supplied runtime/stage1-ideas.json yet"
        return verdict
    done = 0
    for raw in ideas[:MAX_TOPICS]:
        if not isinstance(raw, str) or not raw.strip():
            continue
        words = [w for w in raw.strip().split() if w]
        if len(words) != 3:
            verdict.setdefault("errors", []).append(
                {"idea": raw.strip()[:60], "reason": "idea_must_be_exactly_3_words"})
            continue
        out = runtime / f"pillar-package-{_slug(raw)}.json"
        code, _tail = _run_module(
            scripts_dir, "pillar_package.py",
            ["--idea", raw.strip(), "--runtime", str(runtime), "--out", str(out)])
        if code != 0:
            verdict.setdefault("errors", []).append({"idea": raw.strip()[:60], "exit_code": code})
            continue
        pkg, pkg_state = _read_json(out)
        if pkg_state != "ok" or not isinstance(pkg, dict):
            verdict.setdefault("errors", []).append({"idea": raw.strip()[:60], "reason": "package_unreadable"})
            continue
        done += 1
    verdict["ideas_packaged"] = done
    if done <= 0:
        verdict["state"] = "error"
        verdict["reason"] = "no_idea_packaged"
        return verdict
    verdict["state"] = "ok" if not verdict.get("errors") else "partial"
    verdict.pop("reason", None)
    return verdict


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
    prep_state = prep.get("state")
    verdict["state"] = "ok" if prep_state in ("prepared", "partial") else "partial"
    if prep_state == "blocked":
        verdict["state"] = "error"
        verdict["reason"] = "ch2_publish_claim_detected"
        return verdict
    verdict.pop("reason", None)
    verdict["episode"] = prep.get("episode")
    verdict["checklist_state"] = prep_state
    return verdict


def build_summary(kit_root: Path, runtime: Path) -> dict:
    scripts_dir = kit_root / "app" / "scripts"
    modules = {
        "ctr_doctor": _run_ctr(scripts_dir, runtime),
        "igfb_prep": _run_igfb(scripts_dir, runtime),
        "exif_scrubber": _run_exif(scripts_dir, runtime),
        "pillar_package": _run_pillar(scripts_dir, runtime),
        "tax_reserve": _run_tax(scripts_dir, runtime),
        "ch2_prep": _run_ch2(scripts_dir, kit_root, runtime),
    }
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
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="Run the kit Stage-1 modules and summarize.")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--out", default=None,
                    help="Output path (default <runtime>/stage1-suite.json)")
    args = ap.parse_args(argv)

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / REPORT_NAME)

    summary = build_summary(kit_root, runtime)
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
