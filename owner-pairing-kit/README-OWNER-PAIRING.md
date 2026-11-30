# Owner-Only One-Time Pairing Kit

**You must run every step of this kit yourself, by hand, on your own Windows
laptop.** The assistant has no remote access to your laptop and cannot run
any command on it from the cloud sandbox it works in — that is a hard
technical boundary, not a policy choice. This kit exists so the owner can
build local device identity without ever putting a secret in chat, in Drive,
or in this repository.

## What this is / is not

- This is **not** a revival of the old `BRIDGE-LAPTOP` bridge (`bridge.js`,
  `autopilot.py`, `install.ps1`, DPAPI vault, Drive command mailbox). That
  design is explicitly rejected — see
  `docs/BRIDGE-STATIC-REVIEW-AND-NEW-DIRECTION-2026-11-12.md` — because it
  stored a private key, OAuth tokens and a vault in Drive, used
  `ExecutionPolicy Bypass`, and ran a permanent unattended remote shell. None
  of that is reused here.
- This **is** the first concrete, safe step toward the architecture already
  described (but not deployed) in
  `config/laptop-owner-approval-bridge-contract.json` and
  `config/trinetra-sovereign-mesh-contract.json`: a device-generated identity
  that never leaves the laptop, an outbound-only read-only inventory, and a
  public fingerprint the owner confirms out of band.
- Running this kit does **not** turn on any remote access. `live_bridge_readiness`
  in the contract stays `0` until the owner has run these steps and reported
  the fingerprint back for pinning.

## Hard boundaries (enforced by the scripts, checked by tests)

- No network call of any kind. No download, no upload, no listener, no open
  port.
- The private key file is created once, locally, under your own Windows user
  profile, and is never displayed, copied, emailed, zipped, or uploaded by
  any script here.
- Only the **public** key fingerprint (a short hash, not a secret) is ever
  shown on screen or saved to a file you can read.
- No Administrator rights, no installer, no scheduled task, no autostart.
- Nothing here reads, moves, deletes, or hashes any file outside the one
  identity folder it creates.

## Easiest path: one double-click

Double-click **`0-START-HERE.cmd`**. It just runs steps 1 and 2 below for you,
one after another, in the same window — it adds no new capability of its
own, does not touch the network, and still never shows, copies, or uploads
the private key. When it says `DONE`, copy the fingerprint text it shows you
and send that back here. If you would rather run the two steps yourself, or
want to see exactly what each one does first, use steps 1 and 2 directly.

## Steps

1. **`1-GENERATE-LOCAL-IDENTITY.cmd`** — double-click it. It uses the
   OpenSSH client already built into Windows 10/11 (`ssh-keygen`) to create a
   fresh Ed25519 keypair fully offline, in
   `%USERPROFILE%\.owner-pairing-identity\`. If `ssh-keygen` is not
   available, the script stops and tells you how to turn on the optional
   "OpenSSH Client" Windows feature yourself — it does not install anything
   for you. If a keypair already exists there, it stops and asks you to
   remove it first, so a second run can never silently replace your identity.

2. **`2-SHOW-FINGERPRINT-ONLY.cmd`** — double-click it. It reads only the
   `.pub` file (never the private key) and prints its SHA256 fingerprint,
   then writes that same fingerprint to
   `%USERPROFILE%\Downloads\owner-pairing-fingerprint.txt` and opens it in
   Notepad. This fingerprint is not a secret — it is safe to paste back into
   chat or a commit.

3. Tell the assistant the fingerprint text (not the key file, not its
   contents). The assistant pins that fingerprint as the trust anchor in
   `config/laptop-owner-approval-bridge-contract.json`
   (`owner_signature_policy.trust_anchor_fingerprint_provisioned`) in a later
   step, once you confirm it matches what your screen shows. This is the
   "owner-local-out-of-band-confirmation" the contract already requires.

4. For a read-only hardware/software inventory you can hand-upload to Drive
   yourself, use the existing, already-reviewed
   `kit-source-v11.23\5-RUN-BRIDGE-DEVICE-AGENT.cmd`. It is unchanged by this
   kit. It writes one manifest file under
   `KHATTRI-BLIND-OUTPUT\SAFE-UPLOAD-TO-DRIVE\` for you to upload by hand —
   nothing here uploads it automatically.

## What pinning the fingerprint does **not** do

It does not open any remote session, does not install an agent, and does not
change `live_bridge_readiness`. Signing and verifying real command envelopes
with this identity is future work gated by the same contract (see
`bridge/ch1-verifier-v10/verifier.py`'s `TRINETRA / BRIDGE` skeleton), and
will stay refused (`envelope_is_executable() == False`) until that work is
reviewed and the owner explicitly turns it on.

## If something looks wrong

If at any point a script asks for Administrator rights, tries to reach the
network, or shows you private key material, stop and do not proceed — that
would mean the file was tampered with, not the design described here.
