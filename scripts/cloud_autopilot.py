#!/usr/bin/env python3
"""
scripts/cloud_autopilot.py — ek hi cloud run me: VAULT -> RENDER -> PACK -> PUBLISH -> REPORT.

KYUN
----
Pehle render (`run.yml`) aur publish (`publish.yml`) alag the, aur beech me
Dropbox ki zaroorat padti thi. Ab cloud ke andar hi render hoke seedha YouTube
par chala jayega — Dropbox optional.

CRASH-SAFE
----------
- Har step try/except me: ek fail ho to agla chalta hai (kaarwaan rukta nahi).
- Render budget (default 300 min) khatam ho to jahan hai wahin rukta hai, agli run wahin se.
- Tokens na ho to render phir bhi hota hai, publish "HOLD" ho jata hai (kuch tootta nahi).
- Completed videos ki list state/autopilot-<date>.json me.

USAGE
-----
    python3 scripts/cloud_autopilot.py --dry
    python3 scripts/cloud_autopilot.py --render 2 --publish
    python3 scripts/cloud_autopilot.py --channel ch1 --budget 240 --publish
"""
import argparse
import json
import os
import subprocess
import sys
import time
import traceback
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state")
OUT1 = os.path.join(ROOT, "channel1-dark-v3", "output")
OUT2 = os.path.join(ROOT, "babloo-auto", "output")
LOG = []


def log(msg):
    line = "[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg)
    LOG.append(line)
    print(line, flush=True)


def run_retry(cmd, tries=3, wait=15, **kw):
    """NEVER GIVE UP — har command 3 tries, fail par wait karke agla."""
    last = (1, "no attempt")
    for i in range(1, tries + 1):
        try:
            rc, tail = run(cmd, **kw)
            if rc == 0:
                return 0, "try %d ok | %s" % (i, tail)
            last = (rc, "try %d rc=%s | %s" % (i, rc, tail))
        except Exception as e:
            last = (1, "try %d err=%s" % (i, str(e)[:80]))
        log("    retry %d/%d: %s" % (i, tries, last[1][:120]))
        time.sleep(wait)
    return last


def run(cmd, timeout=7200, cwd=None, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run(cmd, cwd=cwd or ROOT, capture_output=True, text=True,
                       timeout=timeout, env=e, shell=isinstance(cmd, str))
    tail = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()[-3:]
    return p.returncode, " | ".join(tail)[-400:]


def ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        from shutil import which
        return which("ffmpeg") or "ffmpeg"


def bank(channel):
    p = os.path.join(ROOT, "channel1-dark-v3" if channel == "ch1" else "babloo-auto", "scripts-bank.json")
    if not os.path.exists(p):
        return {}
    d = json.load(open(p, encoding="utf-8"))
    return {j["slug"]: j for j in d.get("jobs", []) if j.get("slug")}


def outdir(channel):
    return OUT1 if channel == "ch1" else OUT2


def rendered(channel):
    d = outdir(channel)
    if not os.path.isdir(d):
        return set()
    return {os.path.splitext(f)[0] for f in os.listdir(d)
            if f.endswith(".mp4") and os.path.getsize(os.path.join(d, f)) > 500_000
            and not f.endswith("-web.mp4")}


def step_stock_sync(channel):
    """Pehle bani videos Dropbox public links se wapas laao (publish ke liye)."""
    if channel != "ch1":
        return 0
    lp = os.path.join(STATE, "stock-links.json")
    if not os.path.exists(lp):
        return 0
    links = json.load(open(lp))
    d = outdir(channel)
    os.makedirs(d, exist_ok=True)
    have = rendered(channel)
    got = 0
    for slug, url in links.items():
        if slug in have:
            continue
        dst = os.path.join(d, slug + ".mp4")
        try:
            rc, tail = run_retry(["curl", "-sL", "--retry", "2", "--max-time", "900", url, "-o", dst], tries=3, timeout=1000)
            if os.path.exists(dst) and os.path.getsize(dst) > 500_000:
                got += 1
                log("  stock: %s (%.1f MB)" % (slug, os.path.getsize(dst) / 1048576))
            elif os.path.exists(dst):
                os.remove(dst)
        except Exception as e:
            log("  stock FAIL %s: %s" % (slug, e))
    log("  stock synced: %d nayi file" % got)
    return got


def step_vault():
    log("STEP 1 — vault (assets khud restore)")
    try:
        rc, tail = run_retry([sys.executable, "scripts/panel_vault.py"], timeout=600)
        log("  vault rc=%s %s" % (rc, tail[:160]))
        return rc == 0
    except Exception as e:
        log("  vault FAIL: %s" % e)
        return False


def step_shorts_fill(channel, want=2):
    """Shorts khatam na ho: long episodes se naye shorts derive karo."""
    if channel != "ch1":
        return
    log("STEP 1b — shorts fill (long se derive)")
    try:
        rc, tail = run([sys.executable, "scripts/short_from_long.py", "--fill", str(want),
                        "--no-render"], timeout=300)
        log("  shorts rc=%s %s" % (rc, tail[:200]))
    except Exception as e:
        log("  shorts fill FAIL: %s" % e)


def step_render(channel, limit, budget_end):
    log("STEP 2 — render (%s, max %s videos)" % (channel, limit))
    done = rendered(channel)
    todo = [s for s in bank(channel) if s not in done]
    log("  pending: %d | already: %d" % (len(todo), len(done)))
    made = []
    for slug in todo[:limit]:
        if time.time() > budget_end:
            log("  budget khatam — baaki agli run me")
            break
        script = "dark7.py" if channel == "ch1" else "lib/gs_engine_v2.py"
        cmd = [sys.executable, script, slug] if channel == "ch1" else \
              [sys.executable, script, "--ep", slug.split("EP")[1][:2].lstrip("0") or "1"]
        t0 = time.time()
        try:
            rc, tail = run_retry(cmd, tries=2, wait=30, timeout=5400)
            f = os.path.join(outdir(channel), slug + ".mp4")
            ok = rc == 0 and os.path.exists(f)
            log("  %s %s (%.0fs) %s" % ("OK  " if ok else "FAIL", slug, time.time() - t0, tail[:120]))
            if ok:
                made.append(slug)
        except Exception as e:
            log("  FAIL %s: %s" % (slug, e))
    return made


def step_compress(channel, made):
    if not made:
        return {}
    log("STEP 3 — delivery compress (%d)" % len(made))
    ff = ffmpeg()
    ddir = os.path.join(ROOT, "deliver")
    os.makedirs(ddir, exist_ok=True)
    sizes = {}
    for slug in made:
        src = os.path.join(outdir(channel), slug + ".mp4")
        dst = os.path.join(ddir, slug + ".mp4")
        rc, tail = run_retry([ff, "-y", "-i", src, "-c:v", "libx264", "-preset", "veryfast",
                        "-b:v", "4M", "-maxrate", "6M", "-bufsize", "12M",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", dst], tries=2, timeout=3600)
        if os.path.exists(dst):
            sizes[slug] = os.path.getsize(dst)
            log("  %s -> %.1f MB" % (slug, sizes[slug] / 1048576))
        else:
            log("  compress FAIL %s %s" % (slug, tail[:120]))
    return sizes


def step_weekly_compile(channel):
    """Ravivaar ko hafte ke episodes ka 8+ min compilation (mid-roll ke liye)."""
    if channel != "ch1" or datetime.now().weekday() != 6:   # 6 = Sunday
        return
    log("STEP 3b — weekly compilation (Sunday)")
    try:
        rc, tail = run([sys.executable, "scripts/compile_long.py", "--build", "--auto", "5",
                        "--name", "LF-WEEK-%s" % datetime.now().strftime("%W")], timeout=3600)
        log("  compile rc=%s %s" % (rc, tail[:200]))
    except Exception as e:
        log("  compile FAIL: %s" % e)


def step_publish(channel, do_it):
    log("STEP 4 — publish (%s)" % ("live" if do_it else "hold"))
    cmd = [sys.executable, "scripts/auto_publish.py", "--channel",
           "main" if channel == "ch1" else "babloo"]
    if not do_it:
        cmd.append("--plan")
    try:
        rc, tail = run_retry(cmd, tries=3, timeout=5400)
        log("  publish rc=%s %s" % (rc, tail[:260]))
        return rc == 0
    except Exception as e:
        log("  publish FAIL: %s" % e)
        return False


def step_doctor():
    log("STEP 5 — doctor (platform health)")
    try:
        rc, tail = run_retry([sys.executable, "scripts/doctor.py"], tries=2, timeout=900)
        log("  doctor rc=%s | %s" % (rc, tail[:200]))
    except Exception as e:
        log("  doctor FAIL: %s" % e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", default="ch1", choices=["ch1", "ch2", "both"])
    ap.add_argument("--render", type=int, default=2, help="is run me max kitne render")
    ap.add_argument("--budget", type=int, default=280, help="render ke liye max minutes")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    t0 = time.time()
    budget_end = t0 + a.budget * 60
    chans = ["ch1", "ch2"] if a.channel == "both" else [a.channel]

    log("=" * 62)
    log("CLOUD AUTOPILOT — channels=%s render<=%d budget=%dmin publish=%s dry=%s"
        % (",".join(chans), a.render, a.budget, a.publish, a.dry))
    log("=" * 62)

    report = dict(at=datetime.now().isoformat(timespec="seconds"), channels={})
    if not a.dry:
        step_vault()
        for ch in chans:
            try:
                step_stock_sync(ch)
            except Exception as e:
                log("stock sync FAIL: %s" % e)
    for ch in chans:
        r = dict(rendered=[], published=False)
        if not a.dry:
            step_shorts_fill(ch, 2)
        try:
            if a.dry:
                done = rendered(ch)
                todo = [s for s in bank(ch) if s not in done]
                log("%s: pending %d -> %s" % (ch, len(todo), ", ".join(todo[:a.render])))
            else:
                made = step_render(ch, a.render, budget_end)
                r["rendered"] = made
                r["sizes"] = step_compress(ch, made)
                step_weekly_compile(ch)
                r["published"] = step_publish(ch, a.publish)
        except Exception:
            log("%s FAIL: %s" % (ch, traceback.format_exc().splitlines()[-1]))
        report["channels"][ch] = r
    if not a.dry:
        step_doctor()

    # bank guard — stock kab khatam hoga
    try:
        b1 = bank("ch1")
        r1 = rendered("ch1")
        pend_long = len([k for k, j in b1.items() if j.get("kind") != "short" and k not in r1])
        pending = len([s for s in b1 if s not in r1])
        days = round(pend_long / 1.0, 1)      # roz 1 long
        log("BANK GUARD: ch1 pending %d total | long-bacha %d (~%.0f din)" % (pending, pend_long, days))
        report["bank_pending_ch1"] = pending
        if days < 5:
            log("  ⚠️ stock kam hai — naye long topics add karne honge")
    except Exception:
        pass

    report["seconds"] = round(time.time() - t0, 1)
    os.makedirs(STATE, exist_ok=True)
    fp = os.path.join(STATE, "autopilot-%s.json" % datetime.now().strftime("%Y%m%d-%H%M%S"))
    json.dump(dict(report, log=LOG), open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log("\nSUMMARY  %s" % json.dumps(report["channels"], ensure_ascii=False)[:300])
    log("state file: %s" % os.path.relpath(fp, ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
