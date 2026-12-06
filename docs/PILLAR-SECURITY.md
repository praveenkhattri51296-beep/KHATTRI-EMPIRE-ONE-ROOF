# Non-CH1 pillar security primitives

This repository now contains tested local primitives for owner-signed approval,
replay rejection, and per-pillar local-vault scoping. They are **not** a
production deployment: no trust roots, platform credentials, managed vaults,
remote nonce service, or publisher wiring have been provisioned. See
`config/pillar-security-contract.json` for the machine-readable boundary.

## Scope and isolation

The new approval and vault facades accept only `CH2`, `FACEBOOK`, `INSTAGRAM`,
and `CH3`. CH1 remains protected/status-only and is deliberately rejected by
these components. Trading remains locked and is also rejected. These changes do
not add to CH1's write scope, alter its account or pipeline, unlock Trading, or
change channel publishers.

Existing source boundaries remain: CH2 is Toonbaazi-only; Facebook may consume
only an eligible hash-bound CH2 release; Instagram has no cross-pillar inputs
by default; and CH3 remains an independent research/source scope. Every
managed pillar needs its own trust root, secret store, platform identity,
credential set, queue, and approval namespace. A Drive connection or token is
not an owner-signing key or platform-publishing OAuth grant. Drive and Dropbox
are not secret stores.

## Ed25519 owner approvals

`scripts/pillar_owner_approval.py` verifies detached Ed25519 signatures over a
restricted canonical payload. `scripts/pillar_owner_approval_cli.py` provides
`prepare`, `assemble`, and `verify` commands. The verifier:

- accepts only a single `APPROVE_RELEASE` for one named pillar, one target, one
  artifact SHA-256, and one contract SHA-256;
- requires an independently pinned SHA-256 fingerprint of the exact DER public
  key; a public key included in an approval is never trusted;
- validates a 256-bit nonce, UTC issue/expiry times, and a maximum 300-second
  lifetime; rejects duplicate JSON keys, extra fields, malformed encodings,
  wrong bindings, expired approvals, and invalid signatures;
- reads no private key. Key creation and signing stay on the owner's
  separately controlled device; and
- returns `SIGNATURE_AND_NONCE_ACCEPTED_NOT_PUBLISHED` at most. It has no
  publisher, external-action, rights, account, or platform-credential authority.

The local `FileNonceStore` requires an existing owner-only `0700` directory and
uses an exclusive create plus file/directory sync to ensure only one local
claim wins. It never automatically removes claims. Its disk use grows, and it
is only a single-host prototype; distributed production needs a reviewed,
durable transactional replay store. Missing, corrupt, inaccessible, or
unsynced nonce storage holds the approval.

The verifier is deliberately **not wired into a publisher yet**. CH2's existing
owner-approved autonomy contract says one accepted sample clip removes the
per-episode human tap; requiring a fresh artifact signature would change that
contract. Facebook, Instagram and CH3 have channel-specific fail-closed
publisher code, but the account/channel bindings and owner authorization remain
unprovisioned; this Ed25519 verifier is not part of those flows. The new
primitives do not silently override the CH2 autonomy grant or grant authority
to another pillar. A decision to supersede that grant and wire release
signatures into the CH2 uploader needs explicit owner direction, per-pillar
trust enrollment, and a production replay store.

### Owner-operated flow (not run in this repository or agent sandbox)

First, on an owner-controlled device, generate a **different** Ed25519 key for
each pillar. Keep each private key offline or hardware-backed; never put it in
the repo, Drive, a report, a workflow secret, or chat. Use a private directory
and confirm each public-key fingerprint through an independent owner-controlled
channel. Do not accept a newly supplied public key as its own trust proof.

For example, after the owner has independently provisioned the CH2 public-key
fingerprint and has reviewed the exact artifact and release contract:

```sh
umask 077
openssl genpkey -algorithm ED25519 -out "$OWNER_PRIVATE_DIR/ch2-owner.pem"
openssl pkey -in "$OWNER_PRIVATE_DIR/ch2-owner.pem" -pubout -outform DER \
  -out "$OWNER_PRIVATE_DIR/ch2-owner.pub.der"
sha256sum "$OWNER_PRIVATE_DIR/ch2-owner.pub.der"

python3 scripts/pillar_owner_approval_cli.py prepare \
  --pillar CH2 \
  --target-id 'OWNER-REVIEWED-RELEASE-ID' \
  --artifact-sha256 'OWNER-COMPUTED-64-HEX-DIGEST' \
  --contract-sha256 'OWNER-COMPUTED-64-HEX-DIGEST' \
  --trusted-fingerprint-sha256 'INDEPENDENTLY-CONFIRMED-64-HEX-FINGERPRINT' \
  > "$OWNER_PRIVATE_DIR/payload.json"

openssl pkeyutl -sign -rawin -inkey "$OWNER_PRIVATE_DIR/ch2-owner.pem" \
  -in "$OWNER_PRIVATE_DIR/payload.json" -out "$OWNER_PRIVATE_DIR/signature.bin"
python3 scripts/pillar_owner_approval_cli.py assemble \
  --payload-file "$OWNER_PRIVATE_DIR/payload.json" \
  --signature-file "$OWNER_PRIVATE_DIR/signature.bin" \
  > "$OWNER_PRIVATE_DIR/approval.json"
install -d -m 700 "$OWNER_PRIVATE_DIR/nonces"
python3 scripts/pillar_owner_approval_cli.py verify \
  --pillar CH2 \
  --target-id 'OWNER-REVIEWED-RELEASE-ID' \
  --artifact-sha256 'OWNER-COMPUTED-64-HEX-DIGEST' \
  --contract-sha256 'OWNER-COMPUTED-64-HEX-DIGEST' \
  --approval-file "$OWNER_PRIVATE_DIR/approval.json" \
  --trusted-public-key-der "$OWNER_PRIVATE_DIR/ch2-owner.pub.der" \
  --trusted-fingerprint-sha256 'INDEPENDENTLY-CONFIRMED-64-HEX-FINGERPRINT' \
  --nonce-directory "$OWNER_PRIVATE_DIR/nonces"
```

Replace placeholders only on the owner's device; the example is not a valid
approval and must not be copied as one. `prepare` emits the exact canonical
payload bytes without a signature. The owner reviews those bytes and signs
them locally. The owner, not this tool, must calculate and verify the artifact
and contract digests. `verify` requires owner-private input files and reports
only a safe result code. A successful result consumes the nonce but does not
release or upload anything. For Facebook, Instagram, and CH3, use a distinct
key, fingerprint, nonce directory, target, and approved contract as applicable.

The CLI currently takes the trusted public key and its independently confirmed
fingerprint as separate arguments; no production trust-root registry has been
provisioned. Do not derive either from the approval envelope. Missing owner
confirmation means **do not use the verifier for an operational decision**.

## Per-pillar vault facade

`autopilot/pillar_secret_vault.py` assigns an owner-only local encrypted file
to each of the four managed pillars and restricts names to that pillar's
namespace (`ch2.*`, `facebook.*`, `instagram.*`, or `ch3.*`). It rejects CH1,
Trading, and cross-pillar names. The backing `autopilot/secret_vault.py` keeps
no-follow path checks, private-file checks, encryption/authentication, no-clobber
initialization, and conservative input handling. Synthetic tests verify
separate files and namespaces, and reject symlinked vault roots, pillar
folders, and vault files without mutating external targets.

This remains a local prototype, not a managed secret store or deployment. The
facade enforces different paths and names, but it does not enforce that
caller-supplied passphrases are unique and does not provide OS-user/service
identity isolation. The local vault is still under the safety hold in
`docs/SECRET-VAULT.md`; do **not** put live credentials in it. A production
setup still needs one independently reviewed managed vault and narrow provider
identity per pillar, tested backup, restore, rotation, revocation, and recovery.
No real token or key was read, created, migrated, or stored by this
implementation. `PillarSecretVault.get` returns secret bytes only to its
caller; callers must not log or report them.

`config/pillar-security-contract.json` is the central **reference catalog** for
future credential provisioning. Its `secret_reference_names` entries are
placeholder names only (for example, `CH2_YOUTUBE_REFRESH_TOKEN_REF`); they are
not environment values, tokens, or a claim that a managed vault exists. CH1 is
not enumerated or accessed by this catalog, and Trading has no agent-accessible
credential namespace. Configure each real value later in a separately scoped,
owner-controlled managed store—never in Git, a report, Drive, Dropbox, or chat.

## Verification and limits

The test suite generates throwaway keys and tokens in temporary directories,
then tests real OpenSSL Ed25519 signatures, canonical bindings, expiration,
wrong pins, replay, concurrent nonce claims, unsafe nonce directories, and
per-pillar vault isolation. Those are local synthetic tests—not proof of an
owner's signature, a hardware-backed key, a production nonce service, an
external security review, a live managed vault, OAuth consent, channel access,
or an active publisher. Existing publishing and quality/rights gates remain
independent and unchanged.
