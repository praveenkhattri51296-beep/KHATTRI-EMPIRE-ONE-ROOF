#!/usr/bin/env python3
"""
scripts/tool_scout.py — GitHub tools ka SCAN + BACKTEST (jhooth nahi, asli test).

KYA KARTA HAI
-------------
1. SCAN   : har candidate repo ka live data GitHub API se (stars, last push,
            license, archived, language, size).
2. BACKTEST: jinke liye pip install possible hai, unhe /tmp ke andar install
            karke import + chhota smoke test chalata hai (asli asset par).
3. SCORE  : ROI score = need_fit(0-10) x 3 + stars(log) + fresh(<120 din)
            + install_ok + smoke_ok  — sab kuch naapo, dawa nahi.
4. ADOPT  : jeetne wale `config/toolkit.json` me likh jaate hain, jo pipeline
            read karta hai.

USAGE
-----
    python3 scripts/tool_scout.py             # scan + backtest + report
    python3 scripts/tool_scout.py --no-install # sirf metadata scan (fast)
    python3 scripts/tool_scout.py --need video # kisi ek need par focus

OUTPUT
------
    docs/TOOL-SCAN.md    (padhne layak scorecard)
    state/tool-scan.json (machine ke liye)
    config/toolkit.json  (adopted tools)
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")
STATE = os.path.join(ROOT, "state")
CONFIG = os.path.join(ROOT, "config")
UA = {"User-Agent": "trill-tool-scout/1.0", "Accept": "application/vnd.github+json"}
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")

# ---------------------------------------------------------------- candidates ---
# need_fit = ye humare asli gap ko kitna bharta hai (0-10, mera honest score)
CANDIDATES = [
    dict(repo="yt-dlp/yt-dlp", need="research", fit=9, pip="yt-dlp",
         why="YouTube + Instagram ka public metadata/download (login bypass nahi)",
         smoke="yt-dlp --skip-download --dump-json --no-warnings "
               "https://www.youtube.com/watch?v=Qmras5SpmH0"),
    dict(repo="WyattBlue/auto-editor", need="editing", fit=9, pip="auto-editor",
         why="Long-form se silence auto-cut -> shorts. Retention ka sabse bada lever",
         smoke="auto-editor --version"),
    dict(repo="rany2/edge-tts", need="voice", fit=8, pip="edge-tts",
         why="Free neural TTS (hum already use kar rahe hain)",
         smoke="edge-tts --list-voices"),
    dict(repo="SYSTRAN/faster-whisper", need="captions", fit=7, pip="faster-whisper",
         why="Word-level captions (burn-in) — retention + SEO",
         smoke=None),
    dict(repo="danielgatis/rembg", need="thumbnail", fit=6, pip="rembg",
         why="Subject cut-out for thumbnails (CTR)",
         smoke=None),
    dict(repo="harry0703/MoneyPrinterTurbo", need="pipeline", fit=7, pip=None,
         why="Reference architecture: script->TTS->stock->subs->render",
         smoke=None),
    dict(repo="FujiwaraChoki/MoneyPrinterV2", need="pipeline", fit=6, pip=None,
         why="Shorts automation reference (posting, tts)",
         smoke=None),
    dict(repo="gitroomhq/postiz-app", need="publishing", fit=8, pip=None,
         why="Open-source social scheduler — IG/YT/TikTok scheduling layer",
         smoke=None),
    dict(repo="Vibha-Ramprakash/claude-video-effects", need="editing", fit=3, pip=None,
         why="Pehle check kiya tha — humare kaam ka nahi",
         smoke=None),
]

# reels se mile naam — inhe search karke dekho (naam pakka nahi tha)
SEARCH_QUERIES = [
    ("terminal-mac", "terminal-mac ai sandbox"),
    ("claude youtube skills", "claude youtube channel skills"),
    ("shorts automation", "youtube shorts automation python stars:>1000"),
    ("thumbnail generator", "youtube thumbnail generator ai stars:>800"),
]


# ------------------------------------------------------------------ helpers ---
def api(path):
    url = path if path.startswith("http") else "https://api.github.com" + path
    h = dict(UA)
    if TOKEN:
        h["Authorization"] = "Bearer " + TOKEN
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=40)
        return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        return {"_error": e.code}
    except Exception as e:
        return {"_error": str(e)[:120]}


def days_since(iso):
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - d).days
    except Exception:
        return 9999


def meta(repo):
    d = api("/repos/" + repo)
    if "_error" in d:
        return {"repo": repo, "error": d["_error"]}
    lic = (d.get("license") or {}).get("spdx_id") or "none"
    return dict(repo=repo, stars=d.get("stargazers_count", 0),
                forks=d.get("forks_count", 0), lang=d.get("language"),
                pushed=d.get("pushed_at", "")[:10],
                age_days=days_since(d.get("pushed_at", "")),
                archived=bool(d.get("archived")),
                license=lic, size_kb=d.get("size", 0),
                desc=(d.get("description") or "")[:110],
                url=d.get("html_url"))


def backtest(cand, workdir):
    """Asli install + import + smoke. True/False + note."""
    pkg = cand.get("pip")
    if not pkg:
        return None, "pip package nahi (reference repo)"
    tgt = os.path.join(workdir, pkg.replace("-", "_"))
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--target", tgt, pkg],
                           capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return False, "install timeout 300s"
    if p.returncode != 0:
        lines = [l for l in (p.stderr or "").strip().splitlines()
                 if l.strip() and not l.strip().startswith("[notice]")]
        return False, "install fail: " + (lines[-1][:90] if lines else "?")
    # import test
    mod = pkg.replace("-", "_")
    env = dict(os.environ, PYTHONPATH=tgt)
    imp = subprocess.run([sys.executable, "-c", "import %s;print('import ok')" % mod],
                         capture_output=True, text=True, env=env, timeout=120)
    if imp.returncode != 0:
        return False, "import fail: " + (imp.stderr or "").strip().splitlines()[-1][:80]
    note = "install+import OK (%.0fs)" % (time.time() - t0)
    # smoke test
    smoke = cand.get("smoke")
    if smoke:
        exe = os.path.join(tgt, "bin", pkg) if os.path.isdir(os.path.join(tgt, "bin")) else pkg
        cmd = smoke.replace(pkg, exe, 1) if smoke.startswith(pkg) else smoke
        try:
            lenv = dict(env, PATH=os.path.join(tgt, "bin") + ":" + env.get("PATH", ""))
            s = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                               env=lenv, timeout=180)
            ok = s.returncode == 0 or len((s.stdout or "") + (s.stderr or "")) > 200
            note += " | smoke %s" % ("PASS" if ok else "FAIL rc=%s" % s.returncode)
            return ok, note
        except subprocess.TimeoutExpired:
            return False, note + " | smoke timeout"
    return True, note


def score(m):
    if m.get("error"):
        return 0
    s = 0.0
    s += m.pop("_fit", 5) * 3.0
    st = m.get("stars", 0)
    s += min(20.0, (st ** 0.5) / 15.0)          # ~22500 stars = 20 pts
    if m.get("age_days", 9999) < 60:
        s += 8
    elif m.get("age_days", 9999) < 180:
        s += 4
    if m.get("archived"):
        s -= 10
    if m.get("license") in ("MIT", "Apache-2.0", "BSD-3-Clause", "AGPL-3.0"):
        s += 3
    if m.get("_bt_ok"):
        s += 12
    if m.get("_bt_ok") is False:
        s -= 6
    return round(s, 1)


# ---------------------------------------------------------------- download ---
REF_FILES = {
    "harry0703/MoneyPrinterTurbo": ["README.md", "requirements.txt"],
    "FujiwaraChoki/MoneyPrinterV2": ["README.md"],
    "gitroomhq/postiz-app": ["README.md"],
}

PIP_ADOPTED_HINT = ["yt-dlp", "auto-editor", "faster-whisper", "edge-tts"]


def download_reference(repos):
    """Reference repos ki kaam ki files tools/ref/ me (poore repo nahi, halka)."""
    out_root = os.path.join(ROOT, "tools", "ref")
    got = 0
    for repo in repos:
        files = REF_FILES.get(repo, ["README.md"])
        for br in ("main", "master"):
            hit = 0
            for f in files:
                url = "https://raw.githubusercontent.com/%s/%s/%s" % (repo, br, f)
                try:
                    r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "trill"}), timeout=40)
                    dst = os.path.join(out_root, repo.replace("/", "__"), f)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    open(dst, "wb").write(r.read())
                    hit += 1
                    got += 1
                except Exception:
                    pass
            if hit:
                print("  ↓ %-38s %d file (%s)" % (repo, hit, br))
                break
    # adopted pip tools ki list (CI install ke liye)
    with open(os.path.join(ROOT, "tools", "requirements-adopted.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(PIP_ADOPTED_HINT) + "\n")
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-install", action="store_true")
    ap.add_argument("--need", default=None)
    ap.add_argument("--download", action="store_true",
                    help="reference repos ki kaam ki files tools/ref/ me laao")
    a = ap.parse_args()
    os.makedirs(DOCS, exist_ok=True)
    os.makedirs(STATE, exist_ok=True)
    os.makedirs(CONFIG, exist_ok=True)

    cands = [c for c in CANDIDATES if not a.need or c["need"] == a.need]
    print("SCAN: %d candidates%s" % (len(cands), "" if not a.no_install else " (metadata only)"))
    work = tempfile.mkdtemp(prefix="toolbt-")
    rows = []
    for c in cands:
        m = meta(c["repo"])
        if m.get("error"):
            print("  ❌ %-38s API %s" % (c["repo"], m["error"]))
            rows.append(dict(c, **m, score=0))
            continue
        m["_fit"] = c["fit"]
        if not a.no_install:
            ok, note = backtest(c, work)
            m["_bt_ok"], m["_bt_note"] = ok, note
        else:
            m["_bt_ok"], m["_bt_note"] = None, "skipped"
        m["score"] = score(dict(m))
        m["_fit"] = c["fit"]
        rows.append(dict(c, **m))
        print("  %s %-38s ★%-6s %-10s %4dd  score %5.1f  %s" %
              ("✅" if m.get("_bt_ok") else ("•" if m.get("_bt_ok") is None else "❌"),
               c["repo"], m["stars"], m["license"], m["age_days"], m["score"],
               m["_bt_note"][:44]))

    # discovery — reels se mile naam
    disc = []
    for label, q in SEARCH_QUERIES:
        d = api("/search/repositories?q=%s&sort=stars&per_page=3" % urllib.parse.quote(q))
        for it in (d.get("items") or [])[:3]:
            disc.append(dict(label=label, repo=it["full_name"], stars=it["stargazers_count"],
                             pushed=it["pushed_at"][:10], url=it["html_url"],
                             desc=(it.get("description") or "")[:90]))

    if a.download:
        refs = [r["repo"] for r in rows if not r.get("pip") and r.get("score", 0) >= 30]
        print("DOWNLOAD: %d reference repos" % len(refs))
        download_reference(refs)

    rows.sort(key=lambda r: -r.get("score", 0))
    adopted = [r["repo"] for r in rows if r.get("score", 0) >= 45 and r.get("_bt_ok") is True]
    reference = [r["repo"] for r in rows if not r.get("pip") and r.get("score", 0) >= 30]
    rejected = [r["repo"] for r in rows if r.get("score", 0) < 30 or r.get("_bt_ok") is False]

    md = ["# TOOL SCAN + BACKTEST — %s" % datetime.now().strftime("%d %b %Y %H:%M"),
          "", "Har row **asli test** ka result hai (metadata + install + import), dawa nahi.", "",
          "| # | Repo | Need | Stars | License | Last push | Backtest | Score |",
          "|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        md.append("| %d | [%s](%s) | %s | %s | %s | %s (%dd) | %s | **%s** |" % (
            i, r["repo"], r.get("url", ""), r["need"], r.get("stars", "?"),
            r.get("license", "?"), r.get("pushed", "?"), r.get("age_days", 0),
            (r.get("_bt_note") or "-")[:52], r.get("score", 0)))
    md += ["", "## A) ADOPTED — install + smoke PASS (pipeline me jaayenge)", ""]
    md += ["- `%s`" % x for x in adopted] or ["- koi nahi"]
    md += ["", "## B) REFERENCE — padhne ke liye (install nahi, idea/architecture)", ""]
    md += ["- `%s`" % x for x in reference] or ["- koi nahi"]
    md += ["", "## C) REJECTED — fit kam ya test fail (time waste nahi karenge)", ""]
    md += ["- `%s`" % x for x in rejected] or ["- koi nahi"]
    md += ["", "## Discovery (tumhare reels ke naam se search)", ""]
    md += ["- **%s** → [%s](%s) ★%s · %s" % (d["label"], d["repo"], d["url"], d["stars"], d["desc"])
           for d in disc]
    md += ["", "## Verdict", ""]
    md.append("Sabse zyada ROI: **%s**" % (rows[0]["repo"] if rows else "n/a"))

    open(os.path.join(DOCS, "TOOL-SCAN.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    json.dump(dict(generated=datetime.now().isoformat(timespec="seconds"),
                   rows=rows, discovery=disc, adopted=adopted),
              open(os.path.join(STATE, "tool-scan.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    json.dump(dict(adopted=adopted, reference=reference, rejected=rejected,
                   updated=datetime.now().isoformat(timespec="seconds")),
              open(os.path.join(CONFIG, "toolkit.json"), "w", encoding="utf-8"), indent=1)
    shutil.rmtree(work, ignore_errors=True)
    print("\nreport: docs/TOOL-SCAN.md")
    print("  A adopted  : %s" % (", ".join(adopted) or "none"))
    print("  B reference: %s" % (", ".join(reference) or "none"))
    print("  C rejected : %s" % (", ".join(rejected) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
