# Owner Secure Control Center V1.8

V1.8 combines three intentionally isolated owner-security modules without sharing credentials:

1. **Unfortunately Human Read-Only Verifier V9** — PowerShell-only exact `@unfortunatelyhuman_` / `UC...` proof using `youtube.readonly`.
2. **Owner Guardian V3** — limited current-user health automation for Defender, Firewall, SmartScreen, UAC, patch age, disk space, vault freshness, task health, private status, narrowly scoped cleanup, and a weekly read-only top-level C/D/E/F/G inventory that never guesses roles or changes files.
3. **Owner Secure Vault V2** — the existing encrypted, fully verified and test-restored backup system. V1.8 does not alter its passphrase or existing snapshots.

## Recommended established-owner flow

1. Extract the complete V1.8 ZIP; do not run it inside the ZIP and do not use Administrator mode.
2. Open `START-HERE.cmd` and click **INSTALL V9 + SECURITY GUARDIAN**.
3. Google consent is the only unavoidable owner action: approve private Drive status, approve read-only YouTube, and choose `@unfortunatelyhuman_`.
4. After `SAFE READY V9`, Guardian installs automatically. Existing Vault V2 is not rerun.
5. Return to Arena and type `Automation ready` only after the final success dialog.

Separate buttons are available for V9, Guardian, and Vault maintenance. Do not rerun Vault setup merely to install Guardian.

## Honest automation boundary

- Guardian runs at logon and every six hours while Windows is on. No local automation can operate while the laptop is powered off or disconnected.
- Guardian uses Windows built-in Defender commands. It requests stale signature updates and overdue quick scans, but Windows security policy can refuse them.
- Anti-phishing health covers Defender network/download protection and SmartScreen. It does not inspect or upload browsing history, email, URLs, cookies, or message contents.
- Safe cleanup covers Guardian history older than 30 days and stale Control Center staging older than three days. Downloads, browser data, Recycle Bin, arbitrary TEMP files, personal media, and vaults are excluded.
- Reports contain category status only—no credentials, OAuth tokens, passphrases, personal filenames, browsing history, or file contents.
- Automatic downloaded-code execution is deliberately prohibited. Safe upgrades remain versioned, hash-verified, tested, and owner-launched rather than silently replacing security code.
- “Never fail,” “always online,” and “only good news” are unsafe promises. The system reports attention honestly and fails closed instead of hiding risk.

## Private status and controls

Guardian keeps owner-SID-only local reports. If `D:\My Drive` exists, it also writes a minimal token-free status under `OWNER_SECURITY_STATUS` so it can sync to the owner's private Drive. No public/shared link is created by this package.

Each embedded module has its own disable/remove launcher. Removing Guardian never deletes cloud status, personal data, browser data, vault snapshots, or Defender settings. V1.8 staging is fresh, owner-SID-only, and removed best-effort after each module exits.
