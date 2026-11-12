# Owner Secure Vault V2

A visible Windows GUI for creating an owner-only encrypted backup, verifying every file, and performing a real temporary restore test before success is reported. It can optionally install weekly automatic snapshots without repeatedly asking for the passphrase.

## One-time setup

1. Extract the complete V2 ZIP. Do not run it inside ZIP preview.
2. Double-click `START-HERE.cmd`.
3. Choose one folder containing the important personal files you want protected.
4. Choose a separate encrypted-backup destination. For automatic cloud backup, choose a **local Google Drive or Dropbox sync folder** that already belongs only to you.
5. Enter a new unique recovery passphrase twice. Never send it through chat and never reuse a passphrase that appeared in chat.
6. Leave weekly automation enabled unless you prefer manual snapshots.
7. Click **CREATE + VERIFY + TEST RESTORE** and accept success only after `VERIFIED READY V2` appears.

The initial workflow creates an authenticated `.pvault`, streams a complete verification, restores it to a random Windows temporary directory, verifies hashes during restore, and removes only that temporary test copy. Source files and old vaults are never deleted.

## Automatic snapshots

If enabled after a successful test restore:

- the source folder, destination and passphrase are stored together only as a Windows DPAPI CurrentUser ciphertext under `%LOCALAPPDATA%\OwnerSecureVaultV2`;
- that directory receives a current-user SID-only ACL;
- a limited current-user scheduled task runs every Sunday at 8 PM and uses `StartWhenAvailable`;
- each run creates a new timestamped vault, verifies it fully, and never deletes an older verified snapshot;
- a failed newly-created snapshot is removed only when its own authentication verification fails;
- status is written locally without source paths, filenames, passphrases or secret values.

`Disable-Auto-Backup.cmd` disables future runs but retains encrypted settings and vaults. `Remove-Automation.cmd` removes the scheduled task and local DPAPI settings while retaining every `.pvault` backup.

## Cryptography and data handling

- AES-256-GCM authenticated encryption per file and encrypted manifest.
- scrypt (`N=131072, r=8, p=1`) with random 128-bit salt.
- Independent derived file and manifest keys.
- Unique 96-bit nonce per record.
- Filenames, relative paths, sizes, timestamps and hashes are encrypted.
- Existing output and restore destinations are never overwritten or merged.
- Symlinks and special files are rejected.
- Passphrases travel to the local Node process over redirected stdin only—not command-line arguments, files, logs, chat or cloud APIs.
- No telemetry, npm packages or network code exists in the vault engine.

## Honest limits

- DPAPI convenience protects secrets at rest, but malware running as the same unlocked Windows user may be able to decrypt them.
- The offline recovery passphrase is still required after computer loss; DPAPI settings alone are machine/user-bound.
- Arena cannot remotely scan the laptop. The one-time source selection defines what is protected.
- Choosing an ordinary local destination does not upload anything. Automatic cloud copies require an already-working local Drive/Dropbox sync folder.
- This is not a password manager or hardware security module.
- Secure deletion cannot be guaranteed on SSDs, sync services, snapshots or backups.
- No vault is trusted until create, verify and test restore all pass.

## CLI

The audited engine remains available:

```text
node vault.js create  --source <folder> --output <backup.pvault>
node vault.js verify  --vault <backup.pvault>
node vault.js extract --vault <backup.pvault> --destination <new-folder>
node vault.js inspect --vault <backup.pvault>
```

Interactive CLI prompts remain hidden. V2 GUI/automation uses the private `--passphrase-stdin` protocol.
