#!/usr/bin/env python3
"""
scripts/short_from_long.py — ek long episode se 2 naye SHORTS khud banao.

KYUN
----
Rule: roz 1 long + 2 shorts. 13 long episodes hain par shorts kam.
Har long ke andar 7 points hote hain — wahi shorts ka kachcha maal hai.
Yeh script long ko padh kar 2 naye short specs banati hai (naya slug, naya hook),
phir `dark7.py` unhe render kar deta hai. Kabhi repeat nahi (used points track).

USAGE
-----
    python3 scripts/short_from_long.py --list
    python3 scripts/short_from_long.py --from lf9-7-signs-they-are-jealous-of-your-peace --count 2
    python3 scripts/short_from_long.py --fill 4          # 4 shorts bana do jo bhi available ho
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BANK = os.path.join(ROOT, "channel1-dark-v3", "scripts-bank.json")
OUT = os.path.join(ROOT, "channel1-dark-v3", "output")

HOOKS = [
    ("3 SIGNS", "THEY ARE DOING THIS"),
    ("WATCH THIS", "BEFORE YOU REPLY"),
    ("THE TRUTH", "NOBODY TELLS YOU"),
    ("STOP HERE", "AND READ THIS"),
]
OUTRO = [("NOTICE ONCE", "THEN DECIDE"),
         ("READ THE PATTERN", "NOT THE WORDS"),
         ("STAY CALM", "STAY AHEAD")]


def load():
    return json.load(open(BANK, encoding="utf-8"))


def save(d):
    json.dump(d, open(BANK, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def is_long(j):
    return j.get("kind") != "short" and len(j.get("points", [])) >= 5


def make_shorts(job, n, existing_slugs):
    """long ke points se n shorts banao (har short 3 naye points)."""
    pts = job.get("points", [])
    out = []
    base = job["slug"].split("-")[0]
    for k in range(n):
        chunk = pts[(k * 3) % max(1, len(pts)):][:3]
        if len(chunk) < 3:
            chunk = pts[:3]
        slug = "sh-%s-%d" % (re.sub(r"[^a-z0-9]+", "-", base.lower()), k + 1)
        if slug in existing_slugs:
            continue
        hh, hs = HOOKS[(len(existing_slugs) + k) % len(HOOKS)]
        oh, os_ = OUTRO[(len(existing_slugs) + k) % len(OUTRO)]
        out.append(dict(
            slug=slug, day=job.get("day", 1) + 1, priority=1, est_sec=45, kind="short",
            title="%s | %s #Shorts" % (chunk[0]["head"], job.get("hook_head", "Dark Psychology")),
            hook_head=hh, hook_sub=chunk[0]["head"].upper()[:34].rstrip(","),
            hook_say=chunk[0]["say"],
            points=[dict(head=p["head"], say=p["say"], art=p.get("art", i)) for i, p in enumerate(chunk)],
            outro_head=oh, outro_sub=os_,
            outro_say="Save this one. %s" % job.get("outro_say", "")[:110],
            desc=("Dark psychology in 45 seconds. Follow @unfortunatelyhuman_ for one read every day.\n\n"
                  "#darkpsychology #shorts #humanbehavior #psychologyfacts"),
            derived_from=job["slug"]))
    return out


def render(slug):
    p = subprocess.run([sys.executable, "dark7.py", slug], cwd=ROOT,
                       capture_output=True, text=True, timeout=3600)
    mp4 = os.path.join(OUT, slug + ".mp4")
    ok = p.returncode == 0 and os.path.exists(mp4)
    tail = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()[-1:]
    print(("  OK   " if ok else "  FAIL ") + slug + " | " + " ".join(tail)[:120], flush=True)
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", default=None)
    ap.add_argument("--count", type=int, default=2)
    ap.add_argument("--fill", type=int, default=0, help="itne shorts bana do (auto source)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args()

    d = load()
    jobs = d["jobs"]
    slugs = {j["slug"] for j in jobs}
    longs = [j for j in jobs if is_long(j)]
    shorts = [j for j in jobs if j.get("kind") == "short"]

    if a.list:
        print("longs:", len(longs), "| shorts:", len(shorts))
        for j in longs:
            n = len([s for s in shorts if s.get("derived_from") == j["slug"]])
            print("  %-52s points %d | shorts banaye %d" % (j["slug"], len(j["points"]), n))
        return 0

    src = [j for j in longs if j["slug"] == a.src] if a.src else \
          [j for j in longs if not any(s.get("derived_from") == j["slug"] for s in shorts)]
    if not src:
        src = longs[:1]
    want = a.fill or a.count
    new = []
    for job in src:
        if len(new) >= want:
            break
        new += make_shorts(job, 2, slugs | {x["slug"] for x in new})
    if not new:
        print("koi naya short banane ko nahi mila")
        return 0
    d["jobs"] = jobs + new
    save(d)
    print("naye short specs:", ", ".join(j["slug"] for j in new))
    if a.no_render:
        return 0
    for j in new:
        render(j["slug"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
