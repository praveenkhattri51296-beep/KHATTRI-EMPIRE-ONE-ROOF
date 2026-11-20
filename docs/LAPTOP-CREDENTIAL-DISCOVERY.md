# Laptop credential discovery — held draft

## Current status

The owner reports C:, D:, E:, F: and G: on the laptop. This session has **no
connection to that laptop** and has not observed any of those drives, searched
for credentials, verified a Token Vault, or copied any credential. No particular
drive is assumed to be Google Drive or a vault mount.

`scripts/laptop_secret_candidates.py` is a **held prototype, not a laptop
agent**. Its command-line entry point refuses a real-device scan, including on
Windows. Only synthetic temporary roots have been exercised in this Linux
environment; the interactive CLI path, real NTFS reparse-point handling and
path-replacement races on a live Windows machine are still untested. There is no
flag that releases the hold. Do not remove the hold or use the prototype on real
files until it has had a separate safety review and Windows testing with
synthetic data.

What is prepared, and what a released run would show, is exactly three metadata
fields per match: **path, last-modified time, size in bytes**. The reporting
helper performs no open/read/mmap/decode, so a file's contents cannot reach the
terminal, a log or a chat. Nothing is copied, deleted, renamed, uploaded or
unlocked, and no Drive, GitHub or bridge call is made.

**Why `REAL_LAPTOP_SCAN_HELD` is still True.** `deployment/ch1_ch2_worker/worker.py`
asserts that exact string inside `probe_laptop_sovereign_posture()`. Flipping it
here would release a held capability and turn the laptop sovereign posture red in
the same commit. Release therefore needs a reviewed control change, not a
one-line edit.

The proposed inventory examines filename and filesystem metadata only, not file
contents; it is intended to exclude known protected names, vaults, financial
material, archives, browser data, password stores, and private-key extensions.
However, name filters cannot identify every renamed protected location, and a
path could be replaced between checking and enumeration. The prototype is not
an OS sandbox and cannot currently guarantee protected areas are untouched.
Filesystem metadata access may itself trigger operating-system or sync-provider
activity. A filename match would be only a candidate, not proof of a credential;
limits and exclusions mean no result could prove that none exist. Interactive
terminal output can also be logged or seen remotely.

## Safe next step

An owner-approved, short-lived, device-initiated connection would need to be
established through a genuinely available and reviewed mechanism; the current
bridge is only a contract and provides **no remote access**. Alternatively, the
owner can use Windows File Explorer's filename search, such as `name:token`,
`name:secret` and `name:credential`, **inside ordinary folders the owner has
selected** on each available drive. Choose only scopes without protected
subfolders. Do not search the protected Control Center, Owner Safe Archive or
KHATTRI areas, trading/finance material, browser profiles, password stores or
private keys. Search results can be incomplete. Do not share
filenames, paths, screenshots containing them, token values, recovery keys or
passphrases in chat; only share aggregate outcomes if needed.

Before placing real credentials in any vault, the owner must identify the
existing approved vault and independently verify its access, encryption, sync,
backup and an isolated restore using a dummy file. This has not happened here.
Do not create, rename, move, overwrite or delete an existing vault to make the
check work. Do not upload plaintext credentials or use the repository's
experimental vault prototypes for real secrets. Leave original files untouched;
any credential transfer, rotation or deletion needs the relevant approved,
verified destination and a separately reviewed, non-destructive procedure.
