# Personal Vault V2 — experimental source, safety hold

**Do not use this custom prototype with real files, passwords, or credentials.**
The current Windows setup, GUI, automatic-backup and removal *source* entrypoints
are held before they touch files or scheduled tasks. Historical ZIPs and any
previously installed copies were not changed by this source hold. Do not run
old removal or cleanup scripts on real data; preserve existing backups and
settings. If an old `OwnerSecureVaultV2Backup` task is present, the owner can
pause it in Windows Task Scheduler without deleting its files.

For the simpler owner-operated Drive vault described in the current request,
see [Owner vault and project plan](../docs/OWNER-VAULT-AND-PROJECTS.md). The
`.pvault` format below is different from Cryptomator; neither program can open
the other's vaults. Do not migrate or delete any existing vault automatically.

## Why the hold?

- The old GUI and automation could delete paths on failures, and the GUI could
  overwrite existing automation settings. Source guards are static changes,
  not proof about Windows or already-installed tasks. The automatic failure
  deletion in the held GUI and backup source has also been removed; successful
  test-restore cleanup and automation still need a safe design.
- In a disposable Linux fixture, the old `extract` used a directory rename
  that could replace an empty destination created after its existence check.
  The working-tree Node source now verifies first, creates the destination
  exclusively, and publishes each authenticated file with a no-replace hard
  link. This addresses that specific race on suitable local filesystems; it
  does **not** provide a general no-overwrite or adversarial-filesystem guarantee.
- An interrupted or failed extract can leave a **partial plaintext destination**
  or temporary plaintext file. It is retained rather than recursively deleted.
  Handle it privately and inspect it locally. Some filesystems do not support
  hard links; extraction fails rather than falling back to an overwriting rename.
- Parent links, path substitution by the same user, ACLs, concurrent cloud sync,
  power loss, Windows/junction behavior, secure deletion and recovery remain
  unverified. A destination is visible while extraction is in progress, so the
  result is not an atomic whole-directory publication.

## Historical prototype details

`vault.js` uses a custom `.pvault` format with AES-256-GCM, scrypt and an
encrypted manifest. Synthetic tests exercise creation, authentication, tamper
handling and restore; those tests are not a security review or proof of real
backup, cloud sync or recovery. `verify` streams to a discard sink; `extract`
materializes plaintext. The old Windows GUI and weekly DPAPI automation are
not verified and are held in this working tree.

Never send a passphrase, recovery key, token or private document in chat or
commit it to Git. Keep any actual vault recovery material private and separate
from the encrypted data. No real vault or passphrase has been created by this
work.
