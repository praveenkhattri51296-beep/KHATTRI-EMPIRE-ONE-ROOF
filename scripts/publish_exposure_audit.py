#!/usr/bin/env python3
"""List exactly what this repository has published, from evidence it already keeps.

No network. No guessing. The owner asked the same question twice -- "what did we
actually put out, and is anything ghatiya sitting on a channel right now?" -- and
the honest answer has to come from committed evidence rather than memory.

Sources it reads (all existing):

    state/ch1-publish-approvals.json   one record per video, with consumed flag
    state/ch1-published-takes.json     narration hashes already used
    state/youtube-publish-receipts/*   owner-verified video IDs
    state/instagram-topic-rotation.json IG editions actually used
    state/telegram-render-dedup.json   renders already sent
    state/ch2-episode-publish-approvals.json

What it can and cannot say is part of the report. A consumed approval record
means "an upload was authorized for this exact hash"; it does NOT prove the
upload succeeded, and it carries no video ID. Only a signed-off receipt names a
real video. Keeping that distinction visible is the whole point -- a list that
quietly promotes "approved" to "published" would be the same fake-green this
repository keeps having to remove.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "EMPIRE_PUBLISH_EXPOSURE_V1"


def _load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def ch1_lanes(root: Path) -> dict[str, Any]:
    approvals = _load(root / "state" / "ch1-publish-approvals.json") or {}
    requests = approvals.get("requests") if isinstance(approvals.get("requests"), dict) else {}
    consumed, auto_consumed, pending, approved_pending = [], [], [], []
    for sha, rec in requests.items():
        if not isinstance(rec, dict):
            continue
        row = {
            "video_sha256": sha,
            "title": rec.get("title"),
            "status": rec.get("status"),
            "auto_approved": bool(rec.get("auto_approved")),
            "consumed": bool(rec.get("consumed")),
            "requested_at": rec.get("requested_at"),
            "decided_at": rec.get("decided_at"),
        }
        if row["consumed"]:
            consumed.append(row)
            if row["auto_approved"]:
                auto_consumed.append(row)
        elif row["status"] == "pending":
            pending.append(row)
        elif row["status"] == "approved":
            approved_pending.append(row)
    return {
        "records": len(requests),
        # A consumed record means an upload was authorized and then marked used.
        # It does not name a video and it is not a receipt.
        "consumed_uploads_authorized": len(consumed),
        "consumed_without_owner_tap": len(auto_consumed),
        "still_pending": len(pending),
        "approved_but_not_consumed": len(approved_pending),
        "detail": {
            "consumed": consumed,
            "still_pending": pending,
            "approved_but_not_consumed": approved_pending,
        },
    }


def verified_receipts(root: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for path in sorted((root / "state" / "youtube-publish-receipts").glob("*.json")):
        doc = _load(path)
        if not isinstance(doc, dict):
            continue
        for video in doc.get("videos") or []:
            if not isinstance(video, dict):
                continue
            out.append({
                "receipt": str(path.relative_to(root)),
                "video_id": video.get("video_id"),
                "title": video.get("title"),
                "visibility": video.get("visibility"),
                "upload_date_utc": video.get("upload_date_utc"),
                "evidence_kind": doc.get("evidence_kind"),
            })
    return out


def published_takes(root: Path) -> int:
    doc = _load(root / "state" / "ch1-published-takes.json") or {}
    entries = doc.get("entries")
    return len(entries) if isinstance(entries, list) else 0


def instagram_editions(root: Path) -> dict[str, Any]:
    doc = _load(root / "state" / "instagram-topic-rotation.json") or {}
    used = doc.get("used_topic_ids")
    return {
        "editions_used": len(used) if isinstance(used, list) else 0,
        "last_topic_id": doc.get("last_topic_id"),
        "updated_at": doc.get("updated_at"),
        "note": "A used edition means a Reel was produced and sent. It carries no post ID, "
                "so it cannot be used to delete or unlist anything.",
    }


def render_dedup(root: Path) -> dict[str, int]:
    doc = _load(root / "state" / "telegram-render-dedup.json") or {}
    counts: dict[str, int] = {}
    if isinstance(doc, dict):
        for key, value in doc.items():
            if isinstance(value, dict):
                counts[key] = len(value)
            elif isinstance(value, list):
                counts[key] = len(value)
    return counts


def ch2_approvals(root: Path) -> int:
    doc = _load(root / "state" / "ch2-episode-publish-approvals.json") or {}
    for key in ("requests", "entries", "episodes"):
        value = doc.get(key) if isinstance(doc, dict) else None
        if isinstance(value, (dict, list)):
            return len(value)
    return 0


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    ch1 = ch1_lanes(root)
    receipts = verified_receipts(root)
    return {
        "schema": SCHEMA,
        "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "ch1_youtube": {
            **{k: v for k, v in ch1.items() if k != "detail"},
            "published_takes_recorded": published_takes(root),
            "owner_verified_video_receipts": len(receipts),
        },
        "ch1_receipts": receipts,
        "instagram": instagram_editions(root),
        "ch2": {"approval_records": ch2_approvals(root)},
        "render_dedup_counts": render_dedup(root),
        "what_this_proves": {
            "consumed_approval_means": "an upload was authorized for that exact video hash and marked used",
            "consumed_approval_does_not_mean": "that the upload succeeded, or which video ID it produced",
            "only_a_receipt_names_a_video": True,
            "read_only": True,
            "no_network": True,
        },
        "unresolved": [
            "Video IDs for uploads made on 2026-12-11 and 2026-12-12 are not in this repository.",
            "Instagram editions 15 and 16 have no post ID recorded, so they cannot be audited or removed from here.",
            "Facebook has no publish receipt at all; its last run only verified the Page binding.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read-only record of what was published.")
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--write-state", type=Path, default=None)
    args = ap.parse_args(argv)
    report = evaluate(args.root)
    text = json.dumps(report, indent=2)
    if args.write_state:
        args.write_state.parent.mkdir(parents=True, exist_ok=True)
        args.write_state.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
