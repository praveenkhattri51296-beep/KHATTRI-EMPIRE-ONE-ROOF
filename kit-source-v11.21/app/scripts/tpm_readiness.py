"""Local TPM / device-identity readiness check — read-only, collects nothing.

TRINETRA foundations (contract: ``trust_roots.eye_2_laptop``): before any
hardware-rooted identity can ever be used, the laptop must prove a TPM (or
equivalent) exists and is ready. This module only ASKS the OS for presence
booleans — it never reads keys, never reads serials, never unlocks anything,
never changes anything, and writes only ``runtime/tpm-readiness.json``.

Signals (each true / false / unknown — unknown is honest, never failure):
* Windows: ``Get-Tpm`` (TpmPresent / TpmReady) via PowerShell, no bypass flag,
  constrained to one read-only cmdlet. If PowerShell is missing or refuses,
  the signal is ``unknown``. Plus v11.11 TPM 2.0 signals from the read-only
  ``Win32_Tpm`` WMI class: ``SpecVersion`` (must contain "2.0"),
  ``IsActivated`` / ``IsEnabled`` — presence booleans only.
* Linux: ``/dev/tpm0`` or ``/dev/tpmrm0`` presence + ``/sys/class/tpm``
  listing; SecureBoot variable presence when readable.
* Anything else: all signals ``unknown``.

v11.11 also verifies the Ed25519 blind-inspector ceremony artifacts WITHOUT
exporting keys or prompting for anything: owner-pub.pem +
owner-attestation.json + owner-attestation.sig + blind-manifest.json must
exist under KHATTRI-BLIND-OUTPUT/SAFE-UPLOAD-TO-DRIVE/, the attestation
signature must verify with OpenSSL ``pkeyutl -verify`` against the PUBLIC
key only, and the manifest SHA-256 must match the attested value. The
private key is never read, never opened, never referenced.

Privacy rule: device serials, endorsement keys, PCRs and any identifier that
could track the machine are NEVER read. Only capability booleans leave this
module. Zero network.

``readiness`` is ``ready`` only when a present+ready TPM is positively
observed; otherwise ``not_observed`` with per-signal detail. This does NOT
pair, register, or trust any device — pairing stays an Owner ceremony.

Exit code is always 0 when the report is written; 1 only on write failure.

Usage:
    python -I -B app/scripts/tpm_readiness.py
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_TPM_READINESS_V1"
REPORT_NAME = "tpm-readiness.json"


def clean_path_arg(raw: object) -> str:
    return str(raw or "").strip().strip("\"'")


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except (TypeError, ValueError):
        return "\"<unprintable-path>\""


def _run_capture(argv: list[str], timeout: int = 20) -> str | None:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def parse_win32_tpm(text: str) -> dict:
    """Parse ``wmic ... Win32_Tpm get SpecVersion,IsActivated,IsEnabled``.

    Pure function — unit-testable with canned output. Returns booleans /
    "unknown", never identifiers.
    """
    out: dict = {"spec_2_0": "unknown", "activated": "unknown",
                 "enabled": "unknown"}
    for line in (text or "").splitlines():
        low = line.strip().lower()
        if "specversion" in low and "=" in low:
            val = low.split("=", 1)[1]
            out["spec_2_0"] = ("2.0" in val)
        elif low.startswith("isactivated"):
            out["activated"] = "true" in low
        elif low.startswith("isenabled"):
            out["enabled"] = "true" in low
    return out


def _probe_windows() -> dict:
    signals: dict = {"tpm_present": "unknown", "tpm_ready": "unknown",
                     "source": "powershell_get_tpm"}
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "Get-Tpm | Select-Object TpmPresent,TpmReady | Format-List"],
            capture_output=True, text=True, timeout=20, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        signals["source"] = "powershell_unavailable"
        return signals
    if proc.returncode != 0:
        signals["source"] = "get_tpm_refused_or_failed"
        return signals
    for line in (proc.stdout or "").splitlines():
        low = line.strip().lower()
        if low.startswith("tpmpresent"):
            signals["tpm_present"] = "true" in low
        elif low.startswith("tpmready"):
            signals["tpm_ready"] = "true" in low
    # TPM 2.0 detail: read-only Win32_Tpm class, booleans only.
    wmi = _run_capture(["wmic", "/namespace:\\\\root\\cimv2\\security\\microsofttpm",
                        "path", "win32_tpm", "get",
                        "SpecVersion,IsActivated,IsEnabled", "/value"])
    tpm2 = parse_win32_tpm(wmi or "")
    tpm2["source"] = ("wmi_win32_tpm" if wmi else "win32_tpm_unavailable")
    signals["tpm2"] = tpm2
    return signals


def _probe_linux() -> dict:
    signals: dict = {"tpm_present": "unknown", "tpm_ready": "unknown",
                     "source": "sysfs_probe"}
    tpm0 = Path("/dev/tpm0")
    tpmrm0 = Path("/dev/tpmrm0")
    sysfs = Path("/sys/class/tpm")
    try:
        present = (tpm0.exists() or tpmrm0.exists()
                   or (sysfs.is_dir() and any(sysfs.iterdir())))
    except OSError:
        return signals
    signals["tpm_present"] = bool(present)
    # Presence of the resource manager / sysfs entries implies the kernel
    # driver bound the chip; anything deeper would need privileged ioctls,
    # which this read-only module will not attempt.
    signals["tpm_ready"] = bool(present) if present else False
    if not present:
        signals["tpm_ready"] = "unknown"
    sb = Path("/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c")
    try:
        signals["secureboot_var_present"] = sb.is_file()
    except OSError:
        signals["secureboot_var_present"] = "unknown"
    return signals


def probe() -> dict:
    if sys.platform == "win32":
        return _probe_windows()
    if sys.platform.startswith("linux"):
        return _probe_linux()
    return {"tpm_present": "unknown", "tpm_ready": "unknown",
            "source": f"unsupported_platform:{sys.platform}"}


def _find_openssl() -> str | None:
    import shutil

    found = shutil.which("openssl")
    if found:
        return found
    if sys.platform == "win32":
        for cand in (
            r"C:\Program Files\Git\usr\bin\openssl.exe",
            r"C:\Program Files\Git\mingw64\bin\openssl.exe",
            r"C:\Program Files\OpenSSL-Win64\bin\openssl.exe",
        ):
            if Path(cand).is_file():
                return cand
    return None


def verify_blind_ceremony(kit_root: Path) -> dict:
    """Verify-only check of the Ed25519 blind-inspector artifacts.

    Reads ONLY the SAFE-TO-UPLOAD side (public key, attestation, signature,
    manifest). The private key path is never constructed, never opened.
    No passphrases exist in this flow, so none are ever prompted.
    """
    safe = kit_root / "KHATTRI-BLIND-OUTPUT" / "SAFE-UPLOAD-TO-DRIVE"
    need = {"pubkey": safe / "owner-pub.pem",
            "attestation": safe / "owner-attestation.json",
            "signature": safe / "owner-attestation.sig",
            "manifest": safe / "blind-manifest.json"}
    missing = []
    for label, path in need.items():
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size <= 0:
                missing.append(label)
            elif path.stat().st_size > 1024 * 1024:
                missing.append(f"{label}_oversized")
        except OSError:
            missing.append(label)
    if missing:
        return {"state": "absent", "missing": missing,
                "private_key_touched": False}
    openssl = _find_openssl()
    if openssl is None:
        return {"state": "openssl_unavailable", "private_key_touched": False,
                "note": "artifacts present but signature unverifiable here"}
    try:
        proc = subprocess.run(
            [openssl, "pkeyutl", "-verify", "-pubin",
             "-inkey", str(need["pubkey"]), "-rawin",
             "-in", str(need["attestation"]), "-sigfile", str(need["signature"])],
            capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"state": "verify_inconclusive", "private_key_touched": False}
    if proc.returncode != 0:
        return {"state": "signature_invalid", "private_key_touched": False}
    try:
        import hashlib

        manifest_bytes = need["manifest"].read_bytes()
        attested = json.loads(need["attestation"].read_text(encoding="utf-8"))
        want = attested.get("blind_manifest_sha256") if isinstance(attested, dict) else None
        got = hashlib.sha256(manifest_bytes).hexdigest()
    except (OSError, ValueError):
        return {"state": "manifest_unreadable", "private_key_touched": False}
    if want != got:
        return {"state": "manifest_mismatch", "private_key_touched": False}
    return {"state": "verified", "private_key_touched": False,
            "signature": "ed25519_openssl_verify_ok"}


def build_report(kit_root: Path | None = None) -> dict:
    signals = probe()
    ready = signals.get("tpm_present") is True and signals.get("tpm_ready") is True
    blind = (verify_blind_ceremony(kit_root) if kit_root is not None
             else {"state": "not_checked", "private_key_touched": False})
    return {
        "schema": SCHEMA,
        "checked_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "readiness": "ready" if ready else "not_observed",
        "signals": signals,
        "blind_inspector": blind,
        "identifiers_collected": [],
        "keys_touched": False,
        "device_paired_or_trusted": False,
        "note": ("presence booleans only; pairing a TPM identity stays an "
                 "Owner ceremony, nothing here trusts any device"),
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="TPM/device-identity readiness (read-only).")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--out", default=None, help="Output path (default <runtime>/tpm-readiness.json)")
    args = ap.parse_args(argv)

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / REPORT_NAME)

    report = build_report(kit_root)
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"TPM_READINESS_WRITE_FAILED err={type(exc).__name__}", flush=True)
        return 1

    print(f"TPM_READINESS_OK readiness={report['readiness']} "
          f"signals={json.dumps(report['signals'], sort_keys=True)} "
          f"network_calls=0 path={_diag_path(out)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
