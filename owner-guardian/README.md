# Owner Guardian V4

## Safety hold — local source, not a deployment

The updated `guardian.ps1`, `install.ps1` and `remove.ps1` are deliberately
blocked before their operational code. Automatic cleanup has been removed from
this source; history, staging, old tasks and folders are retained. This is a
local, untested mitigation—not proof of Windows behavior or a deployed fix.
The historical ZIP and any installed copies remain unchanged and may still
attempt unsafe cleanup. **Do not install, run, or remove them with their
scripts.** If Guardian happens to be installed, an owner can pause the
`OwnerSecurityGuardianV4` scheduled task manually in Task Scheduler; a pause
alone does not prove an already running instance stopped. No task was paused by
this audit.

Owner Guardian is intended as current-user Windows security visibility. It is not a replacement for Windows security, a managed IT service, or an impossible guarantee that failures can never occur.

## Historical intended cycle — currently on hold

The historical design described the following logon and six-hour cycle; it is
not evidence that a task is installed, healthy, or running:

- checks Microsoft Defender or another registered antivirus, real-time protection, behavior monitoring, download scanning, network inspection, and signature age;
- requests a built-in Defender signature update only when signatures are old, and a quick scan only when the previous quick scan is older than seven days;
- checks all Windows Firewall profiles, SmartScreen, UAC, recent Windows updates, and system-disk free space;
- the historical vault-freshness check assumed a particular drive and location; the held source now reports vault status as unverified and probes no vault path;
- reports the V9 YouTube verifier and Vault V2 scheduled-task states;
- creates a weekly read-only top-level inventory of C:, D:, E:, F: and G: when present, flags protected-name groups, never reads file contents, never guesses drive roles, and never moves or deletes inventory items;
- automatically creates a local decision-support plan that holds protected, system-drive, reparse-point and unclassified items; retired-name matches are review candidates only, never deletion authorization;
- requires owner classification, selected-file SHA-256, independent backup, restore test, explicit destination and rollback proof before any later mutation can be designed;
- intends to keep detailed top-level names and the decision plan only in owner-SID local state; a separately configured status copy is designed to contain aggregate counts only;
- automatic deletion is disabled in the updated source; the older package may still remove history and staging without proven ownership;
- intends to write token-free local JSON/text status; the held installer now leaves cloud publishing off rather than guessing a cloud-drive location. Any future explicit destination requires separate review.

## Explicit non-goals

The historical design says Guardian never automatically deletes Downloads, browser data, Recycle Bin, arbitrary temporary files, personal files, videos, vault snapshots, or unknown caches. Its older cleanup implementation did not adequately prove ownership or defend all reparse-point cases, so that statement is not a tested safety guarantee. The design excludes third-party antivirus installation, weakened endpoint protection, Administrator mode, bypassed Google/Windows consent, silent browser-policy changes, and downloaded-code execution.

Anti-phishing protection is represented by Defender download/network protection and Windows SmartScreen health. No browsing history, URLs, email, cookies, personal filenames, file contents, credentials, OAuth tokens, or vault passphrases are written to reports.

## Installation and controls

Installation is on hold; do not extract or execute the historical package.
Windows would have to execute any future approved installer on the owner laptop;
chat cannot remotely execute code on an offline device. No laptop installation
or scheduled-task health is established here.

Use Task Scheduler manually if an existing task needs to be paused; do not run
an older cleanup/removal script. The updated `remove.ps1` deliberately changes
no task and removes no reports. Review, Windows fixture tests, and a separately
authorized publication/deployment procedure are required before any future use.
