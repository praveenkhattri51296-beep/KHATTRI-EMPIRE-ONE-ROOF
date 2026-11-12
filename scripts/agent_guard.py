#!/usr/bin/env python3
"""Exact allowlist guard for current and retired agent families.

Read-only: reports drift and returns non-zero. It never starts external agents,
publishes, deletes, self-modifies, auto-merges, accesses credentials or moves money.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
REPORT=ROOT/"reports/agent-guard.json"

# Importing the tuple does not run agents.
sys.path.insert(0,str(ROOT))
from autopilot.agents import AGENTS  # noqa: E402


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    registry=load(ROOT/"config/agent-registry.json")
    creative=load(ROOT/"toonbaazi/creative-agents.json")
    runtime_actual={agent.__name__ for agent in AGENTS}
    runtime_expected=set(registry.get("runtime_agents",[]))
    creative_actual={item.get("id") for item in creative.get("agents",[])}
    creative_expected=set(registry.get("creative_agents",[]))
    tracked=[]
    for base in (ROOT/"autopilot",ROOT/"scripts",ROOT/"config",ROOT/"state",ROOT/".github/workflows"):
        if base.exists():
            tracked.extend(path.relative_to(ROOT).as_posix().lower() for path in base.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    retired_hits={family:sorted(path for path in tracked if family in path) for family in registry.get("retired_families",[])}
    retired_hits={key:value for key,value in retired_hits.items() if value}
    rules=registry.get("rules",{})
    rules_safe=(
        all(rules.get(key) is True for key in (
            "unknown_runtime_agent_blocks","missing_runtime_agent_blocks","unknown_creative_agent_blocks","retired_family_return_blocks",
        ))
        and all(rules.get(key) is False for key in (
            "agent_self_approval","agent_publish_permission","agent_destructive_permission",
            "agent_money_or_trading_permission","agent_self_modify_or_auto_merge",
        ))
    )
    failures=[]
    if runtime_actual != runtime_expected:failures.append("runtime agent allowlist drift")
    if creative_actual != creative_expected:failures.append("creative agent allowlist drift")
    if retired_hits:failures.append("retired agent family returned")
    if not rules_safe:failures.append("agent safety rules weakened")
    report={
        "version":1,"generated_at":datetime.now(timezone.utc).isoformat(),
        "ok":not failures,"mode":"read-only-exact-allowlist-fail-closed","failures":failures,
        "runtime":{"expected":sorted(runtime_expected),"actual":sorted(runtime_actual),
                   "missing":sorted(runtime_expected-runtime_actual),"unknown":sorted(runtime_actual-runtime_expected)},
        "creative":{"expected":sorted(creative_expected),"actual":sorted(creative_actual),
                    "missing":sorted(creative_expected-creative_actual),"unknown":sorted(creative_actual-creative_expected)},
        "retired_family_hits":retired_hits,
        "boundaries":{"external_agent_control":False,"publish":False,"destructive_action":False,
                      "money_or_trading":False,"self_modify_or_auto_merge":False},
    }
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
    return 1 if failures else 0


if __name__=="__main__":raise SystemExit(main())
