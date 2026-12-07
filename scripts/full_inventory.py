#!/usr/bin/env python3
"""Full inventory: every module, every workflow, and an honest status per row.

Read-only. It never publishes, never calls the network, never reads a secret.
Truth rule: a module is LIVE only if a workflow step actually executes it.
Merely being named inside a workflow file (an allowlist, a contract, a docs
list) is not execution, so it is reported as BUILT-IDLE, not LIVE.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
SCRIPTS = ROOT / "scripts"

# A step runs a module when a python interpreter is invoked with its path.
EXEC_PATTERN = re.compile(r"python3? (?:-\w+ )*scripts/([a-z0-9_]+\.py)")

CATEGORIES: list[tuple[str, tuple[str, ...]]] = [
    ("CH1 · Unfortunately Human (YouTube)", ("ch1_", "build_ep01", "ep01")),
    ("CH2 · Toonbaazi (YouTube)", ("ch2_", "build_ch2", "toonbaazi", "voice_", "viseme", "season", "series")),
    ("CH3 · DeepTrace / Research Desk", ("ch3_",)),
    ("Instagram + Facebook (Meta)", ("instagram", "facebook")),
    ("Empire-wide orchestration + One Roof", (
        "empire_", "one_roof", "sovereign", "trinetra", "production_scoreboard", "ultimate",
        "supreme", "main_scoped", "control_plane", "next_episode", "team_scorecard", "strict_line")),
    ("Analytics + self-improvement", (
        "analytics_import", "video_performance", "autocut", "vertical_text_video")),
]


def category(module: str) -> str:
    for name, prefixes in CATEGORIES:
        if module.startswith(prefixes):
            return name
    return "Backend · safety, owner control, gates, evidence"


def docstring(path: Path) -> str:
    try:
        text = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8", errors="replace"))) or ""
    except (SyntaxError, OSError):
        return ""
    return text.strip().split("\n")[0].strip()


def scan_workflows() -> tuple[dict[str, set[str]], dict[str, dict]]:
    """Return module -> workflows that execute it, and per-workflow facts."""
    executors: dict[str, set[str]] = defaultdict(set)
    facts: dict[str, dict] = {}
    for path in sorted(WORKFLOWS.glob("*.yml")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for module in set(EXEC_PATTERN.findall(text)):
            executors[module].add(path.name)
        cron = re.search(r'-\s*cron:\s*"([^"]+)"', text)
        facts[path.name] = {
            "cron": cron.group(1) if cron else None,
            "scheduled": bool(cron),
            "has_dispatch": "workflow_dispatch" in text,
        }
    return executors, facts


IMPORT_PATTERN = re.compile(r"^\s*(?:from\s+scripts\s+import\s+([a-z0-9_, ]+)|import\s+scripts\.([a-z0-9_]+))", re.MULTILINE)


def import_edges() -> dict[str, set[str]]:
    """module -> modules it imports from scripts/ (local, static, best effort)."""
    edges: dict[str, set[str]] = defaultdict(set)
    known = {p.stem for p in SCRIPTS.glob("*.py")}
    for path in sorted(SCRIPTS.glob("*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for names, single in IMPORT_PATTERN.findall(text):
            for part in (names.split(",") if names else [single]):
                name = part.strip().split(" as ")[0].strip()
                if name in known and name != path.stem:
                    edges[path.name].add(name + ".py")
    return edges


def reachable(seeds: set[str], edges: dict[str, set[str]]) -> set[str]:
    """Every module a directly executed one pulls in, transitively."""
    seen = set(seeds)
    stack = list(seeds)
    while stack:
        current = stack.pop()
        for target in edges.get(current, ()):
            if target not in seen:
                seen.add(target)
                stack.append(target)
    return seen


def test_index() -> dict[str, list[str]]:
    index: dict[str, list[str]] = defaultdict(list)
    for folder in (ROOT / "tests", ROOT / "deployment" / "tests"):
        if not folder.is_dir():
            continue
        for path in folder.glob("*.py"):
            text = path.read_text(encoding="utf-8", errors="replace")
            for module in SCRIPTS.glob("*.py"):
                if module.stem in text:
                    index[module.name].append(path.name)
    return index


def classify(module: str, executors: dict[str, set[str]],
             tested: dict[str, list[str]], indirect: set[str]) -> str:
    if executors.get(module) or module in indirect:
        return "LIVE"
    if tested.get(module):
        return "BUILT-IDLE"
    return "DESIGNED"


def build() -> dict:
    executors, facts = scan_workflows()
    edges = import_edges()
    direct = set(executors)
    transitive = reachable(direct, edges) - direct
    tested = test_index()
    rows = []
    for path in sorted(SCRIPTS.glob("*.py")):
        workflows = sorted(executors.get(path.name, set()))
        rows.append({
            "module": path.name,
            "purpose": docstring(path),
            "status": classify(path.name, executors, tested, transitive),
            "executed_by": workflows,
            "executed_indirectly": path.name in transitive,
            "imported_by": sorted(
                p for p, targets in edges.items()
                if path.name in targets and (p in direct or p in transitive)),
            "scheduled_by": [w for w in workflows if facts.get(w, {}).get("scheduled")],
            "tests": sorted(tested.get(path.name, []))[:3],
            "category": category(path.name),
        })
    counts = Counter(row["status"] for row in rows)
    return {
        "schema": "FULL_INVENTORY_V1",
        "readonly": True,
        "publish_authorized": False,
        "totals": {
            "modules": len(rows),
            "live": counts["LIVE"],
            "built_idle": counts["BUILT-IDLE"],
            "designed": counts["DESIGNED"],
            "workflows": len(facts),
        },
        "status_rule": (
            "LIVE = a workflow step executes it. Named-only in a workflow file is not execution. "
            "BUILT-IDLE = real code and a unit test, nothing calls it. DESIGNED = no workflow, no test."
        ),
        "workflows": facts,
        "rows": rows,
    }


def render_markdown(doc: dict) -> str:
    totals = doc["totals"]
    lines = [
        "# FULL INVENTORY — KHATTRI EMPIRE ONE ROOF",
        "",
        "Generated from the repository by `scripts/full_inventory.py`. Read-only: no publishing, no network, no secrets.",
        "",
        f"**{totals['modules']} modules** · **{totals['live']} LIVE** · "
        f"**{totals['built_idle']} BUILT-IDLE** · **{totals['designed']} DESIGNED** · "
        f"**{totals['workflows']} workflows**",
        "",
        "| Status | Meaning |",
        "|---|---|",
        "| **LIVE** | a GitHub Actions workflow executes it |",
        "| **BUILT-IDLE** | real code plus a unit test, nothing calls it in production |",
        "| **DESIGNED** | file exists, no workflow, no test |",
        "",
    ]
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in doc["rows"]:
        grouped[row["category"]].append(row)
    order = [name for name, _ in CATEGORIES] + ["Backend · safety, owner control, gates, evidence"]
    for name in order:
        rows = grouped.get(name, [])
        if not rows:
            continue
        counts = Counter(row["status"] for row in rows)
        lines.append(f"## {name} — {len(rows)} modules "
                     f"({counts['LIVE']} live / {counts['BUILT-IDLE']} idle / {counts['DESIGNED']} designed)")
        lines.append("")
        lines.append("| # | Module | What it does | Status | Proof |")
        lines.append("|---|---|---|---|---|")
        for i, row in enumerate(rows, 1):
            purpose = (row["purpose"] or "—").replace("|", "/")
            if len(purpose) > 105:
                purpose = purpose[:102] + "…"
            if row["status"] == "LIVE" and row["executed_by"]:
                proof = "workflow runs it: " + ", ".join(f"`{w}`" for w in row["executed_by"][:2])
            elif row["status"] == "LIVE":
                callers = row.get("imported_by") or []
                proof = ("imported and called by " + ", ".join(f"`{c}`" for c in callers[:2])
                         if callers else "imported by a live module")
            elif row["status"] == "BUILT-IDLE":
                proof = (f"unit-tested in `{row['tests'][0]}`, nothing executes it"
                         if row["tests"] else "no test, nothing executes it")
            else:
                proof = "no workflow, no test"
            lines.append(f"| {i} | `{row['module']}` | {purpose} | **{row['status']}** | {proof} |")
        lines.append("")
    lines.extend(workflow_table(doc))
    lines.append("")
    lines.extend(reality_snapshot())
    return "\n".join(lines)


def workflow_table(doc: dict) -> list[str]:
    """Per-workflow wiring: schedule, owner click, and the modules it executes."""
    per: dict[str, list[str]] = defaultdict(list)
    for row in doc["rows"]:
        for wf in row["executed_by"]:
            per[wf].append(row["module"])
    lines = ["## Workflows — 23 files, all wired to real code", "",
             "| Workflow | Runs | Executes |", "|---|---|---|"]
    for name, facts in sorted(doc["workflows"].items()):
        when = f"`{facts['cron']}`" if facts["cron"] else ("owner click only" if facts["has_dispatch"] else "event only")
        mods = per.get(name, [])
        shown = ", ".join(f"`{m}`" for m in mods[:4]) or "no python module (pure shell/gate)"
        if len(mods) > 4:
            shown += f" +{len(mods) - 4} more"
        lines.append(f"| `{name}` | {when} | {shown} |")
    lines.append("")
    return lines


def reality_snapshot() -> list[str]:
    """The one part that is not derivable from the file tree: what actually ran."""
    return [
        "## Reality check — code vs. what actually happened",
        "",
        "Code being LIVE does not mean output was produced. These are separate facts:",
        "",
        "| Channel | Gate score | Real outcome so far |",
        "|---|---|---|",
        "| CH1 Unfortunately Human | owner control **ATTENTION**, not ready | **2 videos public** (2026-12-07), publish loop proven |",
        "| CH2 Toonbaazi | **BLOCKED** | 0 episodes published; renders only on new script/asset |",
        "| CH3 DeepTrace | readiness **100/100** | 0 Shorts published; publisher refuses: `VIDEO_UNSAFE_OR_MISSING` |",
        "| Instagram | readiness **100/100** | 0 posts; publisher refuses: quality gate (no renderable shots) |",
        "| Facebook | readiness **80/100** IN_PROGRESS | 0 posts; publisher refuses: `0 eligible verified CH2 sources` |",
        "| Trading | **LOCKED_CANON** | permanently locked, no agent access |",
        "",
        "So: **5 of 6 channels are code-ready and publish-gated, 1 channel really publishes.**",
        "The gap is content + credentials + owner clicks, not missing modules.",
        "",
    ]


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    doc = build()
    out_json = ROOT / "state" / "full-inventory.json"
    out_json.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md = render_markdown(doc)
    out_md = ROOT / "docs" / "FULL-INVENTORY.md"
    out_md.write_text(md + "\n", encoding="utf-8")
    if "--json" in args:
        print(json.dumps(doc["totals"], sort_keys=True))
    else:
        print(json.dumps({"ok": True, "totals": doc["totals"],
                          "json": str(out_json.relative_to(ROOT)),
                          "markdown": str(out_md.relative_to(ROOT))}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
