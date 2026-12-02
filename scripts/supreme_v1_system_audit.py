#!/usr/bin/env python3
"""Read-only inventory of the KHATTRI SUPREME V1 target and repo evidence.

This audit never reads CH1 account/configuration files, credentials, private
vaults or trading data. It aggregates only the existing non-CH1 channel-kit
readiness gate and public repository contracts. A design map or passing
contract audit is not deployment, publishing authorization, or 24/7 proof.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.channel_kit_operations_gate import evaluate as evaluate_non_ch1  # noqa: E402

MAP_REL = Path("config/supreme-v1-architecture-map.json")
AGENTS_REL = Path("config/agent-registry.json")
CANON_REL = Path("config/canon-continuity-registry.json")
EXPECTED_PILLARS = ("CH1", "CH2", "FACEBOOK", "INSTAGRAM", "CH3", "TRADING")
EXPECTED_LAYER_IDS = tuple(f"L{number:02d}" for number in range(1, 27))
ALLOWED_LAYER_STATES = {
    "PARTIAL_REPO_ONLY",
    "POLICY_ONLY",
    "LOCKED_BY_CANON",
    "NOT_DEPLOYED",
    "DESIGN_NOT_DEPLOYED",
    "PARTIAL_CH1_ONLY",
    "PARTIAL_CHANNEL_SPECIFIC",
    "PARTIAL_NOT_SYSTEM_WIDE",
    "MISSING_CH3_ROLE",
    "NOT_DEPLOYED_NON_CH1",
    "NOT_PROVISIONED",
    "PARTIAL_LOCAL_ONLY",
    "PARTIAL_NOT_PRODUCTION_VERIFIED",
}


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _read_json(root: Path, relative: Path) -> dict[str, Any] | None:
    """Read only a regular, non-symlink repository file."""
    try:
        root_real = root.resolve(strict=True)
        path = root / relative
        cursor = root
        for part in relative.parts:
            if part in ("", ".", ".."):
                return None
            cursor = cursor / part
            if cursor.is_symlink():
                return None
        if not cursor.is_file() or not cursor.resolve(strict=True).is_relative_to(root_real):
            return None
        value = json.loads(cursor.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, RuntimeError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _canon_by_id(document: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    entries = document.get("entries") if isinstance(document, dict) else None
    if not isinstance(entries, list):
        return {}
    return {
        row["id"]: row
        for row in entries
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    }


def evaluate(
    root: Path = ROOT,
    *,
    non_ch1_evaluator: Callable[[Path], dict[str, Any]] = evaluate_non_ch1,
) -> dict[str, Any]:
    failures: list[str] = []
    architecture = _read_json(root, MAP_REL)
    agents = _read_json(root, AGENTS_REL)
    canon_document = _read_json(root, CANON_REL)
    canon = _canon_by_id(canon_document)

    if architecture is None:
        return {
            "schema": "KHATTRI_SUPREME_V1_SYSTEM_AUDIT_V1",
            "ok": False,
            "state": "INVALID_ARCHITECTURE_MAP",
            "failures": ["architecture map is missing, unsafe, or invalid JSON"],
            "ch1_channel_files_read": False,
            "ch1_channel_files_written": False,
            "owner_credentials_read": False,
            "external_network_calls": 0,
            "publishing_performed": False,
            "trading_executed": False,
        }

    if architecture.get("schema") != "KHATTRI_SUPREME_V1_ARCHITECTURE_MAP_V1":
        failures.append("architecture map schema is invalid")
    if canon_document is None:
        failures.append("canon registry is missing or invalid; no canon lock may be assumed released")
    elif not {"CANON-INSTAGRAM", "CANON-FINANCE"}.issubset(canon):
        failures.append("Instagram and finance canon entries must both be present")
    vision = architecture.get("vision")
    if not isinstance(vision, dict):
        failures.append("vision target is missing")
        vision = {}

    pillars = architecture.get("pillars")
    pillar_ids = [row.get("id") for row in pillars if isinstance(row, dict)] if isinstance(pillars, list) else []
    if tuple(pillar_ids) != EXPECTED_PILLARS:
        failures.append("pillar inventory must be exactly CH1, CH2, FACEBOOK, INSTAGRAM, CH3, TRADING in canonical order")
    if vision.get("entertainment_pillar_count") != 5 or vision.get("trading_pillar_count") != 1:
        failures.append("target must declare five entertainment pillars and one trading pillar")
    if vision.get("security_layer_target") != 26:
        failures.append("target security-layer count must be 26")
    if vision.get("agent_target") != 36:
        failures.append("target agent count must remain the requested 36")

    layers = architecture.get("security_layers")
    layer_ids = [row.get("id") for row in layers if isinstance(row, dict)] if isinstance(layers, list) else []
    if tuple(layer_ids) != EXPECTED_LAYER_IDS:
        failures.append("security inventory must contain unique, ordered layer IDs L01-L26")
    layer_states: dict[str, int] = {}
    if isinstance(layers, list):
        for row in layers:
            if not isinstance(row, dict):
                continue
            state = row.get("repository_state")
            if not isinstance(state, str) or state not in ALLOWED_LAYER_STATES:
                failures.append(f"{row.get('id', '<unknown>')} has an unknown repository evidence state")
                continue
            layer_states[state] = layer_states.get(state, 0) + 1
            evidence = row.get("evidence")
            if not isinstance(evidence, list) or any(not isinstance(path, str) for path in evidence):
                failures.append(f"{row.get('id', '<unknown>')} evidence must be a list of repository paths")

    safety = architecture.get("safety_boundary")
    if not isinstance(safety, dict):
        failures.append("safety boundary is missing")
        safety = {}
    for key in (
        "ch1_runtime_or_account_mutation",
        "secret_values_in_repository_or_chat",
        "agent_self_approval",
        "agent_external_publish_by_default",
        "agent_money_movement_by_default",
        "reporting_a_missing_prerequisite_as_pass",
        "signatures_granting_rights_or_account_authority",
    ):
        if safety.get(key) is not False:
            failures.append(f"safety boundary must keep {key}=false")
    if safety.get("ch1_write_scope") != "DENY":
        failures.append("CH1 write scope must remain DENY")

    pillar_rows = {row.get("id"): row for row in pillars if isinstance(row, dict)} if isinstance(pillars, list) else {}
    ch1 = pillar_rows.get("CH1", {})
    if ch1.get("repository_scope") != "OWNER_PROTECTED_NO_WRITE" or ch1.get("publisher_enabled_by_this_map") is not False:
        failures.append("CH1 must remain owner-protected and excluded from activation")
    trading = pillar_rows.get("TRADING", {})
    if trading.get("money_movement_enabled_by_this_map") is not False or trading.get("publisher_enabled_by_this_map") is not False:
        failures.append("trading must remain non-executing in this repository map")

    runtime_inventory = architecture.get("current_agent_inventory")
    if not isinstance(runtime_inventory, dict):
        failures.append("current agent inventory is missing")
        runtime_inventory = {}
    actual_runtime = agents.get("runtime_agents") if isinstance(agents, dict) else None
    actual_creative = agents.get("creative_agents") if isinstance(agents, dict) else None
    if not isinstance(actual_runtime, list) or not isinstance(actual_creative, list):
        failures.append("agent registry lists are missing")
        actual_runtime = actual_runtime if isinstance(actual_runtime, list) else []
        actual_creative = actual_creative if isinstance(actual_creative, list) else []
    inventory_counts = {
        "runtime_agent_names_configured": len(actual_runtime),
        "creative_agent_names_configured": len(actual_creative),
        "configured_name_total": len(actual_runtime) + len(actual_creative),
        "target_agent_count": vision.get("agent_target"),
        "counts_are_live_workers": False,
    }
    for key in ("runtime_agent_names_configured", "creative_agent_names_configured", "configured_name_total", "target_agent_count"):
        if runtime_inventory.get(key) != inventory_counts.get(key):
            failures.append(f"agent inventory drift: {key}")
    rules = agents.get("rules") if isinstance(agents, dict) else None
    if not isinstance(rules, dict) or rules.get("agent_money_or_trading_permission") is not False:
        failures.append("agent registry must keep money/trading permission disabled")

    canon_conflicts: list[dict[str, str]] = []
    instagram_canon = canon.get("CANON-INSTAGRAM")
    if instagram_canon and instagram_canon.get("status") == "RESERVED":
        canon_conflicts.append({
            "pillar": "INSTAGRAM",
            "state": "RESERVED_PENDING_OWNER_CONCEPT",
            "effect": "The requested active pillar conflicts with the current repository canon; this audit does not supersede it.",
        })
    finance_canon = canon.get("CANON-FINANCE")
    if finance_canon and finance_canon.get("status") == "LOCKED_CANON":
        canon_conflicts.append({
            "pillar": "TRADING",
            "state": "LOCKED_CANON",
            "effect": "Agent access and financial action remain denied; this audit does not unlock trading.",
        })

    try:
        channel_report = non_ch1_evaluator(root)
    except Exception as exc:  # report a safe failure category, never exception text or file contents
        channel_report = {
            "state": "AUDIT_ERROR",
            "contracts_valid": False,
            "channels": [],
            "external_network_calls": 0,
            "owner_credentials_read": False,
            "publishing_performed": False,
        }
        failures.append(f"non-CH1 channel audit failed safely ({type(exc).__name__})")

    runtime = architecture.get("runtime")
    if not isinstance(runtime, dict):
        failures.append("runtime truth record is missing")
        runtime = {}
    runtime_live = (
        runtime.get("live_host_heartbeat_attested") is True
        and runtime.get("durable_publisher_runtime_deployed") is True
    )
    all_non_ch1_ready = (
        channel_report.get("contracts_valid") is True
        and len(channel_report.get("operationally_ready_channels", [])) == 4
    )
    ready = not failures and not canon_conflicts and all_non_ch1_ready and runtime_live

    return {
        "schema": "KHATTRI_SUPREME_V1_SYSTEM_AUDIT_V1",
        "ok": not failures,
        "state": "READY" if ready else ("AUDIT_INVALID" if failures else "TARGET_NOT_OPERATIONAL"),
        "failures": failures,
        "vision": {
            "entertainment_pillar_count": vision.get("entertainment_pillar_count"),
            "trading_pillar_count": vision.get("trading_pillar_count"),
            "security_layer_target": vision.get("security_layer_target"),
            "security_layer_inventory_count": len(layers) if isinstance(layers, list) else 0,
            "repository_state_counts": layer_states,
            "agent_inventory": inventory_counts,
            "runtime_target": runtime.get("target"),
        },
        "pillars": [
            {
                "id": row.get("id"),
                "current_state": row.get("current_state"),
                "repository_scope": row.get("repository_scope"),
            }
            for row in pillars if isinstance(row, dict)
        ] if isinstance(pillars, list) else [],
        "canon_conflicts": canon_conflicts,
        "non_ch1_operations": channel_report,
        "readiness_achieved": ready,
        "ch1_channel_files_read": False,
        "ch1_channel_files_written": False,
        "ch1_write_attempted": False,
        "owner_credentials_read": False,
        "external_network_calls": 0,
        "publishing_performed": False,
        "trading_executed": False,
        "truth": "This read-only audit inventories repository contracts. It does not alter CH1, unlock a canon rule, provision secrets, publish, trade, or prove a live 24/7 host.",
    }


def main() -> int:
    report = evaluate(ROOT)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    # A successful read-only audit is a successful command even when the
    # honest operational result is TARGET_NOT_OPERATIONAL.
    return 0 if report.get("ok") is True else 2


if __name__ == "__main__":
    raise SystemExit(main())
