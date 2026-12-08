#!/usr/bin/env python3
"""Write the single owner-facing truth file from the live One Roof probe.

Read-only by construction: one HTTPS GET to the worker's ``/one-roof`` health
endpoint, then a JSON file. It never reads a secret, never writes to YouTube,
and never authorizes publishing. The point is that the owner has exactly one
file to look at, and a stale ``observed_at_utc`` in it is itself the evidence
that the 24/7 runtime is not answering.

Usage:
    python3 scripts/one_roof_live_snapshot.py --url URL --out state/one-roof-live.json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "ONE_ROOF_LIVE_STATE_V1"
DEFAULT_TIMEOUT = 25


def _get(url: str, timeout: int = DEFAULT_TIMEOUT) -> tuple[int, dict]:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "khattri-one-roof-snapshot/1.0", "Accept": "application/json"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as response:
        raw = response.read(1_048_576)
        status = response.status
    document = json.loads(raw.decode("utf-8"))
    if not isinstance(document, dict):
        raise ValueError("probe body is not a JSON object")
    return status, document


def build_state(status: int, body: dict, *, url: str) -> dict:
    """Reduce a probe body to the fields the owner actually needs."""
    roof = body.get("one_roof") if isinstance(body.get("one_roof"), dict) else {}
    cloud = roof.get("no_laptop_24x7") if isinstance(roof.get("no_laptop_24x7"), dict) else {}
    lanes = roof.get("lanes") if isinstance(roof.get("lanes"), dict) else {}
    checkpoints = cloud.get("checkpoints") if isinstance(cloud.get("checkpoints"), dict) else {}
    return {
        "schema": SCHEMA,
        "observed_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "endpoint": url,
        "http_status": status,
        "container_live": body.get("live"),
        "worker_cycle": body.get("cycle"),
        "one_roof_state": roof.get("state"),
        "contracts_valid": roof.get("contracts_valid"),
        "container_image_packaged": bool(cloud.get("one_roof_packaged")),
        "no_laptop_24x7_passed": cloud.get("passed"),
        "no_laptop_24x7_total": cloud.get("total"),
        "no_laptop_24x7_percent": cloud.get("percent"),
        "lane_states": {
            key: (value.get("state") if isinstance(value, dict) else None)
            for key, value in lanes.items()
        },
        "missing_checkpoints": sorted(k for k, v in checkpoints.items() if v is not True),
        # Fail closed: an absent field is NOT permission. Only a literal True
        # from the worker can make this true, and the worker never sends one.
        "publish_authorized": body.get("publish_authorized") is True,
        "uploads_performed": body.get("uploads_performed") if isinstance(
            body.get("uploads_performed"), int) and not isinstance(
            body.get("uploads_performed"), bool) else 0,
        "truth": (
            "Live probe mirror only. It proves the container answered and reports what it "
            "could verify; it does not authorize publishing, prove uptime between probes, "
            "or wire cloud storage."
        ),
    }


KEEPALIVE_PATH = Path("state") / "one-roof-keepalive.json"
KEEPALIVE_FRESH = timedelta(hours=2)


def _git_utc_commit_time(path: Path) -> datetime | None:
    """When git last committed this file. A local probe has no network at all."""
    try:
        done = subprocess.run(
            ["git", "log", "-1", "--format=%cI", "--", str(path)],
            cwd=str(ROOT), capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    stamp = (done.stdout or "").strip()
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None


def keepalive_evidence(root: Path = ROOT, *, now: datetime | None = None) -> dict:
    """Fold state/one-roof-keepalive.json into an attestation verdict.

    The Render host is TLS-blocked from some runners, but the keepalive workflow
    reaches it on GitHub's network every ten minutes and commits the answer.
    That committed answer is real evidence: a 200 with a fresh commit time.
    """
    now = now or datetime.now(timezone.utc)
    path = Path(root) / KEEPALIVE_PATH
    verdict = {"checkpoint": "live_cloud_host_heartbeat_attested", "attested": False,
               "source": "state/one-roof-keepalive.json", "reason": "keepalive_file_missing"}
    if not path.is_file():
        return verdict
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        verdict["reason"] = "keepalive_file_unreadable"
        return verdict
    answered = doc.get("answered") if isinstance(doc, dict) else None
    if not (isinstance(answered, dict) and answered.get("status") == 200):
        verdict["reason"] = "last_probe_not_200"
        return verdict
    stamp = _git_utc_commit_time(KEEPALIVE_PATH)
    if stamp is None:
        verdict["reason"] = "commit_time_unknown"
        return verdict
    age = now - stamp
    verdict["committed_at_utc"] = stamp.isoformat().replace("+00:00", "Z")
    verdict["age_hours"] = round(age.total_seconds() / 3600.0, 2)
    if timedelta(0) <= age <= KEEPALIVE_FRESH:
        verdict.update(attested=True, reason="host answered 200 in a fresh keepalive commit")
    else:
        verdict["reason"] = "keepalive_commit_is_stale"
    return verdict


def fold_local_evidence(state: dict, *, root: Path = ROOT,
                        now: datetime | None = None) -> dict:
    """Add the checkpoints only the GitHub side can prove. Never removes one."""
    evidence = keepalive_evidence(root, now=now)
    state = dict(state)
    state["local_evidence"] = {"live_cloud_host_heartbeat_attested": evidence}
    if evidence["attested"] and "live_cloud_host_heartbeat_attested" in (
            state.get("missing_checkpoints") or []):
        state["missing_checkpoints"] = [name for name in state["missing_checkpoints"]
                                        if name != evidence["checkpoint"]]
    missing = state.get("missing_checkpoints") or []
    total = state.get("no_laptop_24x7_total")
    if isinstance(total, int) and total > 0 and not state.get("missing_checkpoints") is None:
        state["no_laptop_24x7_passed"] = total - len(missing)
        state["no_laptop_24x7_percent"] = round(100.0 * state["no_laptop_24x7_passed"] / total, 1)
    return state


def unavailable_state(url: str, reason: str) -> dict:
    return {
        "schema": SCHEMA,
        "observed_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "endpoint": url,
        "http_status": None,
        "container_live": False,
        "unavailable_reason": reason,
        "publish_authorized": False,
        "uploads_performed": 0,
        "truth": (
            "The 24/7 worker did not answer this probe. That is downtime evidence, not a "
            "reason to publish anything. Nothing was authorized or changed."
        ),
    }


LANE_QUESTIONS = {
    "CH1": "owner-protected status only",
    "CH2": "production readiness",
    "CH3": "live research feed",
    "FACEBOOK": "verified CH2 release",
    "INSTAGRAM": "independent content",
    "TRADING": "locked by canon",
}


def render_markdown(state: dict) -> str:
    """Render the owner page from the truth file. Regenerated, never hand-typed."""
    if "unavailable_reason" in state:
        return (
            "# One Roof status\n\n"
            f"**The 24/7 worker did not answer at {state['observed_at_utc']}** "
            f"(`{state.get('unavailable_reason')}`).\n\n"
            "That is downtime evidence, not permission to publish. Nothing was "
            "authorized or changed. See `state/one-roof-live.json`.\n"
        )
    lanes = state.get("lane_states") or {}
    rows = "\n".join(
        f"| {name} | `{lanes.get(name, 'UNKNOWN')}` | {LANE_QUESTIONS.get(name, '')} |"
        for name in ("CH1", "CH2", "CH3", "FACEBOOK", "INSTAGRAM", "TRADING")
    )
    missing = state.get("missing_checkpoints") or []
    missing_text = "\n".join(f"- `{name}`" for name in missing) or "- none"
    packaged = "yes" if state.get("container_image_packaged") else "no (container is still the narrow image)"
    return f"""# One Roof status

Auto-generated by `scripts/one_roof_live_snapshot.py` from the live probe.
Do not hand-edit; the next scheduled run overwrites it.

- **Probe time:** `{state.get('observed_at_utc')}`
- **Container live:** `{state.get('container_live')}` (worker cycle `{state.get('worker_cycle')}`)
- **One Roof state:** `{state.get('one_roof_state')}` — contracts valid: `{state.get('contracts_valid')}`
- **Container image packaged for probes:** {packaged}
- **No-laptop 24/7 checkpoints:** `{state.get('no_laptop_24x7_passed')}/{state.get('no_laptop_24x7_total')}` (`{state.get('no_laptop_24x7_percent')}%`)
- **Publish authorized by this file:** `{state.get('publish_authorized')}` (always false)
- **Uploads performed by this file:** `{state.get('uploads_performed')}` (always 0)

## Lanes

| Lane | Live state | Blocked on |
|---|---|---|
{rows}

## Checkpoints not yet proven

{missing_text}

## How to read this page

- `publish_authorized` and `uploads_performed` stay false/zero by design: this
  page mirrors a read-only probe, it never grants a publish.
- If `Probe time` is older than ~20 minutes, the 24/7 runtime is down. That is
  the evidence; nobody has to be asked.
- A lane in `BLOCKED_*` is failing closed on purpose. Nothing publishes from
  a lane that is not proven ready.

Runtime map (GitHub cron + Render, no laptop) and the honest not-done list live
in `docs/ONE-ROOF-STATUS.md`.
"""


def write_state(state: dict, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(state, indent=2, sort_keys=True) + "\n"
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(out)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the One Roof live truth file")
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", default="state/one-roof-live.json")
    parser.add_argument("--markdown-out", default="docs/ONE-ROOF-LIVE.md",
                        help="page regenerated from the same probe; '' disables it")
    args = parser.parse_args(argv)
    if not args.url.startswith("https://"):
        print("BLOCKED=probe url must be https", file=sys.stderr)
        return 2

    last_error = ""
    for attempt in (1, 2, 3):
        try:
            status, body = _get(args.url)
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            last_error = f"{type(exc).__name__}"
            if attempt < 3:
                time.sleep(5 * attempt)
            continue
        state = build_state(status, body, url=args.url)
        # Merge the daily GitHub-schedule evidence that the container itself
        # cannot observe, so a stale committed file cannot report "not running"
        # for a host that is being kept alive every ten minutes.
        state = fold_local_evidence(state, root=ROOT, now=datetime.now(timezone.utc))
        write_state(state, Path(args.out))
        if args.markdown_out:
            markdown = Path(args.markdown_out)
            markdown.parent.mkdir(parents=True, exist_ok=True)
            markdown.write_text(render_markdown(state), encoding="utf-8")
        print(json.dumps({k: state[k] for k in (
            "observed_at_utc", "http_status", "one_roof_state", "contracts_valid",
            "no_laptop_24x7_percent", "publish_authorized")}, sort_keys=True))
        return 0 if status == 200 and body.get("live") is True else 1

    down = unavailable_state(args.url, last_error or "unreachable")
    write_state(down, Path(args.out))
    if args.markdown_out:
        markdown = Path(args.markdown_out)
        markdown.parent.mkdir(parents=True, exist_ok=True)
        markdown.write_text(render_markdown(down), encoding="utf-8")
    print(f"BLOCKED=worker unreachable ({last_error or 'unreachable'})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
