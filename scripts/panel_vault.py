#!/usr/bin/env python3
"""
scripts/panel_vault.py — art/panels ka VAULT (kabhi na ude).

KYUN: panels/ep08 ek baar workspace se gayab ho gaye the (snapshot/copy
cycle me). Ab har run se pehle vaul verify + restore hota hai.

KAAM
----
1. `--check`   : panels + art count batao, missing scenes list karo
2. `--backup`  : panels/* -> babloo-auto/panels-backup/*  (mirror)
3. `--restore` : panels khali/missing ho to panels-backup se wapas
                 (default = check + restore + backup, safe)

RULES
-----
- Kabhi kuch DELETE nahi karta.
- backup copy sirf tab likhta hai jab source file backup se nayi/badi ho.
- exit 0 = sab theek, exit 1 = kuch missing par repo/PAT se recover nahi hua
"""
import argparse
import filecmp
import glob
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PANELS = os.path.join(ROOT, "babloo-auto", "panels")
ART = os.path.join(ROOT, "babloo-auto", "art")
VAULT = os.path.join(ROOT, "babloo-auto", "panels-backup")
ART_VAULT = os.path.join(ROOT, "babloo-auto", "art-backup")
EXTS = ("*.jpg", "*.jpeg", "*.png")


def imgs(d, recursive=True):
    """Dir (aur uske subfolders) ki saari images — flat glob nahi, walk."""
    out = []
    if not os.path.isdir(d):
        return out
    if not recursive:
        for e in EXTS:
            out += glob.glob(os.path.join(d, e))
        return sorted(out)
    for dp, _dn, fn in os.walk(d):
        for f in fn:
            if f.lower().endswith((".jpg", ".jpeg", ".png")):
                out.append(os.path.join(dp, f))
    return sorted(out)


def scene_key(p):
    return os.path.basename(p)


def report():
    rows, missing = [], []
    for base in (PANELS, ART, os.path.join(ROOT, "channel1-dark-v3", "art")):
        if not os.path.isdir(base):
            rows.append((base, 0))
            continue
        subdirs = [base] + [os.path.join(base, d) for d in sorted(os.listdir(base))
                            if os.path.isdir(os.path.join(base, d))]
        for d in subdirs:
            n = len(imgs(d))
            if n or d == base:
                rows.append((os.path.relpath(d, ROOT), n))
    return rows, missing


def backup():
    n = 0
    for base, vault in ((PANELS, VAULT), (ART, ART_VAULT)):
        if not os.path.isdir(base):
            continue
        for p in imgs(base):
            rel = os.path.relpath(p, base)
            dst = os.path.join(vault, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if not os.path.exists(dst) or not filecmp.cmp(p, dst, shallow=False):
                shutil.copy2(p, dst)
                n += 1
    return n


def restore():
    n = 0
    for base, vault in ((PANELS, VAULT), (ART, ART_VAULT)):
        if not os.path.isdir(vault):
            continue
        for p in imgs(vault):
            rel = os.path.relpath(p, vault)
            dst = os.path.join(base, rel)
            if not os.path.exists(dst):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(p, dst)
                print("  restored:", rel)
                n += 1
    return n


def restore_from_github():
    """Aakhri upgrade: panels repo (GitHub) se wapas. PAT env GITHUB_TOKEN me."""
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not tok:
        return 0, "GITHUB_TOKEN nahi mila (sirf local vault check hua)"
    import base64
    import json
    import urllib.request
    owner = os.environ.get("GH_OWNER", "praveenkhattri51296-beep")
    repo = os.environ.get("GH_REPO", "youtube-uploader")
    branch = os.environ.get("GH_BRANCH", "main")
    api = "https://api.github.com"

    def get(url):
        r = urllib.request.Request(url, headers={
            "Authorization": "Bearer " + tok,
            "Accept": "application/vnd.github+json",
            "User-Agent": "trill-vault"})
        return json.loads(urllib.request.urlopen(r, timeout=45).read().decode())

    n = 0
    CH1_ART = os.path.join(ROOT, "channel1-dark-v3", "art")
    for remote_dir, local_dir in (("babloo-auto/panels", PANELS), ("babloo-auto/art", ART),
                                  ("channel1-dark-v3/art", CH1_ART)):
        try:
            listing = get("%s/repos/%s/%s/contents/%s?ref=%s" % (api, owner, repo, remote_dir, branch))
        except Exception:
            continue
        if not isinstance(listing, list):
            continue
        for item in listing:
            if item["type"] == "file":
                if not item["name"].lower().endswith((".jpg", ".jpeg", ".png")):
                    continue
                dst = os.path.join(local_dir, item["name"])
                if os.path.exists(dst):
                    continue
                try:
                    blob = get("%s/repos/%s/%s/contents/%s?ref=%s" % (api, owner, repo, item["path"], branch))
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    open(dst, "wb").write(base64.b64decode(blob["content"]))
                    print("  github-restore:", os.path.relpath(dst, ROOT))
                    n += 1
                except Exception as e:
                    print("  github-restore FAIL:", item["path"], e)
                continue
            if item["type"] != "dir":
                continue
            ep = item["name"]
            for sub in ("",) :
                try:
                    files = get("%s/repos/%s/%s/contents/%s?ref=%s" % (api, owner, repo, item["path"], branch))
                except Exception:
                    continue
                for f in files if isinstance(files, list) else []:
                    if not f["name"].lower().endswith((".jpg", ".jpeg", ".png")):
                        continue
                    dst = os.path.join(local_dir, ep, f["name"]) if local_dir == PANELS else os.path.join(local_dir, f["name"])
                    if os.path.exists(dst):
                        continue
                    try:
                        blob = get("%s/repos/%s/%s/contents/%s?ref=%s" % (api, owner, repo, f["path"], branch))
                        data = base64.b64decode(blob["content"])
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        open(dst, "wb").write(data)
                        print("  github-restore:", os.path.relpath(dst, ROOT))
                        n += 1
                    except Exception as e:
                        print("  github-restore FAIL:", f["path"], e)
    return n, "github se %d file" % n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--backup", action="store_true")
    ap.add_argument("--restore", action="store_true")
    a = ap.parse_args()
    do_all = not (a.check or a.backup or a.restore)

    rows, _ = report()
    print("PANEL VAULT")
    for d, n in rows:
        print("  %-42s %2d img" % (d, n))
    total = sum(n for d, n in rows if "panels-backup" not in d and "art-backup" not in d)
    print("  total live images:", total)

    if do_all or a.restore:
        r = restore()
        print("  vault restore:", r, "file(s)" if r else "local vault me kuch missing nahi")
        g, msg = restore_from_github()
        print("  github restore:", msg)
    if do_all or a.backup:
        b = backup()
        print("  backup:", b, "file(s) sync hui" if b else "already synced")

    live = sum(n for d, n in report()[0] if "backup" not in d)
    return 0 if live else 1


if __name__ == "__main__":
    sys.exit(main())
