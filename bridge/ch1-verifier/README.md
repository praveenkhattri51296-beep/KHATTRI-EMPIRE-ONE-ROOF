# Unfortunately Human PowerShell-only read-only verifier V9

V9 proves the exact `@unfortunatelyhuman_` YouTube identity without Node.js and without any YouTube write permission. V7 proved endpoint protection denied Node opening copied JavaScript. V8's stdin runner was also denied before OAuth. V9 removes Node from setup, OAuth, polling, and scheduled execution rather than weakening Windows security.

## Security boundary

- Windows PowerShell 5.1 and built-in .NET APIs only; Node.js is neither invoked nor required.
- Expected handle is fixed to `@unfortunatelyhuman_`; the first successful check pins the exact `UC...` channel ID and later drift fails closed.
- YouTube scope is exactly `youtube.readonly`. Every YouTube request is GET-only.
- `drive.file` can update only the private status file created by this verifier.
- OAuth client and grants are DPAPI-encrypted for the current Windows user inside an owner-SID-only folder.
- A copied-script and DPAPI preflight runs after ACL hardening and before Google OAuth.
- No scheduled task is registered until setup and exact identity verification succeed. A failed first poll disables/removes the task.
- Diagnostics contain no OAuth token or client secret. Kill switches disable or remove V5–V9 tasks.

The verifier cannot upload, edit, delete, rename, brand, schedule, or otherwise mutate a YouTube channel.

## One-time owner action

Google consent is an external security boundary and cannot be approved by chat or automation. On the owner laptop:

1. Extract the complete V9 ZIP to a trusted local folder.
2. Double-click `START-HERE.cmd`; do not run as Administrator and do not disable endpoint security.
3. If exactly one valid `client_secret*.json` exists in Downloads, Desktop, or Documents, V9 selects it automatically. Otherwise select the Desktop OAuth JSON once.
4. Approve the private Drive status grant, then the read-only YouTube grant and choose `@unfortunatelyhuman_`.
5. Wait for `SAFE READY V9`, then return to Arena and type `OAuth done`.

After success, a limited current-user task verifies the pinned identity every five minutes and at logon. Use `Disable-Bridge.cmd` to stop polling while retaining encrypted authorization, or `Remove-Bridge.cmd` to unregister tasks and remove known local verifier folders. Server-side access can be revoked at <https://myaccount.google.com/permissions>.
