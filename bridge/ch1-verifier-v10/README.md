# Unfortunately Human Portable Read-Only Verifier V10

A materially different replacement path for the PowerShell-only V9 package. It does not bypass Windows policy: it uses CMD plus an existing supported Python 3.11-or-newer installation, requires no Administrator rights, installs nothing, creates no scheduled task and never weakens endpoint security. Older Python versions fail visibly before integrity checks, OAuth or network activity; the package never installs or upgrades Python.

## Safe flow

1. In Google Cloud, the owner must use an installed-app OAuth client authorized for the YouTube Data API. Do not place that JSON in this repository or package.
2. Download and fully extract the ZIP first; do not launch files from inside the compressed-folder view. `START-HERE.cmd` is an optional offline diagnostic that now keeps its result visible and points to the next launcher. Double-click `APPROVE-READONLY.cmd` to begin the real read-only verification and select the local JSON in the secure file chooser. No separate preflight is required.
3. Review the official Google consent screen. The requested scope must be exactly `youtube.readonly`; approval is always the owner's decision.
4. After approval, everything else is automatic: a nonce-bound PKCE loopback callback, one official `channels.list(mine=true)` read, exact-handle and channel-ID checks, token revocation, and atomic privacy-minimal receipt creation in Downloads. The receipt is read back and verified before success. Windows Explorer selects the completed receipt for the owner.
5. Before any OAuth action, the verifier checks every packaged file against `PACKAGE-CONTENTS-SHA256.json`; missing, incomplete or accidentally modified package contents fail closed. This is deterministic corruption/tamper detection, not a substitute for publisher code signing.
6. A repeat run never silently destroys prior evidence: an existing receipt is timestamp-archived before the new verified receipt is installed. A fail-closed error is shown in a local dialog so a double-click failure cannot disappear with the console window. Success adds no confirmation click. `START-HERE.cmd` remains an optional offline diagnostic, and `RUN-READONLY.cmd` remains an explicit command-line alternative. All launchers preserve a failed verifier exit status rather than reporting false success.

## Hard boundaries

- No PowerShell, Administrator mode, policy bypass or installation.
- No upload/update/delete YouTube endpoint and no write scope.
- No token persistence. A receipt is withheld if revocation cannot be verified.
- Token, revocation and channel API calls reject unexpected redirects, cap responses at 1 MiB and require a Bearer token before the owned-channel read; credentials are never forwarded to a redirected destination.
- The selected JSON must be an installed-app configuration with an official `*.apps.googleusercontent.com` client ID and official Google authorization/token endpoints. The official channel ID must match YouTube's exact `UC` identifier format.
- The loopback callback bounds query size and field count, rejects duplicated/empty/oversized security fields, retains only `state`, `code` or `error`, and suppresses Python runtime disclosure in local HTTP responses.
- Receipt freshness uses the official authenticated YouTube API response `Date`, normalized to UTC, rather than trusting the laptop clock. A missing, malformed or timezone-free official timestamp withholds the receipt.
- No OAuth client configuration is bundled, copied, printed or included in the receipt.
- Owner consent remains mandatory; automation cannot click or accept it.
- A valid receipt proves read-only channel control only. It does not authorize branding changes or publishing.
