#!/usr/bin/env python3
"""
scripts/render_queue.py — CH1 ke bache hue videos ek-ek karke render (crash-safe).

- Har job ke baad state/queue.json update (kahan tak pahuncha).
- Ek fail ho to agla chalu (koi override band nahi).
- Already bani file skip (dobara time waste nahi).
"""
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "channel1-dark-v3", "output")
Q = os.path.join(ROOT, "state", "queue.json")

JOBS = sys.argv[1:] or ["lf4-7-signs-narcissist-chose-you",
                        "lf5-7-signs-you-are-backup",
                        "lf6-7-signs-respect-only-when-angry",
                        "lf7-7-signs-testing-boundaries",
                        "sh1-why-silence-wins-arguments",
                        "sh2-three-signs-of-envy"]


def state(**kw):
    os.makedirs(os.path.dirname(Q), exist_ok=True)
    d = {}
    if os.path.exists(Q):
        try:
            d = json.load(open(Q))
        except Exception:
            d = {}
    d.update(kw)
    d["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    json.dump(d, open(Q, "w"), ensure_ascii=False, indent=1)


def main():
    for slug in JOBS:
        mp4 = os.path.join(OUT, slug + ".mp4")
        if os.path.exists(mp4) and os.path.getsize(mp4) > 1_000_000:
            print("SKIP (already):", slug, flush=True)
            state(**{slug: "done"})
            continue
        t0 = time.time()
        state(**{slug: "rendering", "current": slug})
        print("RENDER:", slug, flush=True)
        p = subprocess.run([sys.executable, "dark7.py", slug], cwd=ROOT,
                           capture_output=True, text=True, timeout=7200)
        tail = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()[-2:]
        ok = p.returncode == 0 and os.path.exists(mp4)
        print("  %s %.0fs %s" % ("OK" if ok else "FAIL", time.time() - t0,
                                 " | ".join(tail)[:160]), flush=True)
        state(**{slug: "done" if ok else "failed"})
    state(current=None)
    print("QUEUE FINISHED", flush=True)


if __name__ == "__main__":
    main()
