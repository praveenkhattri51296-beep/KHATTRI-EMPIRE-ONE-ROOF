# CH1 owner vault and pipeline security

The Dark Psychology channel stays separate from Toonbaazi and every other channel.

## Owner's simple Drive vault request

The owner prefers one private master passphrase and convenient access on iPhone,
Mac and PC. The [simple setup plan](OWNER-VAULT-AND-PROJECTS.md) describes an
owner-operated Cryptomator vault in Drive, optional local biometric/keychain
convenience, separate recovery and conflict preservation. No actual vault,
passphrase, device enrollment or secret migration has been created or verified.
A shared unlocked human vault is not per-project service isolation; future bots
need separate, narrowly scoped service identities and secrets. A continuously
running worker also needs an explicit owner-approved secret-access approach.

The separate `personal-vault/` custom `.pvault` prototype has a Windows-source
safety hold and a partial Linux-tested restore race mitigation; it is not the
Cryptomator format, not reviewed for production and must not be used with real
data. Historical packages and installed copies have not changed.

## What belongs in the vault

Only secrets and secret-bearing authorization material:

- channel-bound YouTube OAuth client/token material;
- future owner approval keys;
- encryption or reconciliation keys.

Pipeline code, scripts, video files, analytics, hashes and rights records do **not** belong in the secret vault. They remain reviewable and are bound by immutable hashes. Putting the whole pipeline in an opaque vault would make auditing and recovery weaker.

## Local vault: safety hold

**Do not use this CLI or its Python API with live credentials.** The following
working-tree mitigations have synthetic Linux tests only; they are not a
security certification, Windows/laptop/cloud deployment, managed vault, or
successful recovery. No existing vault or secret has been migrated.

A disposable synthetic reproduction showed that the previous `--consume-inputs`
path could delete a symlink target, truncate a hard-linked sibling, or delete
the vault when supplied as the secret input. The local CLI now rejects that
option before path access and `shred_input` refuses. Inputs are not consumed;
there is no safe-delete guarantee. Older copies remain unchanged.

The updated implementation walks paths with pinned directory descriptors and
no-follow flags, rejects parent traversal, leaf and parent symlinks, hard links,
special files, loose permissions, duplicate entry names, identical CLI input
paths, and replacement of a read-only vault. Identical-path checks do not prove
the absence of every filesystem alias. It uses owner-private directories, bounded reads, identity
rechecks, no-clobber creation, staged writes and a nonblocking advisory lock
for cooperating processes. Secret bytes are retained exactly. Only one final
LF or CRLF is stripped from a passphrase file. Unauthenticated `status` checks
presence and permissions only; it does not validate the encrypted file. The
local encryption subprocess uses a root-owned `/usr/bin/openssl` through a
pinned descriptor and a restricted environment; unsupported layouts fail
closed instead of searching `PATH`.

These controls are **partial**. POSIX modes do not establish the complete ACL,
mount or machine trust model. Advisory locks do not stop noncooperating writers,
and a malicious same-user process can race the final identity check, rename or
stage cleanup; this is not an atomic compare-and-swap. A write or directory
sync error after publication can have an ambiguous outcome; inspect safely
before retrying. Filesystem-dependent locking/durability, backup, restore,
revocation, secure migration, other OSes and native Windows have not been
verified. Keep originals intact; do not use `--consume-inputs` on any older
copy. SSD, filesystem, cloud and backup snapshots may retain previous bytes.

The local `.secure/ch1-vault.json.enc` format uses OpenSSL AES-256-CBC with
PBKDF2-HMAC-SHA256 and a separately derived HMAC-SHA256. Encryption/decryption
currently requires Linux `/proc/self/fd` and the expected root-owned executable;
other environments are unsupported and fail closed. The format does not resolve
the filesystem and concurrency issues above and is not a managed HSM or an
automatic cloud backup. A folder named “vault” is not
proof of encryption or recoverability. For actual credentials, use a separately
approved managed secret store or owner-operated encrypted vault only after its
access controls, backup and recovery have been independently demonstrated;
never put secret values or passphrases in chat or ordinary reports.

## Production rules

- No token may be committed, logged, included in an artifact or copied into a report.
- Exact `UC...` channel identity must be pinned and verified through read-only OAuth before media initiation.
- Media must be freshly rendered, hash-bound, rights-approved and technically reviewed.
- Upload construction is private with a future `publishAt`.
- Durable duplicate claims happen before remote initiation.
- Ambiguous remote acceptance is held for reconciliation and is never blindly retried.
- Post-upload read-back must match video ID, channel, privacy and schedule.
- Public release requires explicit owner approval after private verification.

The GitHub production workflow is deliberately manual and review-only. It does not materialize secrets or invoke live publishing. Live activation requires a separately reviewed channel-bound vault adapter and authorized integration proof.
