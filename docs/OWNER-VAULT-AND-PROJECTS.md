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
**it flips no flag and grants no authority.** Drive FILE 04
(`153apZwoAoIuR6vneJrMHz2_BAAUuNLpJ`) is the canonical original; this page and
`config/operator-command-contract.json` are the repo mirrors, and FILE 04 wins if
they ever disagree. Old Dropbox copies are superseded and are never written to.

| Row | Vault | Drive ID | Live name | Status |
| --- | --- | --- | --- | --- |
| A1 | Active Laptop Kit (single active kit) | `1X952KgV2ZT8PTT92eJvLkiynUa_AcdW0` | `KHATTRI SUPREME V1` | ACTIVE — canonical public name; technical line remains v11.40 until Owner orders a new line |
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

**Current FILE 04 id (final, 2026-11-20):** `153apZwoAoIuR6vneJrMHz2_BAAUuNLpJ`
— the only FILE 04 in existence (a Drive search for `FILE 04` with
`trashed = false` returns exactly one file). Two earlier ids are RETIRED and sit in
Trash: `1OJh4XnjUmAtHvoVqmPab7vzIhZkWkhGJ` and `1UHE3UtRKHTIfesycqMPGQUpBDbHwJGJn`
(the latter could not be written as valid UTF-8 and carried a 3,573-character
garbled block). Neither may be restored or reused, and no third copy may be created.
This document does not pin a byte size or sha256 for FILE 04: it is rewritten in
place, so read the live value from Drive instead of trusting a stored hash.

**Owner-supplied but not re-enumerated here:** `00-SUPREME-LOYALTY`,
`00-DELTA-EXCHANGE-RESEARCH-LAB` (inside A5), and
`ULTIMATE-EXTREME-GOD-TIER-MASTER-HANDOFF-POST-PR62.txt`,
`TOONBAZI_LONG_FORM_MASTER_USER_ORIGINAL.py` (inside A4). The parent folder IDs are
verified; list the folders before acting on those inner names.

**What is authorized and what stays locked regardless of this index:** under
**RULE 9 and RULE 33** (Owner order 2026-11-20) the CH1 `publish_authorized: false`
lock is **deleted** — CH1 uploads and schedules on its set time once the strict
research/production/rights/policy/tests/audit/CI gate is green, with the Owner absent.
That authorization is POLICY; the source tree now contains a network-capable resumable CH1 upload executor in `main.py`, but its presence is not evidence it was run. The committed runtime flags remain `publish_authorized: false`, and this audit has no evidence of an upload. **CH2, Instagram and Facebook** remain `PRE_STAGED_NOT_AUTHORIZED` and keep `publish_authorized: false`; delete and wipe stay OFF; trading/finance access stays false everywhere; and the 100% air-gapped zero-mix rule (RULE 15) applies across every row.

The code lock is real and current, and this document does not hide it:
`scripts/ch1_launch_schedule_gate.py`, its 12-attack red-team swarm, the CH1/CH2
worker (`deployment/ch1_ch2_worker/worker.py` → `ch1_publish_lock_breached`) and the
hygiene gate still reject a static `publish_authorized: true` self-claim. Separately,
`main.py` contains a network-capable resumable uploader path; it is not proved executed
and must not be run while policy and Owner-key identity remain unresolved. The supplied
public key is not pinned to an independently authenticated Owner fingerprint, so a
valid signature currently proves only possession of that supplied key. Per **Owner
order 2026-11-19 the laptop is the designated 24/7 host** (live host status unverified).
Honest status: **source executor present · credential and trusted identity proof
unverified · zero live uploads evidenced**. See `config/operator-command-contract.json` →
`ecosystem_index` for the machine-readable form.
