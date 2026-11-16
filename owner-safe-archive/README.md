# Owner Safe Archive V1

## Protected-artifact hold

The historical archive, its manifests, the vault package and related records
must not be opened, extracted, scanned, fetched or uploaded without specific
owner authorization. The source-checkout verifier now blocks before reads;
synthetic fixture results do not verify the historical bytes or a restore. This
hold does not protect against every other legacy tool: broad test discovery,
legacy hygiene/status checks and scanners remain outside the approved scope.

The historical design describes a storage and recovery archive, not an installer and not a merged security identity.

It preserves three separate owner systems side by side:

1. `UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip` — CH1 read-only YouTube owner-control verification. Owner OAuth consent is required. It cannot publish, update or delete.
2. `Owner-Guardian-v4.zip` — Guardian V4 package, preserved exactly. It is not installed or verified on the laptop, and the previously blocked PowerShell route must not be retried unchanged or bypassed.
3. `Owner-Secure-Vault-v2.zip` — encrypted personal vault implementation, preserved exactly. Its passphrase must remain local and must never be placed in this archive, chat, cloud metadata or repository files.

## Safety

- The three packages remain cryptographically separate and independently hashed.
- This archive has no launcher, autorun, installer, persistence, scheduled task or remote-control capability.
- The historical design says extraction performs no installation and grants no account, laptop, YouTube or cloud authority; extraction remains prohibited under the current hold.
- `ARCHIVE-MANIFEST-SHA256.json` binds every embedded package to its exact SHA-256 and byte length.
- The retired Owner Secure Control Center V1.9 is intentionally excluded because it embeds superseded CH1 V9 and an unchanged Guardian route that is not approved for retry.

Do not use these historical packages while the relevant safety and protected-artifact holds apply. Never treat Guardian V4, Owner Secure Vault V2 or CH1 Verifier V10 as the same system.
