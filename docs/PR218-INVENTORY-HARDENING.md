# PR #218: bounded inventory hardening

This modifies the existing `kit-source-v11.23/bridge_device_agent.py`; it does not introduce a second bridge or a remote command transport.

## Implemented

- Explicit roots and their named protected ancestors obey existing exclusions.
- Link roots, linked ancestors, child directory links, and Windows reparse attributes are refused. Metadata lookup errors fail closed.
- Only regular files reach optional content inspection; special files such as FIFOs are skipped.
- Integer-only file, per-file hash-size and directory budgets have hard ceilings. Directory exhaustion reports `max_directories`, not `complete`.
- Walk errors report `partial_io_error` without including exception text or private error paths.
- Secret-named ancestors cannot bypass policy through a selected descendant.
- Oversized files in optional hash mode are excluded before content firewall inspection.
- CLI rejects unknown/abbreviated flags before scanning. Partial output is labelled `BRIDGE_AGENT_PARTIAL` and returns exit code 2 instead of claiming success. Hash read errors also mark partial traversal.

## STOP and input enforcement follow-up

The existing agent now checks its kit/repository-parent STOP markers and CONTROL_PLANE_STOP before root discovery, during directory/file processing, between hash chunks and before output creation. STOP raises a dedicated interruption, CLI returns 2 and emits no new manifest when caught before output creation. These are cooperative checkpoints, not an atomic cancellation guarantee; an in-flight filesystem operation or firewall inspection cannot be interrupted by this helper. A STOP arriving after the final output checkpoint can still race the existing write.

`do_hash` must be an actual boolean, not a truthy string/integer. Rejected roots no longer appear in `drives_observed`. This does not make accepted roots fully inventoried, authenticate receipts or authorize content inspection remotely.

## Validation

Earlier local Python unittest discovery: 18 inventory safety tests, 27 bridge-contract tests, 15 operator command gate tests, and 287 v11.23/loop kit tests passed (347 total). After the STOP follow-up, inventory coverage is 24 cases, including file/env STOP, mid-traversal interruption, CLI no-output-on-stop, strict hash-mode typing and rejected-root observation. `test_kit_v1125.py` discovered zero unittest cases and is not counted as validation. Windows reparse attributes were mocked; FIFO/symlink fixtures ran on Linux. No native Windows verification, package rebuild, deployment, CI execution, publisher authorization, or release readiness credit is implied. Prior package/capsule hashes do not attest this changed source.

## Remaining limits

This is best-effort local metadata inventory, not an adversarial-filesystem security boundary. Path checks are not atomic with traversal/open: concurrent replacement can race them. Optional hashing retains its pre-existing scan/open race and per-file (not aggregate) byte limit. Actual hash reads now enforce that per-file limit even if a file grows after metadata inspection, with at most one sentinel byte beyond the limit; overflow yields a null hash and partial I/O status, never a successful digest. The firewall's own inspection remains a separate pre-existing operation. A growing-file regression passes in the 25-case inventory safety suite; this does not provide native Windows or adversarial-filesystem proof. Directory budgets bound visited directories, not the memory/time of enumerating a single huge directory. Skipped protected/inaccessible roots are not proof those roots were inventoried. `complete` means the permitted traversal finished, not full-device coverage.

The agent still has no network connection, remote shell, scheduler registration, unattended device identity, or transport. Its existing CLI still writes one local manifest and describes manual upload; that historical CLI is not being assigned to the owner. Do not use cloud status files as a command mailbox, resurrect retired bridge credentials, weaken STOP, or silently install anything. No manual owner action is required by this code-preparation batch.
