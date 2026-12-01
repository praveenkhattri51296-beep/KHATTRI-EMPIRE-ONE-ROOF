# Owner Pairing — KHATTRI SUPREME V1 laptop bridge (one-time, owner-only)

Yeh chhota portable tool **sirf laptop par** chalta hai. Yeh ek baar
prove karta hai ke *yeh* laptop device Owner KHATTRI ki manzuri se paired hai.
Uske baad `pairing-receipt.json` banta hai — usme koi secret nahi hota.

## Yeh kya HAI ✅

- 🔑 Laptop par **naya Ed25519 device key** banta hai (`openssl`). Private key
  `pairing-state/.secure/` se bahar kabhi nahi jaati — print nahi hoti, copy nahi hoti.
- ✍️ **Owner apne `owner-priv.pem`** se ek one-time request sign karta hai.
  Key sirf OpenSSL padhta hai; Python usse load nahi karta.
- 📌 Signature **pinned Owner public key** se verify hota hai (SHA-256
  `ff0613b5…bc0d22` — re-pinned 2026-12-01 to a key the owner generated
  himself via `GENERATE-MY-OWNER-KEY.cmd`; the old Drive-stored
  `owner-pub.pem`, ID `1Gxp7CT8kKUqiPgXSW73LKkfI4A5pC3k3`, was never
  confirmed to be a genuine owner-held key and is retired). Saath diya
  gaya koi aur key kabhi authority nahi banta.
- ⏱️ Approval lifetime **≤ 300 s**, one-time code ek hi baar use hota hai (replay = refuse).
- 🛑 Kit root par `STOP`, `PAUSE.flag` ya `runtime/SECURITY-HALT.flag` ho to
  request / confirm / session refuse; `--revoke` hamesha chalta hai.
- 🎫 `--session` ek **short-lived token** deta hai (≤ 15 min). Sirf SHA-256 store hota hai.

## Yeh kya NAHI hai ❌

- ❌ Koi network, listener, port, Drive mailbox ya remote shell **nahi** hai (tested).
- ❌ Receipt ke banne se **koi remote access live nahi hota**. Transport alag se
  review hoke aayega; abhi `transport: NONE_PAIRING_ONLY`.
- ❌ Repository contract ke flags nahi badalte — "no device agent / no remote access" waisa hi hai.
- ❌ Purane `BRIDGE-LAPTOP` bridge ka code ya private key **use nahi hota**. Sirf uska
  Ed25519 design aur Drive ka approved `owner-pub.pem` trust anchor yahan aage hai.

## Kaise chalayein (Windows, CMD only — koi PowerShell/Admin nahi) 🪜

1. 📁 Is folder ko laptop par **kit root se BAHAR (OUTSIDE the installed kit)** rakho, jaise
   `D:\Khattri-Supreme-V1\OWNER-PAIRING\`. (Kit ke andar rakha to integrity guard
   use "planted" maan kar halt kar dega.)
2. 🔐 Cryptomator vault unlock karo jisme `owner-priv.pem` hai.
3. 🖱️ **Sabse aasan**: `PAIR-NOW.cmd` double-click karo. Yeh init → request →
   approve → confirm **sab ek hi chalaan me** kar deta hai — fingerprint khud
   capture karke agle step me daal deta hai, tujhe sirf **ek baar**
   `owner-priv.pem` ka path type karna padta hai. Koi naya security behaviour
   nahi — yahi 4 commands hain jo neeche manual diye hain, bas retyping hata
   di gayi hai. Already paired ho to yeh kuch nahi karega, bata dega.
4. Ya purane menu wale `START-PAIRING.cmd` se step-by-step (status/init/request/
   approve/confirm/session/revoke alag-alag), ya pura manual:

```bat
python -I -B bridge_pair.py --init
python -I -B bridge_pair.py --request --kit-root "D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1"
python -I -B bridge_pair.py --approve --owner-priv "<unlocked vault>\owner-priv.pem" --device-fingerprint "<64 hex from --request>"
python -I -B bridge_pair.py --confirm --kit-root "D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1"
python -I -B bridge_pair.py --status
```

`--confirm-device-fingerprint` ke saath `--rotate` (naya key) ya `--revoke` (unpair).
Har command ka output JSON hai; `ok:false` + `blocked` ka matlab **kuch nahi badla**.

## Secrets ka rule 🔒

- Chat, screenshot, Drive, Dropbox, Git mein: **private key, pairing code, session token kabhi nahi**.
- Tool sirf fingerprint (public hash) aur `ok/blocked` dikhata hai. Key path ka sirf naam.
- `pairing-state/` ko Drive/Dropbox sync folder mein mat rakho. Local disk par rakho.

## Kya prove hota hai aur kya nahi 📄

- ✅ Proof: Owner-signed, contract-bound, one-time device pairing **is laptop par record hua**.
- ⚠️ Not proof: device TPM binding, live session, 24/7 uptime, publishing authority,
  ya ke koi agent laptop tak pahunch sakta hai. Yeh sab alag gates hain.
