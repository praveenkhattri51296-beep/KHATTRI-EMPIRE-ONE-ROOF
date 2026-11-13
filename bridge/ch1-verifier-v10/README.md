# Unfortunately Human Portable Read-Only Verifier V10

A materially different replacement path for the PowerShell-only V9 package. It does not bypass Windows policy: it uses CMD plus an existing Python 3 installation, requires no Administrator rights, installs nothing, creates no scheduled task and never weakens endpoint security.

## Safe flow

1. Run `START-HERE.cmd`. This is an offline preflight; it makes no network request and writes nothing.
2. In Google Cloud, the owner must use an installed-app OAuth client authorized for the YouTube Data API. Do not place that JSON in this repository or package.
3. Double-click `APPROVE-READONLY.cmd`. Select that local JSON in the secure file chooser.
4. Review the official Google consent screen. The requested scope must be exactly `youtube.readonly`; approval is always the owner's decision.
5. After approval, everything else is automatic: a nonce-bound PKCE loopback callback, one official `channels.list(mine=true)` read, exact-handle and channel-ID checks, token revocation, and atomic privacy-minimal receipt creation in Downloads. Windows Explorer selects the completed receipt for the owner.
6. `RUN-READONLY.cmd` remains an explicit command-line alternative. Inspect the receipt before providing it to the repository intake gate. All launchers preserve a failed verifier exit status rather than reporting false success.

## Hard boundaries

- No PowerShell, Administrator mode, policy bypass or installation.
- No upload/update/delete YouTube endpoint and no write scope.
- No token persistence. A receipt is withheld if revocation cannot be verified.
- No OAuth client configuration is bundled, copied, printed or included in the receipt.
- Owner consent remains mandatory; automation cannot click or accept it.
- A valid receipt proves read-only channel control only. It does not authorize branding changes or publishing.
