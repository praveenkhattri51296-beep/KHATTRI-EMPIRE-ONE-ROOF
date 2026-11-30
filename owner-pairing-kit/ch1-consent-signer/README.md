# CH1 Consent Signer — one-run tool

**What this is:** a single PowerShell script that builds and signs a CH1
publish-authorization (`consent.json` + `consent.sig`) without you typing raw
`openssl`/JSON commands by hand each time.

## One-time setup (already done if you followed the earlier steps)

1. OpenSSL installed on the laptop.
2. `owner-priv.pem` generated and sitting on this laptop only (never uploaded,
   never emailed, never put in Drive/Dropbox).

## Each time you want to authorize new CH1 videos

1. Copy `ch1-sign-consent.ps1` into the **same folder** as your `owner-priv.pem`.
2. Right-click it → **Run with PowerShell** (or open PowerShell in that folder
   and run `./ch1-sign-consent.ps1`).
3. Answer the three prompts:
   - which slots (comma-separated, or `all`)
   - how many days the authorization should stay valid
   - max uploads allowed in that window
4. It writes `consent.json` and `consent.sig` next to the script.

That's it — no manual JSON editing, no raw `openssl` typing, no multi-step
copy-paste. The private key never leaves this folder and this script never
uploads, emails, or prints it.

## What it will never do

- Never sets `trading_finance_access`, `delete_authorized`, `wipe_authorized`,
  or `cross_pillar_assets` to anything but `false` — these are permanently
  blocked, by design, no matter what you answer.
- Never calls the network. Never uploads anything. Never touches YouTube.
- Never reads or prints `owner-priv.pem`'s contents — only passes its path to
  `openssl` to sign.

## What happens to the output

`consent.json` and `consent.sig` are what the existing CH1 uploader
(`main.py` / the daemon) reads as `--consent-path` / `--consent-signature-path`
to authorize an upload for the slots and window you chose. They are not
secrets by themselves — they prove *that* you authorized something, not your
private key.
