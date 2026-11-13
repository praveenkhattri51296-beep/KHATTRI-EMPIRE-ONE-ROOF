# Unfortunately Human CMD-only Policy Diagnostic V1

This is a materially different, owner-run fallback for the Windows policy block recorded against Verifier V9. It is a **diagnostic only**, not a replacement verifier and not permission to retry V9.

## What it does

`START-DIAGNOSTIC.cmd` uses only Windows Command Prompt built-ins plus the standard read-only `where`, `reg query`, and `sc query` commands. It displays coarse `KEY=VALUE` signals showing whether:

- the CMD diagnostic launched;
- `powershell.exe` is discoverable (it is never invoked);
- machine/user PowerShell policy registry keys are set and visible (their contents are never displayed);
- the AppLocker service can be queried; and
- the standard WDAC policy-file location is observed.

## What it never does

- no PowerShell invocation or `ExecutionPolicy Bypass`;
- no Administrator request or endpoint-security change;
- no OAuth, browser, network, Google, Drive, or YouTube request;
- no file, registry, task, credential, token, or channel write;
- no copied-code relocation or V9 retry.

## Owner action

1. Extract the complete ZIP in a normal owner-chosen location. Do not use Administrator mode and do not weaken security.
2. Double-click `START-DIAGNOSTIC.cmd` once.
3. If Windows blocks it, stop. Report only `CMD diagnostic blocked`; do not relocate it or retry repeatedly.
4. If it opens, copy only the displayed `KEY=VALUE` lines to Arena. Do not share screenshots, usernames, paths, registry contents, tokens, or credentials.
5. Arena may record those exact lines only through `scripts/ch1_policy_result.py --record --input <key-value-file> --owner-confirmed`. The recorder rejects missing, duplicate, unknown or unsafe values and stores only coarse signals. Nobody may use `--owner-confirmed` unless the owner actually ran V1 and supplied the lines.

The output cannot identify every endpoint-security rule and cannot verify channel ownership. It only separates a broad CMD-launch result from the earlier PowerShell-only failure, so the next package decision can be evidence-based and fail closed.
