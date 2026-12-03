# KHATTRI SUPREME V1 — One Roof Master Control Panel

This panel is the shared **status and local-preparation layer** for six separately scoped units. Kit definitions isolate identity, production, queues, credentials, and publisher authority; they do not imply deployed teams or live production. Facebook has its own kit, tools, and production team and may use only separately released CH2 source assets for Facebook-native output. Instagram has independent content and no cross-pillar inputs.

## Open the panel

- GitHub workflow: `.github/workflows/non-ch1-channel-kit-operations.yml`
- GitHub Actions summary/report code: `scripts/pillar_control_plane_report.py`
- Six-unit map: `config/supreme-v1-architecture-map.json`
- Kit index: `config/channel-kit-registry.json`
- Panel wiring contract: `config/master-control-panel.json`

Local read-only checks:

```bash
python3 scripts/master_control_panel_gate.py
python3 scripts/pillar_security_contract_gate.py
python3 scripts/supreme_v1_system_audit.py
python3 scripts/channel_kit_operations_gate.py
```

`CONTRACTS_VALID_NOT_DEPLOYED` or a successful audit means the repository contracts are structurally consistent. It is not a green light to publish, trade, or claim a live service. The GitHub summary shows two scoped ratios over the four non-CH1 kits: account-independent preparation and gate-reported operational readiness. Neither is overall One Roof completion, proof of live publishing, nor 24/7 uptime; a reported 4/4 operational result still does not attest a persistent host or platform-side publication. Its separate heartbeat line is report-only: `REPORTED_ATTESTED` means the audit fields agree, not that this renderer itself verified a live host.

The non-CH1 operations gate reads registry, kit, identity, review, draft, and manifest JSON only from regular files inside the checkout; any symlink component fails closed and cannot count as preparation or clearance. Regression tests cover symlinked registries, kit manifests, and CH2 review status. This is a local path-boundary check, not a substitute for rights, owner authority, account binding, or runtime evidence.

The test suite's `test_one_roof_workflow_contract.py` checks the GitHub workflow's source contract and guards its best-effort schedule, exact read-only permissions, pinned actions, isolated CH1/Trading markers, the report-step-only scope of its ephemeral GitHub read token, and short-lived sanitized report artifact. `test_one_roof_ch1_isolation.py` imports the One Roof and non-CH1 gate modules in a fresh subprocess and permits only the CH1 workflow-metadata bridge. The status/report CLIs also reject export destinations inside the checkout (including symlinked paths) so a report cannot overwrite repository state. These are configuration-regression checks, not runtime or uptime proof.

## Production-house roster

| Unit | Isolated local kit | Input boundary | Current roof scope |
|---|---|---|---|
| CH1 | Owner-reported existing lane; upload/readiness not reverified here | CH1 only | Five fixed workflow filenames plus allowlisted GitHub run metadata only; no workflow source, logs, artifacts, channel credentials, account mutation, dispatch, or write from this panel |
| CH2 | `channel-kits/ch2/kit.json` | CH2 only | Toonbaazi preparation; existing rights, identity, and publish locks remain |
| Facebook | `channel-kits/facebook/kit.json` | CH2 only, after exact release evidence | Separate team/toolchain, native preparation, isolated queue; no CH3 or Instagram inputs |
| Instagram | `channel-kits/instagram/kit.json` | No cross-pillar inputs by default | Separate identity and original-content preparation; canon remains a draft |
| CH3 | `channel-kits/ch3/kit.json` | CH3 only | Independent research preparation; account creation is not needed for local pipeline work |
| Trading | No production kit or queue | None | Locked status slot only; no strategy, financial data, credentials, or execution path is enabled |

Facebook's separate team may consume only the exact CH2 assets covered by a release receipt; it cannot create or upgrade CH2 review/rights state. The receipt writer is not implemented and no release receipt currently exists. A valid release would still grant no Facebook publishing authority. Instagram remains a separate original-content team with no CH2, CH3, or Facebook source reuse.

CH3's local pipeline includes a citation-coverage gate and a claim/source/hash-bound independent-review handoff. The handoff says `NOT_FACT_CHECKED`; it neither assigns a reviewer nor verifies claims. Empty feeds, placeholder drafts, missing rights, publisher bindings, and live runtime remain operational holds—not reasons to stop account-independent engineering.

## Vault, signature, and extension layers

- **Vault:** `config/pillar-security-contract.json` is the central *reference catalog*. It contains names such as `CH2_YOUTUBE_REFRESH_TOKEN_REF`, not secret values; `config/master-control-panel.json` also lists the Drive/Dropbox backup-identity reference placeholders. Each managed non-CH1 unit has its own namespace. CH1 is not enumerated or accessed here; Trading has no agent-accessible vault namespace. The local file-vault prototype is not for live credentials. Drive and Dropbox are not secret stores.
- **Visual signature:** `config/pillar-brand-signature-contract.json` gives each unit separate identity, watermark, branding, and disclosure rules. Asset references are intentionally empty until an approved unit-specific asset exists. Missing marks do not block local preparation; they do block a production-ready branded output. A visual watermark is not a cryptographic approval or rights grant.
- **Future extensions:** `config/one-roof-extension-hooks.json` defines pillar-scoped hooks for manifests, sources, content, rendering, rights, quality, publishers, storage, and status. It is declarative only: no plugin loader, dynamic import, remote code, or active plugin exists. Register a new module explicitly with its own manifest, tests, permissions, source boundary, and namespace. CH1 and Trading are excluded from extension execution.

## GitHub, Drive, Dropbox, and runtime truth

- **GitHub** is the source for code and workflow definitions. Its scheduled Actions checks are best-effort and use ephemeral runners; they are not a persistent 24/7 worker or publisher. The run report cross-checks completed-run creation/update ordering, conclusion, state, timestamp and age; missing, reversed, or implausibly old creation timestamps, future timestamps, or an invalid evaluation clock become `UNKNOWN`. Equal completion timestamps are resolved deterministically by numeric run ID, not API response order. The sanitized JSON and summary expose the heartbeat gate as `PASS` or `FAIL` with its step exit code. A stale or unverifiable heartbeat fails the report step after saving the summary, while the sanitized artifact is still uploaded. A previous failed run is reported but does not prevent a healthy current run from recovering. Even a fresh GitHub run is not a persistent-host heartbeat.

The scheduled-heartbeat gate applies only to the report step; local-job results remain separately recorded in `run.state`, and upstream job failures still affect the overall GitHub workflow.

| Prior scheduled-run state | Heartbeat gate | Interpretation |
|---|---|---|
| `FRESH_SCHEDULED_RUN` | `PASS` / exit 0 | A prior completed schedule is within the age limit; this is not a live-host heartbeat. |
| `NO_PRIOR_SCHEDULED_RUN` | `PASS` / exit 0 | Bootstrap case: no completed prior schedule is recorded. |
| `RECENT_SCHEDULED_RUN_FAILED` | `PASS` / exit 0 | Prior failure remains visible; the current run is allowed to recover rather than inherit a permanent red gate. |
| `STALE_SCHEDULED_RUN` | `FAIL` / exit 1 | No sufficiently recent completed schedule; report is saved and artifact upload is attempted. |
| `UNKNOWN` | `FAIL` / exit 1 | History is unavailable or inconsistent; never treat unknown as fresh. |

- The roof report shows only whether each isolated queue/inbox directory exists; it never reads queue items or creates entries. CH2's inbox remains ephemeral, and Facebook/Instagram local queues are created only by their explicit local-only option.
- **Google Drive** is reserved for versioned release records and backups. The connector integration is not wired to these workflows.
- **Dropbox** is reserved as an optional hash-matched backup mirror. No automated mirror is configured.
- Drive and Dropbox are storage, not compute. Neither holds credentials in this design. Current panel jobs do not write to either service.
- The target is laptop-off operation, but the repository does not attest a durable live host, publisher, or fresh 24/7 heartbeat. Activation remains `NOT_LIVE` until real operational integrations and evidence exist.

### Missed or uncertain publishing recovery

- Keep three facts separate: a scheduler trigger, a workflow conclusion, and a platform-side upload receipt. One Roof runs local contract checks and reads allowlisted GitHub run metadata; it cannot confirm a video or post was published, identify its cause of failure, or prove current platform state.
- CH1 rows such as `LATEST_RUN_NOT_SUCCESS`, `LATEST_RUN_ACTIVE`, `NO_DEFAULT_BRANCH_RUN`, or `UNKNOWN` are diagnostics, not permission to dispatch. Future-dated or internally inconsistent timestamps fail closed as `UNKNOWN`. CH1 remains outside this panel's write and retry path. A stale One Roof heartbeat means monitor trouble; it is not evidence that a publisher should be rerun.
- The local CH2 deny-only gate reports `authority_scope=LOCAL_CH2_GATE_ONLY`, `platform_publish_receipt_state=NOT_OBSERVED`, and `platform_publish_receipt_read=false`. Its `publisher_configured=false` describes only that gate: it does not inspect or invoke any separate publisher workflow, and it makes no claim about a prior CH2 result.
- Never blindly retry a publisher after a timeout or uncertain response: the platform may have accepted the upload even if the client missed the acknowledgement. Keep the outcome `UNKNOWN / RECONCILIATION_REQUIRED` until the existing platform-specific controls establish whether that exact artifact already landed; then follow that channel's existing authority and rights gates. This avoids duplicate posts without granting new publishing authority.
- A green CH2/Facebook/Instagram/CH3 preflight means only that its local checks ran; this workflow does not invoke their publishers. A later green One Roof report means its monitor ran again, not that a missed upload was recovered.
- **Publisher ledger (local, not wired):** `scripts/one_roof_publish_outbox.py` implements the durable per-pillar outbox/idempotency ledger below as an offline module with tests. It makes no network or publisher calls, is not connected to any publisher, and does not grant publishing authority. Its CLI (`summarize --root <dir outside repo> --pillar CH2`) is read-only. Design: bound to `(pillar, target, artifact hash)`, persist intent before the external side effect, and reconcile a provider operation/resource ID before any retry. Until a real provider integration, receipt path, and durable per-pillar store are deployed and tested, ambiguous external outcomes remain held.

### Other workflow boundaries

The architecture map also names `.github/workflows/ch2-daily-produce.yml` and `.github/workflows/channel-readiness-notify.yml`; both files are present in this checkout. One Roof does not call or dispatch either workflow. CH2's local publish-authority gate remains deny-only with no publishing adapter, and this panel cannot infer a provider upload from a local preflight. The readiness notifier is a separate, scheduled opt-in Telegram report path, not a live-host heartbeat or a dependency of this workflow. Workflow presence alone is not evidence of readiness or publication.

Local preparation is account-independent for CH2, Facebook, Instagram, and CH3. The panel keeps genuine rights, identity, account-binding, and safety controls for external actions; it does not invent approval or access, and it does not make the Owner's absence into consent. CH1's existing lane remains untouched, and Trading stays locked.
