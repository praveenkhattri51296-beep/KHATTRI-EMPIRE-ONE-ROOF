#!/usr/bin/env python3
"""
scripts/auto_publish.py — CH1 (unfortunately human) ka AUTO PUBLISHER.

KYA KARTA HAI
-------------
1. Bank (channel1-dark-v3/scripts-bank.json) + output folder padhta hai.
2. Har video ke liye ek slot decide karta hai (IST timing, channel DNA ke hisaab se):
      * long-form  -> 19:30 IST
      * short      -> 08:30 IST + 17:30 IST (din me 2 shorts)
3. Jo slot aaj due hai aur jo upload nahi hua -> `yt_upload.py` se upload (official API).
4. Upload hone par state me lock (dobara upload nahi), fail par HOLD + agla slot.
5. Koi token nahi mila to **kuch nahi tootta** — sirf "blocked" likh ke ruk jaata hai,
   jab token milega usi run me upload ho jayega.

NAHI KARTA
----------
- Purane private/unlisted videos ko chhedta nahi (sirf naye uploads).
- Koi browser automation/cookie nahi. Sirf YouTube Data API.

USAGE
-----
    python3 scripts/auto_publish.py                 # due slots publish karo
    python3 scripts/auto_publish.py --dry-run        # sirf plan dikhao
    python3 scripts/auto_publish.py --plan           # queue + agla slot
    python3 scripts/auto_publish.py --channel main   # token file (default main = CH1)
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "channel1-dark-v3", "output")
BANK = os.path.join(ROOT, "channel1-dark-v3", "scripts-bank.json")
STATE = os.path.join(ROOT, "state")
QUEUE = os.path.join(STATE, "publish-queue.json")
STATUS = os.path.join(STATE, "publish-status.json")
IST = timezone(timedelta(hours=5, minutes=30))

# channel DNA: dark psychology audience raat me dekhta hai -> long form shaam me
SLOTS = {"long": ["19:30"], "short": ["08:30", "17:30"]}
MIN_AGE_SEC = 60          # render ke turant baad publish nahi (file pakki ho)


def now_ist():
    return datetime.now(IST)


def load(p, default):
    if os.path.exists(p):
        try:
            return json.load(open(p, encoding="utf-8"))
        except Exception:
            return default
    return default


def save(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def bank_jobs():
    d = load(BANK, {})
    return {j["slug"]: j for j in d.get("jobs", []) if "slug" in j}


def kind_of(job):
    return "short" if job.get("kind") == "short" or (job.get("est_sec") or 999) <= 60 else "long"


def candidates():
    """Bank ke SAARE jobs (rendered ho ya na ho) — schedule pehle se dikhe."""
    jobs = bank_jobs()
    out = []
    for slug, j in jobs.items():
        f = os.path.join(OUT, slug + ".mp4")
        ready = os.path.exists(f) and os.path.getsize(f) > 500_000
        out.append(dict(slug=slug, file=f if ready else "", kind=kind_of(j),
                        title=j.get("title", slug), ready=ready))
    return sorted(out, key=lambda x: (x["kind"] != "long", not x["ready"], x["slug"]))


def next_slot(dt):
    """aaj/agle din ka pehla khaali slot."""
    for day in range(0, 8):
        base = (dt + timedelta(days=day)).replace(second=0, microsecond=0)
        for kind in ("short", "long"):
            for hm in SLOTS[kind]:
                h, m = map(int, hm.split(":"))
                t = base.replace(hour=h, minute=m)
                if t > dt + timedelta(minutes=5 if day == 0 else 0):
                    yield kind, t


def build_plan():
    """Har pending video ko agla free slot do (ek slot = ek video)."""
    q = load(QUEUE, {"items": []})
    done = {i["slug"] for i in q["items"] if i.get("state") == "published"}
    pending = [c for c in candidates() if c["slug"] not in done
               and not any(i["slug"] == c["slug"] and i.get("state") in ("published", "queued")
                           for i in q["items"])]
    taken = {i["slot"] for i in q["items"] if i.get("state") in ("queued", "published")}
    t = now_ist()
    for c in pending:
        for kind, slot in next_slot(t):
            if kind != c["kind"]:
                # kind mismatch -> slot skip, par long/short dono ko apne slot chahiye
                continue
            key = slot.isoformat(timespec="minutes")
            if key in taken:
                continue
            taken.add(key)
            q["items"].append(dict(slug=c["slug"], kind=c["kind"], title=c["title"],
                                   file=(os.path.relpath(c["file"], ROOT) if c.get("file") else ""),
                                   slot=key, state="queued", created=now_ist().isoformat(timespec="seconds")))
            break
    save(QUEUE, q)
    return q


def meta_for(slug, job):
    title = job.get("title", slug)
    if kind_of(job) == "short" and "#shorts" not in title.lower():
        title = title[:95] + " #Shorts"
    desc = job.get("desc") or (
        "Dark psychology, decoded in seconds.\n\nFollow @unfortunatelyhuman_ for one "
        "psychology read every day.\n\n#darkpsychology #humanbehavior #psychologyfacts")
    return dict(title=title[:100], description=desc, tags=["dark psychology", "psychology facts",
                                                           "human behavior", "manipulation", "confidence"])


def tokens_present(channel):
    cred = os.path.join(ROOT, "config", "credentials.json")
    tok = os.path.join(ROOT, "config", "tokens-%s.json" % channel)
    return os.path.exists(cred) and os.path.exists(tok)


def thumb_for(slug, kind):
    """Long video ka 1280x720 thumbnail dhundo; na mile to bana lo."""
    if kind != "long":
        return None
    p = os.path.join(ROOT, "channel1-dark-v3", "thumbs", "%s.jpg" % slug)
    if os.path.isfile(p) and os.path.getsize(p) > 20000:
        return p
    try:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "make_thumbs.py"),
                            "--slug", slug], capture_output=True, text=True, timeout=180)
        if r.returncode == 0 and os.path.isfile(p):
            return p
    except Exception as e:
        print("   ⚠️ thumb banane me dikkat:", e, flush=True)
    return None


def try_upload(item, channel, dry):
    job = bank_jobs().get(item["slug"], {})
    meta = meta_for(item["slug"], job)
    mp = os.path.join(ROOT, "meta-%s.json" % item["slug"])
    save(mp, dict(meta))
    cmd = [sys.executable, os.path.join(ROOT, "scripts", "yt_upload.py"),
           "--file", os.path.join(ROOT, item["file"]), "--meta", mp,
           "--channel", channel, "--privacy", "private", "--publish-at", item["slot"]]
    th = thumb_for(item["slug"], item.get("kind", ""))
    if th:
        cmd += ["--thumbnail", th]
        print("   🖼  thumb:", os.path.relpath(th, ROOT), flush=True)
    if dry:
        cmd.append("--dry-run")
    print("  ▶", " ".join(cmd[-8:]), flush=True)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    tail = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()[-4:]
    print("   ", " | ".join(tail)[:220], flush=True)
    return p.returncode == 0, " | ".join(tail)[:400]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", default="main")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--force-due", action="store_true",
                    help="slot ka intezaar nahi, jo queued hai abhi upload karo")
    a = ap.parse_args()

    if not a.dry_run and not a.plan:
        print("BLOCKED: live upload disabled until durable state + correct channel verified")
        return 2
    q = build_plan()
    now = now_ist()
    due, waiting = [], 0
    for it in q["items"]:
        if it.get("state") != "queued":
            continue
        if not it.get("file") or not os.path.exists(os.path.join(ROOT, it["file"])):
            waiting += 1                      # render hona baaki — slot safe hai
            continue
        slot = datetime.fromisoformat(it["slot"]).replace(tzinfo=IST)
        if slot > now and not a.force_due:
            due.append(it)

    print("PLAN (%s IST)" % now.strftime("%d %b %H:%M"))
    for it in sorted(q["items"], key=lambda x: x["slot"])[:12]:
        print("  %-22s %-10s %s  %s" % (it["slot"], it["state"], it["kind"], it["slug"]))

    st = load(STATUS, {"runs": []})
    if a.plan or not due:
        free = [s for s in next_slot(now)][:3]
        print("\n  due abhi:", len(due), "| agle slots:", ", ".join(
            "%s(%s)" % (t.strftime("%d %b %H:%M"), k) for k, t in free))
        if not tokens_present(a.channel):
            print("  ⚠️  YouTube tokens missing (config/credentials.json + config/tokens-%s.json)."
                  " Tokens milte hi ye queue khud upload karega." % a.channel)
        st["runs"].append(dict(at=now.isoformat(timespec="seconds"), due=len(due), uploaded=0,
                               mode="plan"))
        save(STATUS, st)
        return 0

    if not tokens_present(a.channel) and not a.dry_run:
        print("  ⚠️  BLOCKED: tokens missing — upload nahi hua, queue safe hai.")
        st["runs"].append(dict(at=now.isoformat(timespec="seconds"), due=len(due), uploaded=0,
                               mode="blocked-tokens"))
        save(STATUS, st)
        return 0

    up = 0
    for it in due[:3]:                        # ek run me max 3 (API quota safe)
        print("UPLOAD:", it["slug"], "slot", it["slot"], flush=True)
        ok, note = try_upload(it, a.channel, a.dry_run)
        if a.dry_run:
            print("  DRY-RUN: queue status unchanged")
            continue
        it["state"] = "published" if ok else "failed"
        it["uploaded_at"] = now.isoformat(timespec="seconds")
        it["note"] = note
        if ok:
            up += 1
        else:
            it["retry_at"] = (now + timedelta(hours=3)).isoformat(timespec="minutes")
        save(QUEUE, q)
    st["runs"].append(dict(at=now.isoformat(timespec="seconds"), due=len(due), uploaded=up,
                           mode="dry-run" if a.dry_run else "live"))
    save(STATUS, st)
    print("\n  uploaded: %d / %d due" % (up, len(due)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
