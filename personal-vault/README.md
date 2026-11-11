# Personal Encrypted Vault v1

Owner-only, dependency-free local encryption for personal files and folders. It creates one authenticated `.pvault` file suitable for backup to the already private Drive/Dropbox `PERSONAL_ENCRYPTED_VAULT` folders.

## Windows: one click

1. Extract the ZIP completely. Do **not** run it inside the ZIP preview.
2. Double-click **`START-HERE.cmd`**.
3. Choose **CREATE**, drag in a personal file/folder, and choose an output path.
4. Enter a **new** passphrase twice. Nothing appears while typing.
5. Choose **VERIFY** and verify the resulting `.pvault` before uploading it.
6. Upload only the `.pvault` file—not the original files or passphrase—to the private cloud folder.

Node.js LTS is required; no npm packages are used.

## Security design

- AES-256-GCM authenticated encryption for every file and the encrypted manifest.
- scrypt (`N=131072, r=8, p=1`) with a random 128-bit salt.
- Separate derived keys for file records and the manifest.
- Unique 96-bit nonce per encrypted record.
- Filenames, relative paths, sizes, timestamps and SHA-256 hashes are inside the encrypted manifest.
- Restore writes into a temporary directory and publishes it only after authentication succeeds.
- Existing output/destination paths are never overwritten or merged.
- Symlinks and special files are rejected to prevent ambiguous or escaped content.
- Source data is never automatically deleted.
- No network calls, telemetry, logs, npm dependencies or cloud credentials.

This protects cloud backups at rest, but it cannot protect a compromised/unlocked computer or a weak/reused passphrase.

## Mandatory rules

- **Do not reuse `pass.txt.txt` or any passphrase ever posted in chat.** Treat it as compromised.
- Never save the passphrase, recovery note, OAuth token, or raw private key beside the vault in Drive/Dropbox.
- Keep an offline recovery copy of the new passphrase in a physically secure place.
- Verify the vault after every creation and before deleting any local original.
- Keep at least two verified encrypted copies. A cloud folder alone is not a backup strategy.
- The tool never deletes originals. Delete or retain them only after your own recovery test.

## Command line

```text
node vault.js create  --source <file-or-folder> --output <backup.pvault>
node vault.js verify  --vault <backup.pvault>
node vault.js extract --vault <backup.pvault> --destination <new-folder>
node vault.js inspect --vault <backup.pvault>
```

Passphrases are prompted without echo. `--passphrase-file` exists only for private local automation and tests; avoid it for normal use.

## What this is not

- It is not a password manager or HSM.
- It does not grant YouTube OAuth access.
- It does not upload automatically; this avoids placing cloud credentials in the package.
- It does not claim secure deletion on SSDs, synced folders, backups or snapshots.
