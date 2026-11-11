# CH1 owner vault and pipeline security

The Dark Psychology channel stays separate from Toonbaazi and every other channel.

## What belongs in the vault

Only secrets and secret-bearing authorization material:

- channel-bound YouTube OAuth client/token material;
- future owner approval keys;
- encryption or reconciliation keys.

Pipeline code, scripts, video files, analytics, hashes and rights records do **not** belong in the secret vault. They remain reviewable and are bound by immutable hashes. Putting the whole pipeline in an opaque vault would make auditing and recovery weaker.

## Local encrypted vault

The local vault is `.secure/ch1-vault.json.enc`, ignored by Git. It uses OpenSSL AES-256-CBC with PBKDF2-HMAC-SHA256 (300,000 iterations), plus a separate scrypt-derived HMAC-SHA256 over the complete ciphertext envelope. Authentication is verified before decryption. Files must be regular, non-symlinked and mode `0600`; the vault directory is `0700`.

Initialize from a private passphrase file:

```bash
chmod 600 /private/path/pass.txt
python scripts/vault_control.py init \
  --passphrase-file /private/path/pass.txt \
  --consume-inputs
```

Add an OAuth JSON file without printing it:

```bash
chmod 600 /private/path/ch1-oauth.json /private/path/pass.txt
python scripts/vault_control.py put \
  --name youtube.ch1.oauth \
  --secret-file /private/path/ch1-oauth.json \
  --passphrase-file /private/path/pass.txt \
  --consume-inputs
```

`--consume-inputs` performs best-effort overwrite and unlink. SSD, filesystem and platform snapshots may retain older bytes; do not reuse a passphrase previously posted in chat. The vault is local encrypted storage, not a managed HSM and not an automatic cloud backup.

Status without unlocking:

```bash
python scripts/vault_control.py status
```

Status with a passphrase lists entry **names only**, never values.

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
