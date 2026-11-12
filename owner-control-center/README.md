# Owner Secure Control Center V1.2

This is a one-time Windows launcher for two intentionally isolated security modules:

1. **Unfortunately Human Read-Only Verifier V7** — proves the exact `@unfortunatelyhuman_` / `UC...` identity using the least-privilege `youtube.readonly` scope and installs its existing security monitor only after verified success.
2. **Owner Secure Vault V2** — creates an encrypted vault, performs a complete authenticated verification, performs a real temporary restore test, and can install weekly encrypted snapshots.

## Exact one-time procedure

1. Delete or archive the extracted V1 folder. Copy `Owner-Secure-Control-Center-v1.2.zip` to the Windows laptop. V1.2 uses a fresh owner-only staging path on every run, so a stale locked V1 path is never reused.
2. Right-click it, choose **Extract All**, and open the extracted folder. Do not run it from inside the ZIP.
3. Double-click `START-HERE.cmd`.
4. Click **RUN ONE-TIME SECURE SETUP**.
5. In Phase 1, follow the V7 file picker and Google authorization windows. Google consent is an unavoidable security boundary; never paste an OAuth code, token, passphrase, or client secret into chat.
6. Continue only when V7 displays its successful exact-identity result.
7. In Phase 2, select the important source folder and an encrypted-vault destination, enter a strong unique passphrase twice, and optionally enable weekly snapshots.
8. Continue only when the Vault window displays **VERIFIED READY V2**.
9. Return to Arena and type only: `One-time setup done`.

## Honest limits

- This package does **not** bypass Google consent or Windows security.
- V7 is read-only. It cannot apply branding, rename channels, upload, or delete videos.
- The branding write phase remains blocked until exact identity is proven and current channel values are backed up. It will require a separate explicit least-privilege authorization because read-only credentials must never be silently escalated.
- Babloo/Toonbaazi identity and rename eligibility remain unproven; no mutation is attempted.
- The vault passphrase cannot be recovered. Keep an offline recovery copy outside the laptop.
- Local control-center state and vault automation settings are restricted with a current-user SID-only Windows ACL; DPAPI remains bound to that Windows user profile.
- Automation protects future snapshots but cannot guarantee access if the Windows profile/DPAPI keys, passphrase recovery copy, and all vault copies are lost.

## Emergency controls

V1.2 staging folders are uniquely named and removed on a best-effort basis only after a module exits. A locked earlier staging folder is bypassed, never trusted or reused. To access a module's documented disable/remove launcher later, extract its embedded ZIP from the Control Center folder. Existing encrypted backups and original files are retained.
