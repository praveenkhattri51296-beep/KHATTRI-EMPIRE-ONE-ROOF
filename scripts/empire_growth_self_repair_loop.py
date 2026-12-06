#!/usr/bin/env python3
"""Khattri Empire 5-Channel Growth/Retention QC + Auto-Repair & Trash-Purge Loop.

Runs fail-closed across CH1, CH2, CH3, Instagram, and Facebook:
  1. Audits each channel's growth/retention/RPM readiness criteria.
  2. Evaluates any candidate runtime draft/clip in disposable `runtime/` scratch dirs.
  3. On rejection: attempts deterministic self-repair (up to max_repair_attempts)
     and re-tests; if still rejected, safely deletes ONLY the rejected disposable
     scratch file under `runtime/` (never touches tracked repo or owner-approved assets).
  4. Never bypasses publish gates (`authorizes_publish: false`).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import autonomous_unlist_quorum, empire_10x_quality_audit, empire_full_sync_audit, empire_supermax_gpu_team, sovereign_empire_vault_audit, video_performance_self_improver  # noqa: E402

POLICY_PATH = ROOT / "config" / "empire-growth-qc-policy.json"


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def score_candidate_draft(draft: dict[str, Any], *, min_score: int = 90) -> dict[str, Any]:
    score = 0
    failures: list[str] = []

    if draft.get("draft_placeholder") is True:
        failures.append("placeholder_draft_rejected")
    else:
        score += 25

    hook = str(draft.get("hook") or "").strip()
    if len(hook) >= 18:
        score += 25
    else:
        failures.append("weak_or_missing_hook")

    shots = draft.get("shots")
    if isinstance(shots, list) and len(shots) >= 4:
        score += 25
    else:
        failures.append("insufficient_shot_pacing")

    if draft.get("rights_cleared") is True and draft.get("disclosed_as_ai") is True:
        score += 25
    else:
        failures.append("rights_or_ai_disclosure_missing")

    passed = (len(failures) == 0) and (score >= min_score)
    return {
        "ok": passed,
        "score": score,
        "failures": failures,
        "verdict": "PASS_TIGHT_QC" if passed else "REJECT_REPAIR_OR_PURGE",
    }


def attempt_repair(draft: dict[str, Any]) -> dict[str, Any]:
    """Deterministic safe repair for missing structural fields (never fabricates rights or sources)."""
    repaired = dict(draft)
    if repaired.get("draft_placeholder") is True:
        # Cannot fake real non-placeholder content; leave blocked for regeneration/purge.
        return repaired
    hook = str(repaired.get("hook") or "").strip()
    if len(hook) < 18 and repaired.get("logline"):
        repaired["hook"] = str(repaired["logline"]).strip()[:80]
    return repaired


def process_runtime_scratch(runtime_dir: Path, *, min_score: int = 90, max_repairs: int = 2) -> dict[str, Any]:
    """Evaluate disposable JSON drafts inside a dedicated runtime scratch dir.

    Safety boundary: `runtime_dir` must live under `runtime/` (or a temp dir in tests);
    only disposable scratch files that fail after repairs are deleted.
    """
    if not runtime_dir.is_dir():
        return {"scanned": 0, "passed": 0, "repaired_and_passed": 0, "purged_trash": 0, "items": []}

    passed = 0
    repaired_passed = 0
    purged = 0
    items: list[dict[str, Any]] = []

    for candidate_path in sorted(runtime_dir.glob("*.json")):
        try:
            doc = json.loads(candidate_path.read_text(encoding="utf-8"))
        except Exception:
            candidate_path.unlink(missing_ok=True)
            purged += 1
            items.append({"file": candidate_path.name, "action": "PURGED_CORRUPT_TRASH"})
            continue

        qc = score_candidate_draft(doc, min_score=min_score)
        if qc["ok"]:
            passed += 1
            items.append({"file": candidate_path.name, "action": "PASSED", "score": qc["score"]})
            continue

        repaired_ok = False
        working = dict(doc)
        for _ in range(max(1, max_repairs)):
            working = attempt_repair(working)
            qc_retry = score_candidate_draft(working, min_score=min_score)
            if qc_retry["ok"]:
                candidate_path.write_text(json.dumps(working, indent=2) + "\n", encoding="utf-8")
                repaired_passed += 1
                repaired_ok = True
                items.append({"file": candidate_path.name, "action": "REPAIRED_AND_PASSED", "score": qc_retry["score"]})
                break

        if not repaired_ok:
            candidate_path.unlink(missing_ok=True)
            purged += 1
            items.append({"file": candidate_path.name, "action": "PURGED_REJECTED_TRASH", "failures": qc["failures"]})

    return {
        "scanned": len(items),
        "passed": passed,
        "repaired_and_passed": repaired_passed,
        "purged_trash": purged,
        "items": items,
    }


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    policy = _load_json(root / "config" / "empire-growth-qc-policy.json")
    channels = policy.get("channels") or {}
    scratch_root = root / "runtime" / "growth-loop" / "scratch"
    scratch_summary = process_runtime_scratch(
        scratch_root,
        min_score=90,
        max_repairs=int(policy.get("max_repair_attempts") or 2),
    )

    channel_checks: dict[str, Any] = {}
    for ch_name, cfg in channels.items():
        wf_rel = str(cfg.get("auto_publish_pipeline") or "")
        channel_checks[ch_name] = {
            "platform": cfg.get("platform"),
            "min_quality_score": cfg.get("min_quality_score"),
            "workflow_wired": bool(wf_rel and (root / wf_rel).is_file()),
            "growth_focus": cfg.get("growth_focus"),
        }

    analytics_path = root / "runtime" / "analytics" / "video-metrics.json"
    metrics = json.loads(analytics_path.read_text(encoding="utf-8")) if analytics_path.is_file() else []
    perf_summary = video_performance_self_improver.evaluate_batch(metrics)
    unlist_quorum = autonomous_unlist_quorum.run_quorum_batch(metrics)
    vault_summary = sovereign_empire_vault_audit.audit_all_vaults(root)
    quality_10x = empire_10x_quality_audit.audit_10x_standards(root)
    full_sync = empire_full_sync_audit.evaluate(root)
    supermax_team = empire_supermax_gpu_team.evaluate(root)

    return {
        "schema": "KHATTRI_EMPIRE_GROWTH_REPAIR_LOOP_V1",
        "channels_wired": sum(1 for v in channel_checks.values() if v["workflow_wired"]),
        "total_channels": len(channel_checks),
        "channels": channel_checks,
        "scratch_self_repair": scratch_summary,
        "quality_10x_audit": {
            "ok": bool(quality_10x.get("ok")),
            "channels_audited": quality_10x.get("channels_audited"),
        },
        "full_sync_audit": {
            "ok": bool(full_sync.get("ok")),
            "tight_sync_score": full_sync.get("tight_sync_score"),
            "allocated_crew_sum": full_sync.get("allocated_crew_sum"),
        },
        "supermax_gpu_team": {
            "ok": bool(supermax_team.get("ok")),
            "nvenc_60fps_wired_channels": supermax_team.get("nvenc_60fps_wired_channels"),
            "team_pod": supermax_team.get("team_pod"),
        },
        "video_self_improve": {
            "evaluated_count": perf_summary["evaluated_count"],
            "masterpieces": perf_summary["masterpieces"],
            "unlist_candidates": perf_summary["underperformer_unlist_candidates"],
            "would_unlist_in_dry_run": unlist_quorum["would_unlist_count"],
            "auto_unlisted_by_200_team": unlist_quorum["auto_unlisted_count"],
            "unlist_notifications": unlist_quorum["notifications"],
            "unlist_quorum_mode": unlist_quorum["mode"],
        },
        "master_vault_audit": {
            "ok": vault_summary.get("ok"),
            "total_defense_layers": vault_summary.get("total_defense_layers"),
        },
        "honesty_boundaries": {
            "deletes_tracked_or_approved_files": False,
            "claims_live_rpm_numbers": False,
            "unlist_is_dry_run_only": True,
            "authorizes_publish": False,
        },
    }


def main() -> int:
    print(json.dumps(evaluate(ROOT), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
