#!/usr/bin/env python3
"""Conservatively tighten a video with auto-editor.

Without --apply this is a true read-only inspection: it reports the source
length and never starts an encoder. Applying writes only a new output file;
existing paths are never overwritten or removed.
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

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
    """Run auto-editor with literal argv values; never invoke a shell."""
    cmd = ["auto-editor", src, "--output", out, "--margin", "%ss" % margin,
           "--no-open", "--silent-speed", "999", "--video-speed", "1"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, shell=False)
    return p.returncode, ((p.stdout or "") + (p.stderr or ""))[-600:]


def _safe_margin(value):
    try:
        margin = float(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("margin must be a number of seconds")
    if not math.isfinite(margin) or margin < 0 or margin > 10:
        raise argparse.ArgumentTypeError("margin must be between 0 and 10 seconds")
    return margin


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out", default=None)
    ap.add_argument("--margin", type=_safe_margin, default=0.12)
    ap.add_argument("--keep-ratio", type=float, default=0.60,
                    help="reject output shorter than this fraction of source")
    ap.add_argument("--apply", action="store_true",
                    help="run auto-editor and create a new output; never overwrite")
    a = ap.parse_args(argv)

    src = os.path.abspath(a.video)
    if not os.path.isfile(src):
        print("❌ file nahi mili:", a.video)
        return 2
    out = os.path.abspath(a.out or (os.path.splitext(src)[0] + "-tight.mp4"))
    if os.path.normcase(src) == os.path.normcase(out):
        print("❌ output must not be the source file")
        return 2
    d0 = duration(src)
    print("AUTOCUT %s  (%.1fs)" % (os.path.basename(src), d0))

    if not a.apply:
        print("  read-only inspection only; encoder not run. Use --apply to create output.")
        return 0 if d0 > 0 else 1
    if not math.isfinite(a.keep_ratio) or not (0 < a.keep_ratio <= 1):
        print("❌ keep-ratio must be greater than 0 and at most 1")
        return 2
    if os.path.lexists(out):
        print("❌ output already exists; refusing to overwrite:", out)
        return 2

    out_dir = os.path.dirname(out) or os.curdir
    if not os.path.isdir(out_dir):
        print("❌ output directory nahi mila:", out_dir)
        return 2
    # The temporary directory sits beside the destination, ensuring the final
    # hard-link is on the same filesystem and fails atomically if out appeared.
    with tempfile.TemporaryDirectory(prefix=".autocut-", dir=out_dir) as temp_dir:
        temp_out = os.path.join(temp_dir, "result.mp4")
        rc, log = run_autocut(src, temp_out, a.margin)
        d1 = duration(temp_out) if rc == 0 and os.path.isfile(temp_out) else 0
        ok = rc == 0 and d0 > 0 and d1 > 0 and d1 / d0 >= a.keep_ratio
        if not ok:
            print("  ❌ reject: rc=%s  %.1fs -> %.1fs; original/output preserved" % (rc, d0, d1))
            print("  log:", log[-300:])
            return 1
        try:
            # Unlike replace/rename, link creation never clobbers a racing path.
            os.link(temp_out, out)
        except FileExistsError:
            print("❌ output appeared during processing; refusing to overwrite:", out)
            return 2
        except OSError as exc:
            print("❌ cannot safely create output link:", exc)
            return 2
        print("  ✅ %s -> %.1fs (%.1f%% bacha)" % (out, d1, d1 / d0 * 100))

    os.makedirs(os.path.join(ROOT, "state"), exist_ok=True)
    report = dict(src=src, out=out, before=d0, after=d1, accepted=True)
    report_path = os.path.join(ROOT, "state", "autocut-last.json")
    with open(report_path, "w", encoding="utf-8") as fp:
        json.dump(report, fp, indent=1)
        fp.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
