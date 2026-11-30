# Khattri ka simple Drive vault + project plan

**Abhi status:** owner ke mutabik laptop par C:, D:, E:, F: aur G: hain.
Yeh owner-reported candidates hain, is session ne laptop ya drives ko observe
nahin kiya. Kisi fixed virtual-drive letter par dependency nahin hai.
Cryptomator ne pehle `My-Vault-01` ko unlocked dikhaya tha, lekin us waqt
virtual mount access verify nahin hua. Isse deletion ka conclusion nahin
nikalta. Vault file access, dummy-file test, cloud sync, backup aur restore
abhi verify nahin huye. Owner **sirf laptop** use karna chahta hai; iPhone setup
ya payment zaroori nahin. Koi secret chat mein nahin chahiye. 🔒

## Ek master passphrase, abhi sirf laptop

**Existing vault hai to naya vault mat banayein.** Neeche ke pehle teen steps
sirf naye setup ke liye historical guidance hain; existing vault ko recreate,
overwrite, rename ya move na karein. Pehle existing vault aur working mount ko
owner laptop par verify karein. Hamein us laptop ka direct access nahin hai.

**Cryptomator** laptop par encryption karta hai; Google Drive for desktop
encrypted vault files sync karta hai. [Official desktop download](https://cryptomator.org/downloads/)
available hai. iPhone app optional hai aur writing ke liye paid unlock ki
zaroorat ho sakti hai; abhi uski zaroorat nahin.

1. Current **Vault Name** box mein ek naya naam, jaise `My-Vault-01`, likhkar
   **Next** karein. Yeh naam hai, password nahin; agar naam pehle se hai to naya
   choose karein. Purana vault overwrite ya merge mat karein.
2. Storage location par **Custom Location → Choose** dabayein. Google Drive for
   desktop ke synced **My Drive** mein
   [PERSONAL_ENCRYPTED_VAULT](https://drive.google.com/drive/folders/1ovqUh0ggImpPeYDOcJ1aBaJ44mfYVdUh)
   parent folder choose karein, kisi existing vault ka folder nahin. Location
   field mein is parent ke neeche naya vault naam dikhna chahiye. Earlier C:
   proposal se Drive sync confirm nahin tha; Drive folder select karne ke baad
   naya path check karein. Drive folder na dikhe to pehle Google Drive for desktop install/sign in karke uska
   sync folder available karein; listed presets mein Drive ka na dikhna akela
   installation prove nahin karta. `Downloads` apne aap Drive sync nahin hota.
   Cryptomator khud sync tool nahin hai. Expert settings aayein to defaults
   rehne dein.
3. Password screen par ek **strong, unique master passphrase** sirf laptop par
   enter karein; chat, Git, email, logs, screenshots ya automation file mein kabhi
   nahin. Recovery key option choose karne par jo key aaye, use passphrase ki
   tarah private rakhein, jaise surakshit paper copy par. Use chat mein na bhejein.
4. Ab green **Unlock** dabayein aur apni passphrase sirf laptop par daalein;
   **Share** dabane ki zaroorat nahin. Khule hue Cryptomator virtual drive mein
   ek non-sensitive dummy file add karein—Drive par ciphertext wale vault folder
   mein directly nahin. Drive sync complete hone dein, phir lock/unlock karke
   file check karein. Important data move karne se pehle complete encrypted
   vault ka separate backup aur safe test restore karein. Agar passphrase aur
   recovery key dono kho gaye, vault unlock na ho sakega. Kisi aur device ko add
   karna optional hai; iPhone ke liye Face ID zaroori nahin.

**Mount kisi fixed drive letter par nirbhar nahin hai.** Vault folder ko delete,
rename, recreate ya move na karein. Agar existing vault app mein available ho,
Cryptomator ki vault settings mein supported mount option owner khud check karein.
Windows par installed volume type ke hisaab se [folder mount](https://github.com/cryptomator/docs/blob/main/docs/desktop/volume-type.mdx)
bhi available ho sakta hai; yeh machine par verify nahin hua, aur driver/settings
ko bina samjhe change nahin karna chahiye. Mount unavailable hone ka matlab data delete
hona nahin hai. Real credentials se pehle sirf dummy file, sync aur separate
backup/restore test karein. Password, recovery key, private logs ya secret values
chat/screenshots mein na bhejein.

Drive sign-in, local device biometrics, and the vault passphrase are distinct.
A bot name, a signed-in browser, or a folder title does **not** prove Khattri's
identity. Actual dashboard passkey login would require a real HTTPS domain,
server-side verification and the owner's device enrollment; none is installed
here. A compromised unlocked device/account can still expose accessible data.

**Storage aur RAM alag hain:** 1 TB durable storage ka target kam-se-kam
1,000,000,000,000 bytes ki verified provider allocation hai. Owner ka target
Google Drive ya owner laptop ki durable disk + Drive sync hai; Dropbox target
nahin hai. 2026-11-21 ke Dropbox quota read mein allocation 2,147,483,648 bytes
(2 GiB) aur used 182,036,211 bytes tha—sirf exclusion cross-check, target storage
nahin. Is session ke Drive connector mein account quota read available nahin tha;
Drive folder/package listing se total quota prove nahin hota. Laptop ki durable
disk aur Drive sync bhi device par verify nahin huye. Offline work ke liye local
disk chahiye; online aane par sync conflict ho sakta hai. RAM temporary working
memory hai, persistent files, backup ya cloud storage nahin. Koi paid upgrade,
plan change ya storage purchase nahin kiya.

**Sync rule:** ek file ko ek time par ek device se edit karein; switch karne se
pehle sync complete hone dein. Conflict aaye to dono versions preserve karke
review karein; automatic delete, merge ya overwrite nahin. Google Drive sync
alone is not an independent backup. No zero-conflict or zero-loss guarantee.

A fresh read-only Drive metadata check on 2026-11-21 found the known
`PERSONAL_ENCRYPTED_VAULT` at My Drive root, `shared=false`, with one owner
permission. It has two direct child folders, including the existing
`My-Vault-01`. That folder has seven direct items: Cryptomator-named config/key
files and one `d` tree. Metadata-only inspection found nested `.c9r`-named
files, consistent with encrypted-vault storage. No content was downloaded or
decrypted; this does not prove the vault unlocks, is complete, is synced to the
laptop, or has a tested restore. The separate `Privacy lock owner permission`
folder remains present. The earlier photo showed a same-named folder under the
`DO NOT TOUCH — KHATTRI HERE` folder; the owner subsequently stated that they
moved that same folder out themselves. Do not move it back, merge or delete
anything automatically. These are point-in-time metadata observations, not
proof of account quota, full exclusivity, backup, or recovery. This metadata
read made no changes.

## Bridge ZIP ka option — metadata-only

Owner ne Windows Downloads ke dated bridge ZIP aur one-time laptop access ka
option poochha. Is session ko laptop ya uske Downloads ka direct access nahin
hai. Connected Drive mein [BRIDGE-LAPTOP](https://drive.google.com/drive/folders/1qN-BXO968aKBwvuIJHZZyGGJ1A7iCpE3)
folder mila: latest metadata listing mein 17 active direct items aur unke andar
koi direct ZIP nahin tha. Active names ki `2026111` search mein koi match nahin
mila. Downloads wala ZIP isi folder ka hai ya nahin, aur connected Drive
laptop ke synced account se same hai ya nahin, yeh verify nahin hai.

Folder mein private-key, credential aur token jaise naam wali files bhi dikhi;
unka content nahin khola ya copy kiya. Four code/launcher files ke provider
MD5 aur sizes earlier incident inventory se match hue. Yeh metadata comparison
hai, authenticated integrity check, current bytes ki fresh review, Windows ZIP
match ya installed-runtime proof nahin. Earlier bridge static review ne
execution-policy bypass, background scheduling aur OAuth access risks report
kiye the. Isliye old ZIP ko abhi run/share na karein aur uske credentials reuse
na karein. Is inspection mein Drive ki file ya sharing change nahin ki. Drive
ka read-only content lock encryption nahin hai aur apne aap download rokta nahin.

Bridge laptop connection aur Cryptomator file encryption alag cheezein hain.
Short-lived, owner-approved, read-only laptop session ek future design target
hai; device enrollment, secure transport aur working one-time access abhi
verify nahin huye. Existing vault waise hi rakhein; credentials ya private
keys chat mein na bhejein.

## Projects without accidental mixing

- CH1 and CH2, Instagram, Facebook, Trading and future projects get **different
  project identifiers and namespaces**, not reused names or folders. CH1 stays
  English-only with no dubbing; A CLEAN, B DARK-VOICE-V3 and C FIRST-PIC-V3 and
  their own voices remain unchanged. These creative selections do not authorize
  publishing or establish rights.
- One owner-unlocked vault is convenient, but folders within it are **not**
  separate security boundaries: anyone/process with an unlocked vault can
  potentially access all of them. Future bots/workers need separately scoped
  service identities, permissions, storage and credentials per project. Never
  use the human master passphrase as a bot credential. A single password reused
  across separate vaults would not give strong compartmentalization.
- `autopilot/project_registry.py` is an **unintegrated local metadata prototype**.
  On an explicitly initialized, dedicated SQLite database it transactionally
  reserves an opaque project ID and proposed namespace, treats the same request
  ID plus same metadata as a replay, and refuses conflicting names or changed
  requests without replacing records. It creates no project folders, does no
  provider call and grants no access. It has no owner login. Project keys,
  platforms and IDs are stored as **plaintext metadata** in SQLite, so never
  put passwords, tokens or other sensitive content in those fields. It rejects
  attached databases and temporary schema objects (including TEMP triggers)
  on the supplied connection; use a fresh, trusted dedicated connection, not
  one shared with noncooperating code. This check is not a security sandbox.
- Its coordination is only for cooperating processes using **one local SQLite
  database** on a suitable local filesystem. Do not place the database in a
  Drive-synced or network folder: independent synced copies do not form a shared
  transactional ledger. Existing cloud folders, aliases, similar names, ACLs,
  account IDs and other machines are not inspected. Before actual integration,
  inventory existing projects and perform exclusive provisioning, access checks,
  reconciliation and backups. A successful reservation is not isolation proof.
- Use a new UUIDv4 request ID for a new reservation, and retain/reuse that same
  ID and metadata for a retry. A reused ID with changed details or an occupied
  key returns a conflict, preserving the old row. Database/I/O errors can leave
  an uncertain outcome: use the prototype's read-only `lookup_request` against
  the same trusted database before retrying. Do not log secrets or put them in
  project-key/platform fields.

## 24/7 ka seedha sach

The replacement session-only CH1 observer and its watcher reported an initial
match for the selected local files and were running at their last process check.
They are not a persistent host, cloud monitor, independent alert or 24/7 proof;
a quiet log does not prove ongoing health. A future always-on setup needs a
durable host, separate project-scoped service access, an independent
heartbeat/alert route and tested restart/restore. An
unattended worker cannot use a locked vault without an owner-approved way to
unlock or access the specific secret; storing access for automation changes the
risk. The existing controller write hold and other approval gates remain in
place. **Trading/fund movement always needs explicit owner sign-off.**

## Local checks, not deployment

- `python3 -B scripts/test_guardian_fixtures.py` runs the fixed allowlisted
  Guardian/controller/project-registry selection in a disposable source fixture.
- `python3 -B scripts/test_personal_vault_fixtures.py` runs only selected custom
  vault tests on synthetic data and source files, without reading old ZIPs.
- The existing custom `.pvault` prototype is **not** Cryptomator and is on a
  safety hold for real use. Its Windows source guards do not modify historical
  packages or installed copies. See [its current limitations](../personal-vault/README.md).

Official references: [desktop vault creation](https://github.com/cryptomator/docs/blob/main/docs/desktop/adding-vaults.mdx),
[iOS support and pricing](https://github.com/cryptomator/docs/blob/main/docs/ios/setup.mdx),
[iOS biometric/keychain behavior](https://github.com/cryptomator/docs/blob/main/docs/ios/vault-management.mdx),
[Google Drive support](https://github.com/cryptomator/docs/blob/main/docs/misc/supported-cloud-services.mdx),
[desktop recovery and keychains](https://github.com/cryptomator/docs/blob/main/docs/desktop/password-and-recovery-key.mdx),
and [sync conflicts](https://github.com/cryptomator/docs/blob/main/docs/desktop/sync-conflicts.mdx).

## Master Ecosystem Index & Canonical Vault (OWNER_SCOPED_PR_VALIDATION_V1)

Written 2026-11-19. Every `drive_id` below was resolved **live** through the Drive
API that day; each row carries the name and timestamp actually returned. Rows that
could not be verified say so instead of guessing. This block is a read-only map:
**it flips no flag and grants no authority.** The [V1 Master](https://docs.google.com/document/d/1ikVzqwWN40Dly8a2-kh258lvqWYHwHfHS6BgKqsOAnY/edit) is the single target rules reference. Verify its exact non-trashed object, parent and raw text export pin in `config/operator-command-contract.json`. [Former FILE-04 baseline](https://drive.google.com/file/d/1TX9rfq_lBSsQ8CF6-EMjAhBrVzPElUyr/view), [original FILE 04](https://drive.google.com/file/d/153apZwoAoIuR6vneJrMHz2_BAAUuNLpJ/view) and its [retired folder](https://drive.google.com/drive/folders/1SCcQWx6k9uZIrPVEyidW3YrTnLbwbByi) are historical; no same-title or archive fallback. This pin does not rewrite dated observations or grant access.
This map, the kit readme and `config/operator-command-contract.json` are
navigation only. Old copies stay untouched. No move, deletion, share, install,
vault access or publish grant follows from this map or from a title match.

| Row | Vault | Drive ID | Live name | Status |
| --- | --- | --- | --- | --- |
| A1 | Laptop kit release home | `1X952KgV2ZT8PTT92eJvLkiynUa_AcdW0` | `KHATTRI SUPREME V1` | One canonical home; feed review on hold. Historical v11.1/v11.2 inventory is not an update pointer. |
| A2 | Old Laptop Kit v10 | `15RNnX42GuburSAECYrmq0Kb5sovql6X2` | `00-KHATTRI-LAPTOP-24X7-CORE-V10` | ARCHIVED / SUPERSEDED — do not use |
| A3 | Legal YouTube Uploader Kit | `1AQGdK3-AAvqt0PLpgNuMZpKlHYNGu3W0` | `00-KHATTRI-YOUTUBE-LEGAL-UPLOADER` | ACTIVE reference kit |
| A4 | Master Continuity Vault (KHATTRI HERE) | `14hKKGyvGOrlhAM8dD9Jd7csC0IKe8Cxy` | `🚫 DO NOT TOUCH — KHATTRI HERE 🧿` | OWNER-PROTECTED — read only |
| A5 | Sleep-Income & Niche Research Lab | `1CkRlFYDDu7gzrjxOBtuQmO0w0bLxlJxv` | `06-LEGIT-AUTOPILOT-INCOME-LAB` | ACTIVE research only |
| A6 | Trading Bot Vault | `1enPc3ZXT7JbZJLsTWqmGu2CLW_XBb7uH` | `🚫 DO NOT TOUCH — MONEY TRADING BOT` | LOCKED — `trading_finance_access: false` |
| A7 | Personal Encrypted Vault | `1ovqUh0ggImpPeYDOcJ1aBaJ44mfYVdUh` | `PERSONAL_ENCRYPTED_VAULT` | OWNER-PRIVATE |

**Retired identifier (do not "fix" by creating a second file):** the ID
`1Oy3l5KJ-3J5jN7uRI7pgxTrxu8D5uBF8` never resolved (Drive API 404) and is now
**RETIRED**. It no longer appears in FILE 04's header or in RULE 26 — on
2026-11-19 the Owner replaced it, in place, with the canonical ID below.

**Observed 2026-11-25:** The existing FILE 04 folder is directly under A1.
At that time it contained the then-current FILE 04, the Guardrails reference and
[one inactive Archive](https://drive.google.com/drive/folders/19R7y97qIM6GPJsWC6I9eDfj7VcPdnGuy).
The readable old file, the nested 11-byte placeholder and the archive ZIP are
preserved there. They are not candidates for startup, even when a name search
finds the same title. The unavailable original, its damaged text and unseen
laptop-only files are not recovered by this listing. Read the live revision
and hash on the pinned Master above; never treat an older object or hash as current.
The retired ID still appears in read-only Brain `BOOT.md`, `CONTEXT.md` and
`CONTRACT.md`; do not follow it or edit those records as part of this cutover.

**Historical Unified Guardrails intake (2026-11-25):** The then-current FILE 04 description and
`ecosystem_index.owner_rules_references.unified_guardrails` in the existing
operator contract point to the same original Google Doc. Its text export was
byte-identical after the approved parent move (Drive metadata v19 → v20).
Rule 7 is still empty; the one-time-auth/auto-publish line does not change the
Owner Go-Live gate. This map does not make old packaged or Dropbox snapshots
current. Keep the original content and history; matching bytes are not delete
approval.

**Laptop handoff:** The [V1 release folder](https://drive.google.com/drive/folders/1X952KgV2ZT8PTT92eJvLkiynUa_AcdW0)
includes [tests and evidence](https://drive.google.com/drive/folders/1QxVQTxYKaoSQTPFBzD9fNW3APHU3cwHL),
[runtime proof](https://drive.google.com/drive/folders/14rr3k4X3Ywi5iSAmMpohnIaAxC498Qs2)
and [version history](https://drive.google.com/drive/folders/1TSjtVuHlOt3EHa7qiV8ilEnhxWMTiw3O).
Keep old tests as evidence and rerun reviewed tests against current source in
isolation; do not install test artifacts or legacy code. The archived v11.38
updater needs the old folder and ZIP names, so it will not discover the
canonical V1 pair; even an explicit path does not fix its filename matching.
Use the trusted staged `kit_version.py --review-v1-home` on the reviewed
local sync path with `--expect-version`, `--release-sha256` and
`--expect-main-commit` (the full 40-character reviewed GitHub `main` commit).
Obtain the expected ZIP hash and commit independently, not from the folder
being checked. It verifies one exact trio in `01-CORE-KIT`, including the
manifest's commit against the pin and the README's release identity, and
requires separate `03-RUNTIME-PROOF` and `09-VERSION-HISTORY` directories.
It does not authenticate the build or inspect installed bytes or history.
Wrong commit, loose release or conflict copy holds review without writes.

**Readback after a separately approved install:** The same trusted checker has
`--verify-installed-v1-home` for the reviewed physical `CORE-LIVE` slot,
using the same version/hash/commit pins. A version string alone cannot pass:
this compares `VERSION.json` and a fixed list of kit files to the verified
release bytes, including the updater, guards, mirror, both shipped worker
paths, and the notifier if present. The six shipped policy snapshots (schedule,
operator, device bridge, intervention budget, charter, and retention/§17) are
required for release review and compared by installed byte readback. Linked/reparse paths
and missing, changed or unreadable files hold. The checker does not enumerate
the install or read keys, other local settings, runtime data or history. A
match is a local timestamped comparison, not a claim that a process is running,
a device is authenticated, or a receipt reached Drive.
It never applies an update or grants unattended laptop access.

**One V1 entry (branch candidate):** [1-Tap Start Here](../kit-source-v11.23/1-TAP-START-HERE.md)
is navigation, not an updater input. After an independently verified release
and existing native runtime, `0-ONE-TAP-V1.cmd` runs the same two staged
content recipes as the existing scheduler (`stage1-topics.json` and
`stage1-ideas.json`). The fixed Windows slot, saved pin, installed bytes,
logon definition, one feed and current native observer/updater reports must
agree first. One-Tap re-reads the same logon definition after install readback
for status, or after loading the pinned recipe and before starting prep. A
changed or unreadable definition holds; the query does not edit or start the
task. A recent report can outlive a stopped runner. After the final task query
and before each output, One-Tap still checks current evidence and whether the
reported worker, mirror, scheduler and updater are live in their expected
Windows Jobs. These checks are read-only, not provider or 24/7 proof. If the
canonical `CORE-LIVE\KHATTRI-SUPREME-V1` route is the supervisor's existing
junction, only its exact known sibling
`Khattri-Sovereign-Core-v11` is accepted as the physical install. One-Tap,
the mirror and subsequent Stage-1 use that one install. Wrong targets,
ordinary links, and a changed junction during prep hold the affected work;
nothing creates or repairs the alias. STOP (including `CONTROL_PLANE_STOP`),
PAUSE, security halt, rollback markers and release/route ambiguity still hold
prep. Both topic and idea recipes recheck the route after rereading the input.
They promote only their unchanged staged bytes, and count a reused output only
while the same file still matches. Linked or changed scratch and competing
outputs are left in place; an affected item does not block independent items.
No new task, watcher, guide copy, feed, updater apply, or cross-provider sync
is required by this path. The user need not click again for later scheduled
prep. A successful prep pass is not observed logon or live deployment proof.
The existing CORE-LIVE updater watch observes only the bound `01-CORE-KIT`
release against the saved pin and installed bytes. A missing, changed or split
feed holds; the watch does not apply a newer archive, scan history or choose a
backup feed. The shipped updater has no apply or rollback mode on any OS;
calling an old CLI flag on a mounted copy must not invoke the legacy swap.
Startup, One-Tap and proof handoff hold on pending update/restart as well as
rollback markers. A retry does not clear those markers or move any backup.
An interrupted multi-file swap still requires separately reviewed stopped
recovery. In disposable POSIX fixtures a handled move or self-check failure now
returns the staged items to the backup without deleting them. If a destination
is occupied, the fixture leaves all conflicting copies in place and reports
incomplete recovery. This does not prove power-loss recovery or Windows behavior.
A native receipt must identify the exact reviewed commit and kit hash, show the
old writer stopped before any changes, and show preserved dispatch claims, quota,
halt flags, the binding and original reservation lock/witness, and both versions.
The Linux fixture checks the lock's bytes and file identity, not the Windows
filesystem or Job Objects. Verify recovered bytes and owned jobs on Windows
before crediting cutover. Do not run the legacy swap to obtain that evidence.
The shipped One-Tap guide moves with an approved update; the previous guide
stays in its existing kit backup and unrelated Markdown is not replaced.

One-Tap shows counts in its local window. The next regular Stage-1 run
reconciles the same outputs and reports redacted counts via the existing
`SYSTEM-MANIFEST.json`; there is no second proof writer. While pinned evidence
is current, the existing proof also shows paper trading's source timestamp
from `nightly-status.json`. A paper sample expires 180 seconds after its own
`updated_utc`, not 180 seconds after a report sync. This check never forwards
trade details, credentials, logs, paths or accounts and never dispatches
trading work. Cloud navigation and historical releases stay unchanged until
cutover verification; this branch is not a deployed kit.

**Navigation readback (held, no cloud write):** The existing Drive root
`1-TAP-START-HERE.md` (revision 7) and Dropbox V1-home guide (rev
`0166128c7cf9f85000000033cc3ff71`) still point to older FILE-04 records. Neither
is current authority. The branch guide points to the exact pinned V1 Master;
the freshly verified revision 20 export matched the existing size and hash.
Do not publish a second guide, overwrite a changed provider revision, repoint
an updater, or treat documentation alignment as rollout.

**Observed 2026-11-25:** Drive had the V1.40 trio in `01-CORE-KIT` and
V1.42/V1.43 at the root. Their ZIP members match their indexes, but V1.40 lacks
`app/scripts/core_supervisor.py` required by this checker, V1.42 has an
abbreviated build commit, and V1.43 reports a dirty build. None is cleared by
this check for cutover. The two loose trios can be reviewed for a parent-only
move to the existing `09-VERSION-HISTORY`, never as a promotion. First verify
that the laptop updater is paused or that its reviewed route is unaffected;
changing the files visible to a running watcher can change its selection.
A move needs exact approval, destination collision checks and a readback of
IDs, hashes and permissions. Keep old tests, data, and logs in their existing
homes. Do not point an updater at history or create a parallel feed. Matching
Drive/Dropbox bytes do not clear the split feed, and moving V1.43 into the child
folder would not fix its historical dirty build pin. Keep the trios unchanged
while the system checks for a reviewed, clean exact-main candidate. A live apply
still needs its own approval, backup and rollback, matching CI, and fresh matching
device proof. Package review does not connect the bridge.

**Reconciliation (2026-11-25, read-only):** Drive has eight root spec Docs.
Two have the same display name but different IDs and text; one of those
shares its body (not its title) with the V5 Doc. Treat all eight as reference
material, not rules or permission. Preserve their original links and content;
review the title collision before any separately approved archive move. The
nine observed kit files also match Dropbox copy sizes and content hashes.
Dropbox has V1.42/V1.43 in its `01-CORE-KIT` and V1.40 in its history. Keep
those as records, not a second feed. Both reviewed proof folders are empty.
The historical Drive runtime's last observed updater receipt reported
`11.38.0`, `once` at `2026-11-24T20:28:11Z`. A read-only recheck on 2026-11-27
verified the bytes of that receipt and of the old mirror's last reported pass
at `2026-11-24T20:33:29Z` (three files reported copied). The old heartbeat also
has a November 24 provider timestamp. No current V1 proof was listed in the
separate Drive or Dropbox proof folder. These old records show past activity;
they do not identify the current install, prove a paused updater, or show that
today's laptop or phone is offline.

**Old bot / apply paths:** `app/scripts/telegram_status_notifier.py` exists in
the V1.43 ZIP and the matching repo kit source. The standard startup and
sidecar paths do not call it. It is a separate status notifier, not the updater
or uploader; device use is unverified. Do not start it or read its trading
inputs or credentials from this workflow. Do not revive retired bridge/bot
routes. In the process-ownership candidate, the existing supervisor is the
only Windows runner owner, the updater observes the pinned feed, and shortcut
`9-APPLY-PENDING-UPDATE.cmd` holds without applying or starting anything.
The scheduler no longer discovers a legacy sync folder for backup or health.
They use the same bound, pinned local release comparison; an explicit path
can only match the existing feed. A split, replaced, linked or unavailable
release holds that check without selecting history or starting an updater.
The comparison does not prove provider delivery or permission to update.
The scheduled backup check reads only fixed kit files against the newest
recognized backup manifest. It does not execute that backup's checker, copy
private files, or prove a restore or 3-2-1-1-0 coverage. A read-only comparison
of the archived v11.31 ZIP verified 40 manifest-scoped files as a partial
backup check. It lacks the current phone assets and is not an install target.
The candidate integrity guard preserves existing halt markers and does not
load or restore from a backup when kit bytes drift. Recovery requires a
separately reviewed stopped installation. Older installed scripts may behave
differently. A mirror HOLD is not proof that an older updater stopped.
Verify the native processes and reviewed route
before any cutover; leave unknown jobs (including PM2) and archives untouched.
Local draft builds are rehearsal artifacts only. Build a live candidate from
reviewed `main` after the release and device gates are satisfied.

**V1 status link:** After device and Drive-folder review, bind the existing
synced proof folder once on the laptop as described in the kit README. The
watcher then writes one derived `03-RUNTIME-PROOF/SYSTEM-MANIFEST.json`. It
retries when Drive disappears but won't switch to another same-name folder,
create a fallback, overwrite another writer's report or cross a pause,
security halt, or rollback. The binding is a local filesystem check, not
provider or device authentication. On each pass it rechecks the reported
`01-CORE-KIT` route, the immediate feed layout and fresh local signals. A
split or ambiguous feed stays on hold in the report. When the same bound
route and fresh evidence match again, normal status resumes without a prompt.
A report of the whole V1 home is not the exact `01-CORE-KIT` route. By
itself this is a name/type and reported-status check, not a byte comparison.

**Pinned proof path for an approved installation:** When binding the same
reviewed folder, the local operator can supply the same three trusted release
pins. The watcher then compares the fixed installed bytes when the updater
reports `up_to_date` on the exact feed and the live-status inputs are current.
It does not take pins or commands from Drive. The same `SYSTEM-MANIFEST.json`
reports a match or hold; no new sender, input mailbox, or second updater feed.
After staging a report, the watcher rechecks the bound folder, prior receipt
bytes, stop markers, active release layout and freshness before replacing it.
If those checks find a change, it keeps the prior record and does not claim a new
handoff. A later normal pass rechecks the same folder. Only the scratch entry
this pass can still identify as its own can be removed. These are local checks,
not an atomic transaction with the sync provider.

**Proof check from the operator side:** List the exact reviewed Drive proof
folder for one non-conflicted report. Read that object's ID, revision, SHA-256
and modified time, download that exact file, and recheck unchanged metadata.
Use the existing kit README's read-only `--capture-windows-receipt` and
`--review-proof` commands. Review requires the original downloaded bytes,
their independent provider metadata, the trusted release pins, and both the
run ID and SHA-256 from the same native capture. If the active release layout
splits during native capture, it returns HOLD without a run ID or digest.
A matching provider hash alone does not verify the native receipt. Native
evidence uses UTC `Z`; provider offsets are compared as instants only. The
inclusive maximum ages are 90s for the installed comparison, 180s for the
worker, 120s for the scheduler and 300s for the updater. A slow read or a
clock step cannot renew old evidence.
Future device/provider times and a provider time preceding the comparison
are different from an expired report. Check the real clocks or the exact
provider object, not by retimestamping a receipt. A passing unsigned report
is still not authenticated device identity, process or 24/7 uptime proof.
Keep the target, trusted identity/key enrollment, Windows startup checks,
backup/rollback and fresh provider receipt separate.

The watcher never moves kit files, resets a halt, reconfigures the updater,
opens vaults or approves installs or publishing. No raw logs/tests or FILE 04
copies are written. Keep older receipts as history.

**Owner-supplied but not re-enumerated here:** `00-SUPREME-LOYALTY`,
`00-DELTA-EXCHANGE-RESEARCH-LAB` (inside A5), and
`ULTIMATE-EXTREME-GOD-TIER-MASTER-HANDOFF-POST-PR62.txt`,
`TOONBAZI_LONG_FORM_MASTER_USER_ORIGINAL.py` (inside A4). The parent folder IDs are
verified; list the folders before acting on those inner names.

**Current execution boundary:** Historical Rule 9/33 text proposed CH1 automatic
uploads after checks. FILE 04 v19 lines 24–25 recorded that history and the
manual Go-Live boundary. The Master is pinned for reference only; committed
runtime flags remain `publish_authorized: false`; an uploader in source or a kit upgrade
is not evidence of a publish. CH2, Instagram and Facebook are prep only;
zero-mix remains in force, delete/wipe stay off, and trading stays locked.

The code lock is real and current, and this document does not hide it:
`scripts/ch1_launch_schedule_gate.py`, its 12-attack red-team swarm, the CH1/CH2
worker (`deployment/ch1_ch2_worker/worker.py` → `ch1_publish_lock_breached`) and the
hygiene gate still reject a static `publish_authorized: true` self-claim. Separately,
`main.py` contains a network-capable resumable uploader path. The repository
and packaged CH1 gate source pin the same Ed25519 public-key fingerprint;
that is not live slot consent or verified key custody. Older archive copies
are not evidence of which gate is installed. The current executor requires
an interactive Owner terminal. Owner-offline publishing would need bounded
advance authorization and a separately reviewed path enforcing the exact
channel, account, assets, rights, UTC window, limits and revocation. Reuse one
valid signed scope with no per-run Owner prompt once that lane is independently
reviewed and active. Until then, no automatic publish. The design GO has been
recorded; the Owner does not run routine checks or confirm unchanged HOLDs.
A passing check or Owner absence never substitutes for consent. Per **Owner
order 2026-11-19 the laptop is the designated 24/7 host** (live host unverified).
Current status: **publish locked · no verified live consent or uploads**.
See `config/operator-command-contract.json` → `ecosystem_index`.
