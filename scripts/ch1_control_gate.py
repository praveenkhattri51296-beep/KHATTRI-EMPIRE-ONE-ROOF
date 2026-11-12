#!/usr/bin/env python3
"""Read-only CH1 owner-control readiness gate."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT=Path(__file__).resolve().parents[1]
REPORT=ROOT/"reports/ch1-control-gate.json"
SHA256=re.compile(r"^[a-f0-9]{64}$")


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
    branding_rows={}
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():continue
        expected,name=line.split(maxsplit=1);name=name.strip().lstrip("*")
        path=manifest.parent/name
        actual=digest(path) if path.is_file() else None
        branding_rows[name]={"present":path.is_file(),"hash_match":actual==expected}
        if not path.is_file() or not SHA256.fullmatch(expected) or actual!=expected:
            failures.append(f"CH1 branding integrity drift: {name}")
    checks["branding_integrity"]={"state":"PASS" if all(row["hash_match"] for row in branding_rows.values()) else "BLOCKED","files":branding_rows}

    package=root/contract["verifier_package"]
    expected=(root/contract["verifier_hash_manifest"]).read_text(encoding="utf-8").split()[0]
    package_ok=package.is_file() and SHA256.fullmatch(expected) is not None and digest(package)==expected
    checks["verifier_package_integrity"]={"state":"PASS" if package_ok else "BLOCKED","hash_match":package_ok}
    if not package_ok:failures.append("CH1 verifier package integrity drift")

    laptop=load(root/"state/laptop-installation-status.json")
    policy_blocked=laptop.get("overall")=="BLOCKED_BY_WINDOWS_POLICY"
    checks["windows_installation"]={"state":"BLOCKED_BY_WINDOWS_POLICY" if policy_blocked else "PENDING",
        "verifier_installed":laptop.get("verifier_v9",{}).get("installed") is True}

    receipt_path=root/contract["optional_owner_receipt"]
    receipt_pass=False
    if receipt_path.is_file():
        raw=load(receipt_path)
        missing=[key for key in contract.get("receipt_required_true",[]) if raw.get(key) is not True]
        forbidden=[key for key in ("token","credentials","passphrase","client_secret","oauth_code") if key in raw]
        receipt_pass=raw.get("schema")==1 and raw.get("handle")==contract.get("expected_handle") and not missing and not forbidden
        if not receipt_pass:failures.append("CH1 owner receipt malformed, incomplete or private")
        checks["owner_identity_receipt"]={"state":"PASS" if receipt_pass else "BLOCKED","present":True}
    else:
        checks["owner_identity_receipt"]={"state":"PENDING","present":False}

    activation_ready=package_ok and checks["handle_config"]["state"]=="PASS" and checks["branding_integrity"]["state"]=="PASS" and receipt_pass and not failures
    report={
        "version":1,"generated_at":datetime.now(timezone.utc).isoformat(),"channel":contract.get("channel"),
        "expected_handle":contract.get("expected_handle"),"overall":"READY" if activation_ready else "BLOCKED" if failures else "ATTENTION",
        "activation_ready":activation_ready,"checks":checks,"failures":failures,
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
