#!/usr/bin/env python3
"""Read-only CH1 owner-control readiness gate."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
try:
    from scripts.ch1_owner_receipt_gate import evaluate as evaluate_owner_receipt
except ModuleNotFoundError:  # direct `python scripts/ch1_control_gate.py`
    from ch1_owner_receipt_gate import evaluate as evaluate_owner_receipt

ROOT=Path(__file__).resolve().parents[1]
REPORT=ROOT/"reports/ch1-control-gate.json"
SHA256=re.compile(r"^[a-f0-9]{64}$")
REQUIRED_BRANDING_ASSETS=frozenset({
    "unfortunately-human-profile-800.png",
    "unfortunately-human-banner-youtube-2560x1440.png",
    "unfortunately-human-branding-pack.zip",
})


def load(path: Path) -> dict[str,Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evaluate(root: Path=ROOT) -> tuple[dict[str,Any],list[str]]:
    contract=load(root/"config/ch1-control-contract.json")
    branding=load(root/contract["branding_config"])
    failures=[];checks={}
    checks["handle_config"]={"state":"PASS" if branding.get("channel",{}).get("handle")==contract.get("expected_handle") else "BLOCKED"}
    if checks["handle_config"]["state"]!="PASS":failures.append("CH1 expected handle drift")

    manifest=root/contract["branding_manifest"]
    branding_rows={}; branding_failures=[]
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():continue
        parts=line.split(maxsplit=1)
        if len(parts)!=2:
            branding_failures.append("CH1 branding manifest row malformed")
            continue
        expected,name=parts;name=name.strip().lstrip("*")
        if name not in REQUIRED_BRANDING_ASSETS or name in branding_rows:
            branding_failures.append("CH1 branding manifest has unexpected or duplicate asset")
            continue
        path=manifest.parent/name
        actual=digest(path) if path.is_file() else None
        branding_rows[name]={"present":path.is_file(),"hash_match":actual==expected and SHA256.fullmatch(expected) is not None}
        if not branding_rows[name]["hash_match"]:
            branding_failures.append(f"CH1 branding integrity drift: {name}")
    if set(branding_rows)!=REQUIRED_BRANDING_ASSETS:
        branding_failures.append("CH1 branding manifest missing required assets")
    failures.extend(branding_failures)
    checks["branding_integrity"]={"state":"BLOCKED" if branding_failures else "PASS","files":branding_rows}

    package=root/contract["verifier_package"]
    expected=(root/contract["verifier_hash_manifest"]).read_text(encoding="utf-8").split()[0]
    package_ok=package.is_file() and SHA256.fullmatch(expected) is not None and digest(package)==expected
    checks["verifier_package_integrity"]={"state":"PASS" if package_ok else "BLOCKED","hash_match":package_ok}
    if not package_ok:failures.append("CH1 verifier package integrity drift")

    diagnostic=root/contract["policy_diagnostic_package"]
    diagnostic_expected=(root/contract["policy_diagnostic_hash_manifest"]).read_text(encoding="utf-8").split()[0]
    diagnostic_ok=(
        diagnostic.is_file()
        and SHA256.fullmatch(diagnostic_expected) is not None
        and digest(diagnostic)==diagnostic_expected
    )
    checks["policy_diagnostic_package"]={
        "state":"PASS" if diagnostic_ok else "BLOCKED",
        "hash_match":diagnostic_ok,
        "scope":"CMD-only local policy signals; no OAuth or channel verification",
    }
    if not diagnostic_ok:failures.append("CH1 policy diagnostic package integrity drift")

    diagnostic_result_path=root/contract["policy_diagnostic_owner_result"]
    if diagnostic_result_path.is_file():
        result=load(diagnostic_result_path)
        allowed_keys={
            "schema","observed_at","cmd_diagnostic_launched","powershell_present",
            "machine_powershell_policy","user_powershell_policy",
            "applocker_service_query","wdac_policy_file","owner_statement",
        }
        diagnostic_result_ok=(
            result.get("schema")==1
            and set(result)==allowed_keys
            and isinstance(result.get("observed_at"),str)
            and result.get("cmd_diagnostic_launched") is True
            and isinstance(result.get("powershell_present"),bool)
            and result.get("machine_powershell_policy") in {"SET_AND_VISIBLE","NOT_SET_OR_NOT_VISIBLE"}
            and result.get("user_powershell_policy") in {"SET_AND_VISIBLE","NOT_SET_OR_NOT_VISIBLE"}
            and result.get("applocker_service_query") in {"AVAILABLE","NOT_AVAILABLE"}
            and result.get("wdac_policy_file") in {"OBSERVED","NOT_OBSERVED"}
            and result.get("owner_statement")=="I ran Policy Diagnostic V1 once without Administrator mode or security changes."
        )
        checks["policy_diagnostic_owner_result"]={
            "state":"PASS" if diagnostic_result_ok else "BLOCKED",
            "present":True,
            "proves_channel_control":False,
        }
        if not diagnostic_result_ok:failures.append("CH1 policy diagnostic result malformed or contains unexpected fields")
    else:
        checks["policy_diagnostic_owner_result"]={"state":"PENDING","present":False,"proves_channel_control":False}

    laptop=load(root/"state/laptop-installation-status.json")
    policy_blocked=laptop.get("overall")=="BLOCKED_BY_WINDOWS_POLICY"
    checks["portable_verifier_v10"]={"state":"PACKAGE_READY_OWNER_RUN_PENDING" if package_ok else "BLOCKED",
        "installation_required":False,"powershell_required":False,"owner_run_verified":laptop.get("verifier_v10",{}).get("owner_run_verified") is True,
        "superseded_v9_policy_block_preserved":policy_blocked}

    owner_report,owner_failures=evaluate_owner_receipt(root)
    receipt_pass=owner_report.get("state")=="VERIFIED_READ_ONLY_OWNER_CONTROL" and not owner_failures
    checks["owner_identity_receipt"]={
        "state":"PASS" if receipt_pass else "BLOCKED" if owner_failures else "PENDING",
        "present":owner_report.get("present",False),
        "readonly_scope_only":owner_report.get("readonly_scope_only",False),
        "authorizes_publish":False,
    }
    failures.extend(f"CH1 owner receipt: {reason}" for reason in owner_failures)

    if owner_report.get("state") in ("PENDING_INDEPENDENT_CHANNEL_ID_PIN", "VERIFIED_READ_ONLY_OWNER_CONTROL") and package_ok:
        checks["portable_verifier_v10"]["state"]="OWNER_RUN_RECORDED_IN_RECEIPT"
        checks["portable_verifier_v10"]["owner_run_verified"]=receipt_pass
    readonly_ready=package_ok and checks["handle_config"]["state"]=="PASS" and checks["branding_integrity"]["state"]=="PASS" and receipt_pass and not failures
    # Read-only proof cannot satisfy the separate branding backup, authorization and read-back requirements.
    activation_ready=False
    report={
        "version":1,"generated_at":datetime.now(timezone.utc).isoformat(),"channel":contract.get("channel"),
        "expected_handle":contract.get("expected_handle"),"overall":"BLOCKED" if failures else "READ_ONLY_VERIFIED" if readonly_ready else "ATTENTION",
        "readonly_control_ready":readonly_ready,"activation_ready":activation_ready,"checks":checks,"failures":failures,
        "boundaries":{"oauth_bypassed":False,"youtube_write_authorized":False,"branding_changed":False,
                      "administrator_mode":False,"endpoint_security_weakened":False,"credentials_or_tokens_included":False},
    }
    return report,failures


def main() -> int:
    report,failures=evaluate()
    REPORT.parent.mkdir(parents=True,exist_ok=True);REPORT.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
    return 1 if failures else 0


if __name__=="__main__":raise SystemExit(main())
