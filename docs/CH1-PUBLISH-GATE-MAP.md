# CH1 publish gate — exact file/line map

Simple jawaab: **publish gate ek hi jagah hai, aur permanent hai.**

## 1. Asli lock (yeh line YouTube par upload hone se PEHLE check hoti hai)

File: `scripts/ch1_youtube_publish.py`
Function: `publish()`
Exact line:

```python
if not approval_gate.is_approved(video_sha256):
    raise PublishRefused(...)
```

Matlab: jab tak is video ke sha256 ke against Telegram pe "Approve" tap nahi
hua, upload call hi nahi hoti -- network request jaati hi nahi. Yeh check
hata ke koi doosra rasta ban nahi sakta kyunki `ch1_youtube_publish.py`
repo ka EK-AUR-SIRF-EK script hai jo YouTube API ko call karta hai
(`REQUIRED_SCOPE_SUBSTRING = "youtube.upload"`, upar docstring me likha
hai).

## 2. Approval state kahan likha/padha jaata hai

File: `scripts/ch1_telegram_publish_gate.py`
- `request_approval()` -- Telegram pe Approve/Reject button bhejta hai, ek
  pending record banata hai (file: `state/ch1-publish-approvals.json`).
- `is_approved()` -- upar wali line isi ko call karti hai.
- `mark_consumed()` -- publish hone ke baad approval ek-baar-use ho jaati
  hai (dusri baar replay nahi ho sakti).

## 3. Repo-level policy jo iska reason likhti hai

File: `config/owner-intervention-budget.json`
```json
"irreversible_or_external_impact": {
  "reason": "External mutations require exact approval and preview... Current publish stays locked.",
  "approval_only": true
}
```
Yeh file hi iska reason hai: video ek baar public jaake wapas nahi aata,
isliye yeh class hamesha `approval_only: true` rehti hai.

## 4. GitHub Actions flags (yeh sirf SCHEDULE on/off karte hain, publish gate nahi)

| Repo variable (Settings -> Secrets and variables -> Actions -> Variables) | Kya control karta hai |
|---|---|
| `CH1_AUTOPILOT_PRODUCE_ENABLED=true` | Daily script+awaaz+video banane wala workflow (`.github/workflows/ch1-daily-produce.yml`) apne aap chalega. Publish nahi karta. |
| `CH1_AUTOPILOT_PUBLISH_ENABLED=true` | Har 10 min Telegram check karke, jo **already approved** hai sirf wahi publish karta (`.github/workflows/ch1-publish-approved.yml`). |

Dono variables sirf itna decide karte hain ki workflow **kab chale** --
inme se kisi ko bhi `true` kar do, phir bhi upar wali `is_approved()` line
publish se pehle check hoti hai. Koi flag is check ko skip nahi karta.

## Seedha jawaab: "auto-publish on karne ke liye kaunsa flag badlu?"

Koi nahi. Yeh design hai, bug nahi -- is line ko hatana matlab bina
dekhe YouTube par video chala jaana, jo wapas nahi aata. Isliye yeh
hamesha rahega.
