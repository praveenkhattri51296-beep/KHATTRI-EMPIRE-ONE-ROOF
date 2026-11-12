# Owner Guardian V4

Owner Guardian is conservative, current-user Windows automation for security visibility and safe maintenance. It is not a replacement for Windows security, a managed IT service, or an impossible guarantee that failures can never occur.

## Automatic cycle

At logon and every six hours it:

- checks Microsoft Defender or another registered antivirus, real-time protection, behavior monitoring, download scanning, network inspection, and signature age;
- requests a built-in Defender signature update only when signatures are old, and a quick scan only when the previous quick scan is older than seven days;
- checks all Windows Firewall profiles, SmartScreen, UAC, recent Windows updates, and system-disk free space;
- checks freshness of the encrypted vault at `D:\My Drive\PERSONAL_ENCRYPTED_VAULT` without opening it or requiring its passphrase;
- reports the V9 YouTube verifier and Vault V2 scheduled-task states;
- creates a weekly read-only top-level inventory of C:, D:, E:, F: and G: when present, flags protected-name groups, never reads file contents, never guesses drive roles, and never moves or deletes inventory items;
- automatically creates a local decision-support plan that holds protected, system-drive, reparse-point and unclassified items; retired-name matches are review candidates only, never deletion authorization;
- requires owner classification, selected-file SHA-256, independent backup, restore test, explicit destination and rollback proof before any later mutation can be designed;
- keeps detailed top-level names and the decision plan only in the owner-SID local state; the private cloud status contains aggregate counts only;
- removes only Guardian history older than 30 days and stale Control Center staging older than three days;
- writes token-free local JSON/text status and, when `D:\My Drive` exists, a minimal status copy under `OWNER_SECURITY_STATUS` for private owner review.

## Explicit non-goals

Guardian never automatically deletes Downloads, browser data, Recycle Bin, arbitrary temporary files, personal files, videos, vault snapshots, or unknown caches. It does not install third-party antivirus, weaken endpoint protection, run as Administrator, bypass Google/Windows consent, silently change browser policy, or auto-execute downloaded updates. Those actions create more risk than they remove.

Anti-phishing protection is represented by Defender download/network protection and Windows SmartScreen health. No browsing history, URLs, email, cookies, personal filenames, file contents, credentials, OAuth tokens, or vault passphrases are written to reports.

## Installation and controls

Extract the complete ZIP and run `START-HERE.cmd` once. Windows must execute the installer on the owner laptop; chat cannot remotely execute code on an offline device. The scheduled task runs with limited current-user privileges.

- `Disable-Guardian.cmd` pauses automation and retains reports.
- `Remove-Guardian.cmd` removes the task and local Guardian reports, while retaining private cloud status, personal data, and vaults.

A status marked `ATTENTION` or `ACTION_REQUIRED` is intentionally honest. Guardian must not hide bad news; it records the affected category without exposing private content.
