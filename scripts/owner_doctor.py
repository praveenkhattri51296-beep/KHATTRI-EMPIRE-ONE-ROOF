#!/usr/bin/env python3
"""Read-only watchdog and auto-doctor for the owner control plane.

Safe healing is limited to regenerating reports. The doctor never modifies cloud,
laptop, channel, finance, trading, vault, or personal data.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
REPORT=ROOT/"reports/owner-doctor.json"
TEXT=ROOT/"reports/owner-doctor.txt"
SHA256=re.compile(r"^[a-f0-9]{64}$")
MD5=re.compile(r"^[a-f0-9]{32}$")


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_time(value: object) -> datetime | None:
    if not isinstance(value,str): return None
    try:
        parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:return None


def status_attestation_safely_gated(workflow: str) -> bool:
    """Check the no-upload wiring; execution is verified later by the scan step."""
    blocks = re.split(r'(?m)(?=^      - )', workflow)
    def named(name):
        return [(i, block.splitlines()) for i, block in enumerate(blocks)
                if block.startswith('      - name: ' + name + '\n')]
    authorization = named('Bind the checked-out head to the live owner authorization')
    install = named('Install pinned offline artifact scanner')
    pre_scan = named('Revalidate live authorization before scanning')
    manifest = named('Build tamper-evident status proof manifest')
    scan = named('Verify job-controlled artifact inputs')
    if (len(authorization) != 1 or len(install) != 1 or len(pre_scan) != 1 or len(manifest) != 1 or len(scan) != 1
            or not authorization[0][0] < install[0][0] < pre_scan[0][0] < manifest[0][0] < scan[0][0]):
        return False
    actions = re.findall(r'\buses:\s*([^\s]+)', workflow)
    parts = re.split(r'(?m)^  (audit|scoped_pr|scoped_final|target_guard):[ \t]*$', workflow)
    if len(parts) != 9 or parts[1::2] != ['audit', 'scoped_pr', 'scoped_final', 'target_guard']:
        return False
    audit_job, scoped_job, final_job, target_job = parts[2::2]
    scoped_blocks = re.split(r'(?m)(?=^      - )', scoped_job)
    def scoped_named(name):
        return [(i, block) for i, block in enumerate(scoped_blocks)
                if block.startswith('      - name: ' + name + '\n')]
    names = ('Verify scoped owner authorization before checkout',
             'Fetch exact scoped checkout without persisted credentials',
             'Bind scoped checkout to live authorization', 'Install pinned scoped log scanner',
             'Run scoped safety regressions', 'Scan scoped test log offline without publication')
    selected = [scoped_named(name) for name in names]
    if any(len(items) != 1 for items in selected) or [x[0][0] for x in selected] != sorted(x[0][0] for x in selected):
        return False
    beginning = '# BEGIN CLEAN-RUNNER SCOPED RECHECK\n'
    ending = '          # END CLEAN-RUNNER SCOPED RECHECK'
    try:
        final_guard = final_job.split(beginning, 1)[1].split(ending, 1)[0]
        target_guard = target_job.split(beginning, 1)[1].split(ending, 1)[0]
    except IndexError:
        return False
    scoped_ok = (
        "github.event_name == 'pull_request'" in scoped_job
        and "github.event.pull_request.number >= 66" in scoped_job
        and "github.event_name == 'pull_request_target'" not in scoped_job
        and not re.search(r'(?m)^\s*-\s*uses:', scoped_job + final_job + target_job)
        and 'Full main audit paused before checkout' in audit_job
        and 'id: scoped_guard' in selected[0][0][1]
        and '# BEGIN EMBEDDED SCOPED VERIFIER' in selected[0][0][1]
        and '# END EMBEDDED SCOPED VERIFIER' in selected[0][0][1]
        and all(fragment in selected[1][0][1] for fragment in (
            'id: scoped_checkout', '--filter=blob:none --depth=1', 'core.sparseCheckout true',
            'SCOPED_PATTERNS: ${{ steps.scoped_guard.outputs.sparse_paths }}',
            'unset auth GH_TOKEN', "git config --local --get-regexp '^http\\..*extraheader$'"))
        and 'id: scoped_checkout_authorization' in selected[2][0][1]
        and 'python3 scripts/scoped_pr_validation.py' in selected[2][0][1]
        and 'id: scoped_scanner_install' in selected[3][0][1]
        and '--require-hashes --target' in selected[3][0][1]
        and 'id: scoped_tests' in selected[4][0][1]
        and 'env -i PATH=' in selected[4][0][1]
        and 'scoped-pr-tests.log' in selected[4][0][1]
        and 'GH_TOKEN' not in ''.join(scoped_blocks[selected[4][0][0]:])
        and "if: ${{ always() && steps.scoped_checkout_authorization.outcome == 'success' && steps.scoped_scanner_install.outcome == 'success' }}" in selected[5][0][1]
        and 'python3 -I -' in selected[5][0][1]
        and 'needs: [scoped_pr]' in final_job and "needs.scoped_pr.result" in final_job
        and "github.event_name == 'pull_request_target'" in target_job
        and "github.event.pull_request.number >= 67" in target_job
        and final_guard == target_guard and 'module.verify_live(identity, token)' in final_guard
        and 'python3 -I -' in final_job and 'python3 -I -' in target_job
    )
    return (
        len(actions) == 2
        and re.fullmatch(r'actions/checkout@[0-9a-f]{40}', actions[0]) is not None
        and re.fullmatch(r'actions/setup-python@[0-9a-f]{40}', actions[1]) is not None
        and scoped_ok
        and 'upload-artifact' not in workflow.casefold()
        and re.search(r'(?m)^\s*(?:continue-on-error|retention-days):', workflow) is None
        and authorization[0][1] == [
            '      - name: Bind the checked-out head to the live owner authorization',
            '        id: checkout_authorization',
            '        env:',
            '          GH_TOKEN: ${{ github.token }}',
            '          AUTH_HEAD: ${{ github.event.pull_request.head.sha || github.sha }}',
            '          AUTH_EVENT: ${{ github.event_name }}',
            '        run: |',
            '          python3 scripts/owner_validation_authorization.py --head "$AUTH_HEAD" --event "$AUTH_EVENT" >> "$GITHUB_ENV"',
        ]
        and install[0][1] == [
            '      - name: Install pinned offline artifact scanner',
            '        id: artifact_scanner_install',
            '        run: |',
            '          test ! -e "${RUNNER_TEMP}/ci-secret-scanner" && test ! -L "${RUNNER_TEMP}/ci-secret-scanner"',
            '          python -m pip install --disable-pip-version-check --no-cache-dir --ignore-installed --only-binary=:all: --require-hashes --target "${RUNNER_TEMP}/ci-secret-scanner" -r config/ci-secret-scan-requirements.txt',
        ]
        and pre_scan[0][1] == [
            '      - name: Revalidate live authorization before scanning',
            '        id: pre_scan_authorization',
            "        if: ${{ always() && steps.checkout_authorization.outcome == 'success' }}",
            '        env:',
            '          GH_TOKEN: ${{ github.token }}',
            "        run: python3 -c 'from pathlib import Path; from scripts.owner_validation_authorization import runtime_authorized; raise SystemExit(0 if runtime_authorized(Path.cwd()) else 1)' > /dev/null 2>&1",
        ]
        and manifest[0][1] == [
            '      - name: Build tamper-evident status proof manifest',
            '        id: status_manifest',
            "        if: ${{ always() && steps.checkout_authorization.outcome == 'success' && steps.pre_scan_authorization.outcome == 'success' }}",
            '        run: python scripts/status_proof_manifest.py --output "${RUNNER_TEMP}/status-proof-manifest.json" > /dev/null 2>&1',
        ]
        and scan[0][1] == [
            '      - name: Verify job-controlled artifact inputs',
            '        id: scoped_artifact_scan',
            "        if: ${{ always() && steps.checkout_authorization.outcome == 'success' && steps.pre_scan_authorization.outcome == 'success' }}",
            '        env:',
            '          PYTHONPATH: ${{ runner.temp }}/ci-secret-scanner',
            '          SCANNER_INSTALL_STEP_OUTCOME: ${{ steps.artifact_scanner_install.outcome }}',
            '          MANIFEST_STEP_OUTCOME: ${{ steps.status_manifest.outcome }}',
            '        run: python scripts/ci_artifact_secret_gate.py > /dev/null 2>&1',
        ]
    )


def validate_restore_receipt(path: Path | None) -> tuple[dict,list[str]]:
    if path is None or not path.is_file():
        return ({"state":"UNVERIFIED","mutation_authorized":False},[])
    raw=load(path);failures=[]
    tested=parse_time(raw.get("tested_at"));metadata_verified=parse_time(raw.get("provider_metadata_verified_at"));now=datetime.now(timezone.utc)
    source=raw.get("source_sha256");restored=raw.get("restored_sha256")
    if raw.get("schema") != 1: failures.append("restore receipt schema is unsupported")
    if raw.get("source_provider") not in {"google_drive","dropbox"}: failures.append("restore receipt source provider is unsupported")
    if raw.get("source_artifact_class") != "toonbaazi_longform_blueprint_guidance_backup": failures.append("restore receipt artifact class is unsupported")
    if not MD5.fullmatch(raw.get("source_md5") or ""): failures.append("restore receipt provider checksum is invalid")
    if raw.get("source_owned_by_owner") is not True or raw.get("source_trashed") is not False: failures.append("restore receipt source ownership or active state is unverified")
    if metadata_verified is None or metadata_verified > now+timedelta(minutes=10): failures.append("restore receipt provider metadata verification is missing or future-dated")
    if not SHA256.fullmatch(source or "") or source != restored: failures.append("restore receipt hashes are missing or unequal")
    if not isinstance(raw.get("bytes"),int) or raw["bytes"] <= 0: failures.append("restore receipt byte count is invalid")
    if raw.get("restore_opened") is not True: failures.append("restore receipt does not prove an opened restore")
    if raw.get("archive_test_passed") is not True: failures.append("restore receipt archive test did not pass")
    expected_entries=raw.get("expected_entry_count");opened_entries=raw.get("opened_entry_count")
    if not isinstance(expected_entries,int) or expected_entries <= 0: failures.append("restore receipt entry count is invalid")
    if not isinstance(opened_entries,int) or opened_entries <= 0 or not isinstance(expected_entries,int) or opened_entries > expected_entries: failures.append("restore receipt opened-entry proof is invalid")
    if raw.get("scope") != "scoped-project-backup-restore-not-full-disaster-recovery": failures.append("restore receipt scope is missing or overclaimed")
    if any(raw.get(key) is not False for key in ("cloud_mutation","personal_data_in_receipt","finance_or_trading_touched")): failures.append("restore receipt safety boundary is missing or unsafe")
    # The receipt is hash-bound to an immutable artifact, so historical proof remains valid;
    # future-dated or malformed evidence still fails closed.
    if tested is None or tested > now+timedelta(minutes=10): failures.append("restore receipt timestamp is missing or future-dated")
    return ({
        "state":"VERIFIED" if not failures else "BLOCKED",
        "tested_at":raw.get("tested_at"),"hash_match":source == restored and bool(SHA256.fullmatch(source or "")),
        "bytes_positive":isinstance(raw.get("bytes"),int) and raw.get("bytes",0)>0,
        "restore_opened":raw.get("restore_opened") is True,"archive_test_passed":raw.get("archive_test_passed") is True,
        "source_provider":raw.get("source_provider"),"scope":raw.get("scope"),"expected_entry_count":raw.get("expected_entry_count"),
        "opened_entry_count":raw.get("opened_entry_count"),"mutation_authorized":False,"full_disaster_recovery_proven":False,
    },failures)


def main() -> int:
    parser=argparse.ArgumentParser()
    parser.add_argument("--guardian-status",type=Path)
    parser.add_argument("--previous-guardian-status",type=Path)
    parser.add_argument("--restore-receipt",type=Path,default=ROOT/"state/restore-receipt.json")
    args=parser.parse_args()

    status_command=[sys.executable,str(ROOT/"scripts/owner_status.py")]
    if args.guardian_status:status_command += ["--guardian-status",str(args.guardian_status)]
    if args.previous_guardian_status:status_command += ["--previous-guardian-status",str(args.previous_guardian_status)]
    status_run=subprocess.run(status_command,cwd=ROOT,capture_output=True,text=True)
    status_path=ROOT/"reports/owner-status.json"
    status=load(status_path) if status_path.is_file() else {"overall":"BLOCKED","failures":["owner status missing"]}
    failures=list(status.get("failures",[]))
    if status_run.returncode != 0 and not failures:failures.append("owner status generation failed")

    workflow=(ROOT/".github/workflows/control-plane.yml").read_text(encoding="utf-8")
    dependabot=(ROOT/".github/dependabot.yml").read_text(encoding="utf-8")
    continuity=load(ROOT/"config/continuity-contract.json")
    ultimate=load(ROOT/"config/ultimate-extreme-god-tier.json")
    checks={
        "continuity_contract_safe":continuity.get("version") == 1 and all(value is False for value in continuity.get("boundaries",{}).values()) and all(continuity.get("operating_preferences",{}).get(key) is True for key in ("evidence_first","avoid_redundant_full_rechecks","reuse_fresh_passing_automatic_evidence")),
        "six_hour_schedule":"cron: \"17 */6 * * *\"" in workflow,
        "hygiene_gate_scheduled":"python scripts/hygiene_gate.py" in workflow,
        "agent_guard_scheduled":"python scripts/agent_guard.py" in workflow,
        "production_gate_scheduled":"python scripts/production_gate.py" in workflow,
        "evidence_readiness_scheduled":"python scripts/evidence_readiness.py" in workflow,
        "ch1_control_gate_scheduled":"python scripts/ch1_control_gate.py" in workflow,
        "owner_status_scheduled":"python scripts/owner_status.py" in workflow,
        "doctor_scheduled":"python scripts/owner_doctor.py" in workflow,
        "ultimate_status_scheduled":"python scripts/ultimate_status.py" in workflow,
        "ultimate_contract_safe":ultimate.get("name") == "ULTIMATE EXTREME GOD-TIER" and ultimate.get("score_policy",{}).get("never_claim_overall_100_until_all_external_evidence_passes") is True and ultimate.get("automation",{}).get("self_modify_or_auto_merge") is False,
        "status_attestation_fail_closed_wiring":status_attestation_safely_gated(workflow),
        "github_actions_update_monitor":"package-ecosystem: github-actions" in dependabot,
        "python_update_monitor":"package-ecosystem: pip" in dependabot,
    }
    for name,ok in checks.items():
        if not ok:failures.append("automation drift: "+name)

    receipt,receipt_failures=validate_restore_receipt(args.restore_receipt);failures.extend(receipt_failures)
    attention=list(status.get("attention",[]))
    if receipt["state"] == "UNVERIFIED":attention.append("no recent real restore receipt supplied; backup recovery remains unproven")
    recommendations=[]
    laptop_state=status.get("laptop",{}).get("state")
    if laptop_state == "UNVERIFIED":recommendations.append("Install/run Guardian V4 once on the owner laptop; do not weaken endpoint security.")
    elif laptop_state == "BLOCKED_BY_WINDOWS_POLICY":recommendations.append("Do not retry unchanged laptop packages, use Administrator mode, weaken endpoint security or relocate code; repository/cloud audits remain the active safe layer.")
    if receipt["state"] != "VERIFIED":recommendations.append("Perform a real owner-data restore test and retain only its privacy-minimal receipt.")
    if not status.get("toonbaazi",{}).get("release_ready",False):recommendations.append("Keep Toonbaazi originals until render, rights, QC and owner approval all pass.")

    overall="BLOCKED" if failures else "ATTENTION" if attention else "HEALTHY"
    report={
        "version":1,"generated_at":datetime.now(timezone.utc).isoformat(),"overall":overall,
        "failures":failures,"attention":attention,"checks":checks,"restore_receipt":receipt,
        "owner_status":status.get("overall"),"recommendations":recommendations,
        "safe_healing":{"reports_regenerated":True,"destructive_actions_attempted":False,"self_modification_attempted":False,"automatic_upgrade_or_merge":False},
        "boundaries":{"cloud_mutation":False,"laptop_mutation":False,"money_or_trading_action":False,"permanent_deletion":False},
    }
    REPORT.parent.mkdir(parents=True,exist_ok=True);REPORT.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    lines=["OWNER AUTO-DOCTOR",f"Overall: {overall}",f"Checks passed: {sum(checks.values())}/{len(checks)}","Safe healing: reports regenerated only","Cloud/laptop/money/permanent-delete mutation: NO"]
    if attention:lines.append("Attention: "+" | ".join(attention))
    if failures:lines.append("Failures: "+" | ".join(failures))
    TEXT.write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
    return 1 if failures else 0


if __name__=="__main__":sys.exit(main())
