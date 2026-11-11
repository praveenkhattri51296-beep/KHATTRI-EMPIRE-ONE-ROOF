# Unfortunately Human read-only verifier V5

This Windows verifier proves which YouTube channel is authorized before any channel work is considered. It is deliberately **not** an uploader or editor.

## Why V5 exists

V4 correctly stopped when Windows denied access to an old protected `bridge.js`, but retrying could not repair that stale ACL. V5 never overwrites V4 or an earlier failed V5 folder:

- every setup attempt uses a fresh, unpredictable local folder;
- `%LOCALAPPDATA%` is preferred and `%USERPROFILE%` is an automatic fallback;
- write access is tested before and after applying the owner SID-only ACL;
- failed attempts are cleaned when Windows permits it; a locked attempt cannot block the next run;
- the installer displays a clear READY/error dialog and exits—there is no PowerShell prompt where the owner must type commands.

## Security boundary

- Expected handle is fixed to `@unfortunatelyhuman_`.
- First successful check pins the exact `UC...` channel ID; later identity drift fails closed.
- YouTube authorization is exactly `youtube.readonly`. The program rejects unexpected scopes.
- The only write permission is `drive.file`, restricted to files this verifier creates.
- OAuth client and grants stay in the fresh V5 state folder, encrypted for the current Windows user with DPAPI and protected by an account SID-only ACL.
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
6. Wait for the **SAFE READY V5** dialog. Then return to Arena chat and type only `OAuth done`.

Setup registers no scheduled task unless exact-handle verification succeeds. The V5 task runs as the current user at logon and every five minutes with overlapping runs blocked. A failed setup opens a token-free `UnfortunatelyHumanVerifier-V5-SAFE-ERROR.txt` report on the Desktop.

## Stop or remove

- `Disable-Bridge.cmd` immediately disables both V5 and legacy V4 task names while retaining encrypted local grants.
- `Remove-Bridge.cmd` unregisters both task names and removes V5 attempt folders plus the legacy V4 folder when Windows allows it.
- For full server-side revocation, remove the app at <https://myaccount.google.com/permissions>.

A private Drive status file may remain after removal and can be deleted manually in Drive.
