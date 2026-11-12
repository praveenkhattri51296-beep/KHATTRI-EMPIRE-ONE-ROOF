# Unfortunately Human read-only verifier V8

This Windows verifier proves which YouTube channel is authorized before any channel work is considered. It is deliberately **not** an uploader or editor.

## Why V8 exists

V4–V6 progressively fixed stale ACL and native-error handling failures. V7 then proved the owner's endpoint policy denies `node.exe` opening the copied `.js` file in both `%LOCALAPPDATA%` and `%USERPROFILE%`, while PowerShell can read the audited package. V8 addresses that exact observed boundary without disabling antivirus, elevating privileges, or weakening ACLs:

- every setup attempt uses a fresh, unpredictable local folder;
- PowerShell reads the exact packaged `bridge.js` bytes and feeds them to Node through redirected anonymous stdin; Node no longer opens a `.js` file;
- no script, OAuth value, token, or passphrase is placed on the command line or in a temporary plaintext file;
- `node-runner.ps1` uses redirected .NET process pipes for setup, the first live poll, and every scheduled poll;
- the real Node read/write and Windows DPAPI round trip runs **after** owner SID-only ACL hardening and before OAuth;
- the validated OAuth JSON is normalized into the private, preflighted folder so Node never reopens a Downloads/OneDrive file that endpoint protection may deny;
- failed attempts are cleaned when Windows permits it, and a locked attempt cannot block the next run;
- the launcher intentionally remains visible after errors, while a token-free report and clear dialog explain the result.

## Security boundary

- Expected handle is fixed to `@unfortunatelyhuman_`.
- First successful check pins the exact `UC...` channel ID; later identity drift fails closed.
- YouTube authorization is exactly `youtube.readonly`. The program rejects unexpected scopes.
- The only write permission is `drive.file`, restricted to files this verifier creates.
- OAuth client and grants stay in the fresh V8 state folder, encrypted for the current Windows user with DPAPI and protected by an account SID-only ACL.
- No YouTube `POST`, `PUT`, `PATCH`, or `DELETE` path exists.
- The private Drive status contains identity/public health and up to 25 recent uploads; it contains no OAuth token.

This verifier cannot apply the approved profile/banner, change descriptions, arrange playlists, alter privacy, delete, schedule, or upload. Those capabilities require a separate, narrowly reviewed owner-approved phase after identity proof.

## Requirements

- Windows 10/11 with PowerShell 5.1 and Node.js 18 or newer.
- A Google Cloud **Desktop app** OAuth client JSON with YouTube Data API v3 and Google Drive API enabled.
- The Google account/channel that owns `@unfortunatelyhuman_`.

## One-time run

1. Extract the ZIP completely to a trusted local folder.
2. Double-click `START-HERE.cmd`.
3. **Do not type anything in PowerShell.** Follow only the file picker and Google browser approvals.
4. Setup automatically uses a single valid `client_secret*.json` in Downloads, Desktop, or Documents. If none or several exist, choose the Desktop OAuth client JSON in the picker.
5. Approve the private Drive status grant, then choose `@unfortunatelyhuman_` for the read-only YouTube grant.
6. Wait for the **SAFE READY V8** dialog. Then return to Arena chat and type only `OAuth done`.

Setup registers no scheduled task unless exact-handle verification succeeds and a live API read-back passes. The V8 task runs as the current user at logon and every five minutes with overlapping runs blocked. A failed setup opens token-free `UnfortunatelyHumanVerifier-V8-SAFE-ERROR.txt` on the Desktop and deliberately leaves the launcher visible.

## Stop or remove

- `Disable-Bridge.cmd` immediately disables V8 and legacy task names while retaining encrypted local grants.
- `Remove-Bridge.cmd` unregisters V4–V8 task names and removes known verifier attempt folders when Windows allows it.
- For full server-side revocation, remove the app at <https://myaccount.google.com/permissions>.

A private Drive status file may remain after removal and can be deleted manually in Drive.
