#!/usr/bin/env python3
"""Owner text review for CH2, CH3, Instagram and Facebook drafts. Never publishes.

Owner replies in Telegram as plain text:
    accept CH2 <draft-id>
    decline CH3 <draft-id>

Rules (fail-closed):
- Only the owner's exact chat id is honoured.
- The draft id must match a real draft folder under that channel's drafts root.
- accept records a lifetime grant for that draft only. It does not publish anything.
- decline deletes only that one draft folder, then marks a new draft as needed.
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHANNEL_DRAFT_ROOTS = {
    "CH2": ROOT / "toonbaazi" / "production" / "drafts",
    "CH3": ROOT / "ch3" / "production" / "drafts",
    "INSTAGRAM": ROOT / "instagram" / "production" / "drafts",
    "FACEBOOK": ROOT / "facebook" / "production" / "drafts",
    # Trading: proposal = one strategy go-live proposal, never a live order.
    "TRADING": ROOT / "trading" / "production" / "proposals",
}
REVIEW_STATE = ROOT / "state" / "owner-review"
# accept = yes; decline and reject are the same "no" (both delete the draft).
ACTION_WORDS = {"accept": "accept", "decline": "decline", "reject": "decline"}
COMMAND_RE = re.compile(r"^\s*(accept|decline|reject)\s+(CH2|CH3|INSTAGRAM|FACEBOOK|TRADING)\s+([A-Za-z0-9._-]{1,80})\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Command:
    action: str
    channel: str
    draft_id: str


def parse_reply(text: str, from_chat_id: str, owner_chat_id: str) -> Command | None:
    """Return a Command only for an exact owner-chat text reply; anything else is None."""
    if not owner_chat_id or str(from_chat_id) != str(owner_chat_id):
        return None
    match = COMMAND_RE.fullmatch(text or "")
    if not match:
        return None
    return Command(ACTION_WORDS[match.group(1).lower()], match.group(2).upper(), match.group(3))


def _draft_dir(channel: str, draft_id: str) -> Path | None:
    root = CHANNEL_DRAFT_ROOTS.get(channel)
    if root is None:
        return None
    candidate = (root / draft_id).resolve()
    # Must sit directly under the channel's drafts root: no traversal, no parent deletes.
    if candidate.parent != root.resolve() or not candidate.is_dir():
        return None
    return candidate


def apply(cmd: Command, state_dir: Path = REVIEW_STATE) -> dict:
    draft = _draft_dir(cmd.channel, cmd.draft_id)
    if draft is None:
        return {"ok": False, "reason": "draft not found under channel drafts root"}
    state_dir.mkdir(parents=True, exist_ok=True)
    if cmd.action == "accept":
        record = {
            "channel": cmd.channel,
            "draft_id": cmd.draft_id,
            "decision": "accepted",
            "scope": "this draft and its derivatives only",
            "publishes_now": False,
            "live_orders_enabled": False,
        }
        (state_dir / f"{cmd.channel}-{cmd.draft_id}.json").write_text(
            json.dumps(record, indent=2), encoding="utf-8")
        return {"ok": True, "action": "accept", **record}
    # decline: remove only this one draft folder, then ask for a new draft
    shutil.rmtree(draft)
    needed = {"channel": cmd.channel, "draft_id": cmd.draft_id, "new_draft_needed": True}
    (state_dir / f"{cmd.channel}-{cmd.draft_id}.decline.json").write_text(
        json.dumps(needed, indent=2), encoding="utf-8")
    return {"ok": True, "action": "decline", **needed}


if __name__ == "__main__":
    print(json.dumps({"module": "owner_text_review", "publishes": False}, indent=2))
