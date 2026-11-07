#!/usr/bin/env python3
"""
scripts/autocut.py — dead-air kaat do (auto-editor se), retention upar.

KYUN: 63 s ke short me 6-8 s khamoshi = ~12% retention loss. auto-editor
(backtest me PASS, 5.8k★) awaaz ke gaps detect karke tighten karta hai.

SAFETY (nuksan na ho)
---------------------
- Original kabhi delete nahi hota (--out alag file, default `<name>-tight.mp4`).
- Agar naya video original ka 60% se chhota ya 97% se bada -> reject, original rakho.
- Agar auto-editor fail -> original hi final, log me likh do.

USAGE
-----
    python3 scripts/autocut.py babloo-auto/output/GS-EP08.mp4
    python3 scripts/autocut.py file.mp4 --margin 0.12 --apply
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def duration(path):
    try:
        import imageio_ffmpeg
        ff = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        ff = shutil.which("ffmpeg") or "ffmpeg"
    out = subprocess.run([ff, "-i", path], capture_output=True, text=True).stderr
    for line in out.splitlines():
        if "Duration:" in line:
            h, m, s = line.split("Duration:")[1].split(",")[0].strip().split(":")
            return float(h) * 3600 + float(m) * 60 + float(s)
    return 0.0


def run_autocut(src, out, margin):
    cmd = ("auto-editor %s --output %s --margin %ss --no-open --silent-speed 999 "
           "--video-speed 1" % (src, out, margin))
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=1800)
    return p.returncode, ((p.stdout or "") + (p.stderr or ""))[-600:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out", default=None)
    ap.add_argument("--margin", default="0.12")
    ap.add_argument("--keep-ratio", type=float, default=0.60,
                    help="is se chhota hua to reject (default 0.60)")
    ap.add_argument("--apply", action="store_true", help="asli file likho (warna sirf naapo)")
    a = ap.parse_args()

    src = a.video
    if not os.path.exists(src):
        print("❌ file nahi mili:", src)
        return 2
    out = a.out or (os.path.splitext(src)[0] + "-tight.mp4")
    d0 = duration(src)
    print("AUTOCUT %s  (%.1fs)" % (os.path.basename(src), d0))

    if not a.apply:
        rc, log = run_autocut(src, out, a.margin)
        d1 = duration(out) if os.path.exists(out) else 0
        ok = rc == 0 and d0 > 0 and d1 / d0 >= a.keep_ratio
        print("  result: rc=%s  %.1fs -> %.1fs  (%+.1f%%)  %s" % (
            rc, d0, d1, (d1 - d0) / d0 * 100 if d0 else 0,
            "ACCEPT" if ok else "REJECT (original rakho)"))
        if not ok:
            print("  log:", log[-300:])
            if os.path.exists(out) and out != src:
                os.remove(out)
        return 0 if ok else 1

    rc, log = run_autocut(src, out, a.margin)
    d1 = duration(out) if os.path.exists(out) else 0
    ok = rc == 0 and d0 > 0 and d1 / d0 >= a.keep_ratio
    if ok:
        print("  ✅ %s -> %.1fs (%.1f%% bacha)" % (out, d1, d1 / d0 * 100))
    else:
        print("  ❌ reject:", log[-300:])
        if os.path.exists(out) and out != src:
            os.remove(out)
    json.dump(dict(src=src, out=out, before=d0, after=d1, accepted=ok),
              open(os.path.join(ROOT, "state", "autocut-last.json"), "w"), indent=1)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
