# Owner Secure Control Center V1.9

## Safety hold — local source, not a deployment

The updated `control-center.ps1` deliberately stops before initialization or
launch. Its old automatic staging cleanup has been replaced with retention,
but Windows behavior, reparse points, extraction, ACLs and task effects remain
untested. Do not install or run the historical Control Center or Guardian
packages or their cleanup/removal scripts. Their ZIPs and already installed
copies are unchanged; the source hold does not stop a running older copy. An
owner may pause an existing `OwnerSecurityGuardianV4` task in Task Scheduler,
but this does not itself prove an already running instance has stopped.

The remainder describes the **historical intended design**, not an approved
installation, live service, verification or recommendation to proceed.

V1.9 combines three intentionally isolated owner-security modules without sharing credentials:

1. **Unfortunately Human Read-Only Verifier V9** — PowerShell-only exact `@unfortunatelyhuman_` / `UC...` proof using `youtube.readonly`.
2. **Owner Guardian V4** — limited current-user health automation for Defender, Firewall, SmartScreen, UAC, patch age, disk space, vault freshness, task health, private status, narrowly scoped cleanup, and a weekly read-only top-level C/D/E/F/G inventory that never guesses roles or changes files.
3. **Owner Secure Vault V2** — the existing encrypted, fully verified and test-restored backup system. V1.9 does not alter its passphrase or existing snapshots.

## Historical flow — do not execute while on hold

The former flow extracted the V1.9 ZIP and offered **INSTALL V9 + SECURITY
GUARDIAN**, followed by Google consent. Google consent is the only unavoidable owner action
claimed by that historical UI, not a complete list of present approvals or
prerequisites. Neither consent nor an old dialog establishes current channel
control, safe task installation, recovery, rights or release authorization.
Separate review and Windows validation are required before any future flow.

## Honest automation boundary

- Guardian runs at logon and every six hours while Windows is on. No local automation can operate while the laptop is powered off or disconnected.
- Guardian uses Windows built-in Defender commands. It requests stale signature updates and overdue quick scans, but Windows security policy can refuse them.
- Anti-phishing health covers Defender network/download protection and SmartScreen. It does not inspect or upload browsing history, email, URLs, cookies, or message contents.
- The updated source retains history and staging and disables automatic deletion. The historical package may still delete matching paths; its scope and reparse-point safety were not verified.
- Reports contain category status only—no credentials, OAuth tokens, passphrases, personal filenames, browsing history, or file contents.
- Automatic downloaded-code execution is deliberately prohibited. Safe upgrades remain versioned, hash-verified, tested, and owner-launched rather than silently replacing security code.
- “Never fail,” “always online,” and “only good news” are unsafe promises. The system reports attention honestly and fails closed instead of hiding risk.

## Private status and controls

Guardian keeps owner-SID-only local reports. If `D:\My Drive` exists, it also writes a minimal token-free status under `OWNER_SECURITY_STATUS` so it can sync to the owner's private Drive. No public/shared link is created by this package.

Historical module disable/remove launchers are not approved for execution. The updated source retains staging, including failed attempts; it does not establish that old staging is safe or disposable. Do not delete ambiguous paths without separate owner classification, backup and recovery evidence.
