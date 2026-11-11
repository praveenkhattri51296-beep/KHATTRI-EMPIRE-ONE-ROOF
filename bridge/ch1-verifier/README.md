# Unfortunately Human read-only verifier

This Windows verifier proves which YouTube channel is authorized before any channel work is considered. It is deliberately **not** an uploader or editor.

## Security boundary

- Expected handle is fixed to `@unfortunatelyhuman_`.
- First successful check pins the exact `UC...` channel ID; later identity drift fails closed.
- YouTube authorization is exactly `youtube.readonly`. The program rejects unexpected scopes.
- The only write permission is `drive.file`, restricted to files this verifier creates.
- OAuth client and grants stay under `%LOCALAPPDATA%\UnfortunatelyHumanVerifier`, encrypted for the current Windows user with DPAPI and protected by an account-only ACL.
- No YouTube `POST`, `PUT`, `PATCH`, or `DELETE` path exists.
- The Drive status file is private by default. It contains identity, public/statistical health, and up to 25 recent uploads; it contains no OAuth token.

This verifier cannot apply the approved profile/banner, change descriptions, arrange playlists, alter privacy, delete, schedule, or upload. Those capabilities require a separate, narrowly reviewed owner-approved phase after identity proof.

## Requirements

- Windows 10/11 with PowerShell 5.1 and Node.js 18 or newer.
- A Google Cloud **Desktop app** OAuth client JSON with YouTube Data API v3 and Google Drive API enabled.
- The Google account/channel that owns `@unfortunatelyhuman_`.

## Run

1. Extract the ZIP to a trusted local folder.
2. Double-click `START-HERE.cmd`. It launches a separate, visible V4 setup window that stays open.
3. Setup automatically uses a single valid `client_secret*.json` found in Downloads, Desktop, or Documents. If none or several exist, select the Desktop OAuth client JSON when prompted.
4. Approve the private Drive status grant, then choose `@unfortunatelyhuman_` for the read-only YouTube grant.
5. Send only the short bridge code printed in the window. Never send the OAuth JSON, tokens, `%LOCALAPPDATA%` folder, or screenshots containing grants.

Setup does not register the scheduled task unless exact-handle verification succeeds. The task runs as the current user at logon and every five minutes with overlapping runs blocked. If setup stops, it automatically opens a token-free `UnfortunatelyHumanVerifier-SAFE-ERROR.txt` report on the Desktop; no manual log navigation is required.

## Stop or remove

- `Disable-Bridge.cmd` is the immediate kill switch. It retains encrypted local grants.
- `Remove-Bridge.cmd` unregisters the task and removes all local verifier files/grants. For complete server-side revocation, also remove the app at <https://myaccount.google.com/permissions>.

The private Drive status file may remain after removal and can be deleted manually in Drive.

## Operator validation

Run `node bridge.js status` from the installed `app` directory for secret-free local state. Logs are at `%LOCALAPPDATA%\UnfortunatelyHumanVerifier\verifier.log` and are intentionally token-free.
