#!/usr/bin/env python3
"""Verify portable CH1 V10 package safety and deterministic preflight."""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "bridge/ch1-verifier-v10"
ZIP = APP / "UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip"


def main():
    fail = []
    expected = (APP / "PACKAGE-SHA256.txt").read_text().split()[0]
    if hashlib.sha256(ZIP.read_bytes()).hexdigest() != expected:
        fail.append("V10 package hash drift")
    with zipfile.ZipFile(ZIP) as archive:
        names = archive.namelist()
        content = {name: archive.read(name) for name in names}
        payload = "\n".join(value.decode(errors="ignore") for value in content.values())
    manifest_names = [name for name in names if name.endswith("/PACKAGE-CONTENTS-SHA256.json")]
    if (
        len(names) != 6
        or len(manifest_names) != 1
        or not any(name.endswith("/APPROVE-READONLY.cmd") for name in names)
        or any(name.lower().endswith((".ps1", ".pfx", ".pem", ".key")) for name in names)
    ):
        fail.append("V10 package content drift")
    else:
        manifest_name = manifest_names[0]
        prefix = manifest_name.rsplit("/", 1)[0] + "/"
        manifest = json.loads(content[manifest_name])
        observed = {
            name.removeprefix(prefix): hashlib.sha256(value).hexdigest()
            for name, value in content.items()
            if name != manifest_name
        }
        if manifest.get("schema") != 1 or manifest.get("algorithm") != "sha256" or manifest.get("files") != observed:
            fail.append("V10 extracted-content manifest drift")
    required_patterns = (
        r"https://www\.googleapis\.com/auth/youtube\.readonly",
        r'["\']code_challenge_method["\']:\s*["\']S256["\']',
        r'result\.get\(["\']state["\']\)\s*!=\s*state',
        r"revoked\s*=\s*revoke\(revocation_target\)",
        r"filedialog\.askopenfilename",
        r"temporary\.replace\(output\)",
        r"archive_existing_receipt\(output\)",
        r"json\.loads\(output\.read_text",
        r"Extract the entire ZIP",
        r"PACKAGE-CONTENTS-SHA256\.json",
        r"MINIMUM_PYTHON\s*=\s*\(3,\s*11\)",
        r"secrets\.compare_digest\(actual, expected\)",
        r"NoRedirectHandler",
        r"MAX_RESPONSE_BYTES\s*=\s*1024\s*\*\s*1024",
        r'token_type\.casefold\(\)\s*!=\s*["\']bearer["\']',
        r'client_id\.endswith\(["\']\.apps\.googleusercontent\.com["\']\)',
        r"CHANNEL_ID_PATTERN\.fullmatch\(channel_id\)",
        r"max_num_fields\s*=\s*16",
        r'server_version\s*=\s*["\']LocalReadOnlyVerifier["\']',
        r'response\.headers\.get\(["\']Date["\']\)',
        r'["\']observed_at["\']:\s*official_observed_at\.isoformat\(\)',
        r'Cache-Control["\'],\s*["\']no-store',
        r"Content-Security-Policy",
        r"messagebox\.showerror",
        r"TOKEN_PERSISTENCE=NO",
    )
    for required in required_patterns:
        if not re.search(required, payload):
            fail.append("V10 safety control missing: " + required)
    for forbidden in ("ExecutionPolicy Bypass", "videos.insert", "channels.update", "youtube.upload"):
        if forbidden in payload:
            fail.append("V10 forbidden capability present: " + forbidden)
    # The ZIP is canonical. The working-tree copy of verifier.py carries later
    # bridge work and no longer matches the sealed manifest, so preflight must
    # run against a fresh extraction of the shipped package, never the checkout.
    preflight_stdout = ""
    try:
        with tempfile.TemporaryDirectory(prefix="v10-preflight-") as tmp:
            with zipfile.ZipFile(ZIP) as archive:
                archive.extractall(tmp)
            roots = {Path(n).parts[0] for n in zipfile.ZipFile(ZIP).namelist() if n}
            root_dir = Path(tmp) / sorted(roots)[0]
            run = subprocess.run(
                [sys.executable, str(root_dir / "verifier.py"), "--preflight"],
                cwd=root_dir,
                text=True,
                capture_output=True,
                timeout=30,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            preflight_stdout = run.stdout
            preflight_ok = run.returncode == 0
    except (OSError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        preflight_ok = False
        preflight_stdout = f"preflight_error={type(exc).__name__}"
    if not preflight_ok or not all(
        row in preflight_stdout
        for row in (
            "POWERSHELL_USED=NO",
            "ADMIN_REQUIRED=NO",
            "INSTALLATION_REQUIRED=NO",
            "TOKEN_PERSISTENCE=NO",
            "AUTOMATIC_CHANNEL_WRITE=NO",
        )
    ):
        fail.append("V10 deterministic preflight failed")
    report = {
        "ok": not fail,
        "state": "PORTABLE_V10_PACKAGE_READY" if not fail else "BLOCKED",
        "package_sha256": expected,
        "powershell_used": False,
        "administrator_required": False,
        "installation_required": False,
        "token_persistence": False,
        "youtube_write_authorized": False,
        "owner_oauth_consent_completed": None,
        "owner_receipt_present": (ROOT / "state/ch1-owner-control-receipt.json").is_file(),
        "failures": fail,
        "truth": "Package-only preflight cannot determine whether owner consent occurred; consult the independent receipt gate. It cannot prove channel control or authorize writes/publishing.",
    }
    print(json.dumps(report, indent=2))
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
