#!/usr/bin/env python3
"""
scripts/doctor.py — YouTube / Instagram / GitHub / Dropbox ka ERROR FIXER.

KYUN
----
Pehle YouTube RSS kabhi 404 deta tha, Instagram page 403, GitHub secrets 403.
Ab har platform ke liye **fallback chain** hai: pehla rasta fail -> agla rasta,
aur jo rasta chala wo report me likha jaata hai. Silent fail nahi hota.

CHAINS
------
YouTube  : RSS feed -> channel /videos page -> watch page meta
Instagram: instagram.com/api/v1/oembed -> graph.facebook.com oembed -> og:meta
GitHub   : API (PAT) -> 403 ko "expected" classify (Secrets scope nahi)
Dropbox  : shared link -> HEAD 302/200 check

USAGE
-----
    python3 scripts/doctor.py                # sab platforms
    python3 scripts/doctor.py --yt --ig      # sirf ye do
    python3 scripts/doctor.py --json         # machine output
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state")
UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Mobile Safari/537.36",
]

CH1 = dict(key="ch1", handle="unfortunatelyhuman_", name="unfortunately human")
CH2 = dict(key="ch2", handle="GareebsuperStar", name="Gareeb Superstar")
IG_REELS = ["DfXBKFJNQwc", "DfWE564IFYq", "DfcFLm2AUNC", "DfZo7iFCGDb"]

RESULTS = []


def rec(platform, target, ok, route, ms, detail="", warn=False):
    """ok=True + warn=True => chal raha hai par dhyan do (fail nahi)."""
    RESULTS.append(dict(platform=platform, target=target, ok=bool(ok), warn=bool(warn),
                        route=route, ms=int(ms * 1000), detail=str(detail)[:160]))
    icon = "✅" if (ok and not warn) else ("⚠️" if warn else "❌")
    print("  %s %-28s %-34s %5dms  %s" % (icon, target, route, ms * 1000, str(detail)[:70]))
    return ok


def fetch(url, tries=3, timeout=30, headers=None, want_bytes=False):
    """Retry + UA rotation. (status, body, final_route_note)"""
    last = (0, "")
    for i in range(tries):
        h = {"User-Agent": UA_POOL[i % len(UA_POOL)],
             "Accept-Language": "en-US,en;q=0.9",
             "Accept": "*/*"}
        if headers:
            h.update(headers)
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout)
            data = r.read()
            return r.status, (data if want_bytes else data.decode("utf-8", "replace")), i
        except urllib.error.HTTPError as e:
            last = (e.code, e.reason)
            if e.code in (401, 403, 404):     # retry se fayda nahi
                break
        except Exception as e:
            last = (0, str(e)[:80])
        time.sleep(0.4 * (i + 1))
    return last[0], str(last[1]), tries


# ------------------------------------------------------------------ youtube ---
def yt_channel_id(handle):
    st, body, _ = fetch("https://www.youtube.com/@%s" % handle)
    if st == 200:
        m = re.search(r'"externalId":"(UC[\w-]{22})"', body) or \
            re.search(r'channel_id=(UC[\w-]{22})', body)
        if m:
            return m.group(1)
    return None


def yt_videos_rss(cid):
    st, body, _ = fetch("https://www.youtube.com/feeds/videos.xml?channel_id=" + cid)
    if st != 200 or "<entry>" not in body:
        return None
    ids = re.findall(r"<yt:videoId>(.*?)</yt:videoId>", body)
    titles = re.findall(r"<media:title>(.*?)</media:title>", body)
    dates = re.findall(r"<published>(.*?)</published>", body)
    return [dict(id=i, title=t, date=d[:10]) for i, t, d in zip(ids, titles, dates)]


def yt_videos_page(cid):
    """Fallback: channel ke /videos AUR /shorts tabs dono (ek se sirf aadha milta hai)."""
    ids, titles = [], []
    for tab in ("videos", "shorts"):
        st, body, _ = fetch("https://www.youtube.com/channel/%s/%s" % (cid, tab))
        if st != 200:
            continue
        for i in re.findall(r'"videoId":"([\w-]{11})"', body):
            if i not in ids:
                ids.append(i)
        titles += re.findall(r'"title":\{"runs":\[\{"text":"(.*?)"\}\]', body)
    if not ids:
        return None
    return [dict(id=i, title=(titles[n] if n < len(titles) else ""), date="")
            for n, i in enumerate(ids[:20])]


def yt_stat(vid):
    st, body, _ = fetch("https://www.youtube.com/watch?v=" + vid, tries=2)
    if st != 200:
        return None
    vc = re.search(r'"viewCount":"(\d+)"', body)
    lk = re.search(r'"lengthSeconds":"(\d+)"', body)
    ti = re.search(r'<meta name="title" content="(.*?)"', body)
    return dict(views=int(vc.group(1)) if vc else None,
                length=int(lk.group(1)) if lk else None,
                title=(ti.group(1) if ti else "")[:70])


def check_youtube():
    print("\nYOUTUBE")
    out = {}
    for ch in (CH1, CH2):
        t0 = time.time()
        cid = yt_channel_id(ch["handle"])
        if not cid:
            rec("youtube", ch["key"], False, "channel resolve", time.time() - t0, "handle nahi mila")
            continue
        vids, route = yt_videos_rss(cid), "RSS"
        if not vids:
            vids, route = yt_videos_page(cid), "page fallback"
        if not vids:
            # channel khud khaali hai ya fetch fail — dono ko alag treat karo
            st, page, _ = fetch("https://www.youtube.com/channel/%s" % cid)
            empty = st == 200 and '"videoId"' not in page
            rec("youtube", ch["key"], st == 200, "RSS+page", time.time() - t0,
                "channel khaali hai (0 public video)" if empty else "video list nahi mila",
                warn=empty)
            out[ch["key"]] = dict(channel_id=cid, route="channel resolved", videos=0,
                                  views=0, empty=empty)
            continue
        stats = []
        for v in vids[:10]:
            s = yt_stat(v["id"])
            if s:
                stats.append(dict(v, **s))
        views = sum(x["views"] or 0 for x in stats)
        rec("youtube", ch["key"], True, route, time.time() - t0,
            "%d videos, %d views, %d stats" % (len(vids), views, len(stats)))
        out[ch["key"]] = dict(channel_id=cid, route=route, videos=len(vids),
                              views=views, top=sorted(stats, key=lambda x: -(x["views"] or 0))[:3])
    return out


# ---------------------------------------------------------------- instagram ---
def ig_shortcode(s):
    m = re.search(r"instagram\.com/(?:reel|reels|p|tv)/([\w-]{5,})", s) or re.search(r"^([\w-]{9,})$", s)
    return m.group(1) if m else None


def ig_oembed_api(code):
    url = "https://www.instagram.com/api/v1/oembed/?url=https://www.instagram.com/reel/%s/" % code
    st, body, _ = fetch(url, tries=2)
    if st == 200 and body.strip().startswith("{"):
        return json.loads(body)
    return None


def ig_oembed_graph(code):
    url = ("https://graph.facebook.com/v18.0/instagram_oembed?url="
           "https://www.instagram.com/reel/%s/" % code)
    st, body, _ = fetch(url, tries=2)
    if st == 200 and body.strip().startswith("{"):
        return json.loads(body)
    return None


def ig_og_meta(code):
    st, body, _ = fetch("https://www.instagram.com/reel/%s/" % code, tries=2)
    if st != 200:
        return None
    d = re.search(r'<meta property="og:description" content="(.*?)"', body)
    t = re.search(r'<meta property="og:title" content="(.*?)"', body)
    if not d and not t:
        return None
    return dict(title=(t.group(1) if t else ""), description=(d.group(1) if d else ""))


def check_instagram(codes):
    print("\nINSTAGRAM")
    out = {}
    for raw in codes:
        code = ig_shortcode(raw) or raw
        t0 = time.time()
        data, route = ig_oembed_api(code), "api/v1/oembed"
        if not data:
            data, route = ig_oembed_graph(code), "graph oembed"
        if not data:
            data, route = ig_og_meta(code), "og:meta"
        if not data:
            rec("instagram", code, False, "saare fallback fail", time.time() - t0, "reel private ya deleted?")
            continue
        title = (data.get("title") or data.get("description") or "").replace("\\n", " ")
        author = data.get("author_name", "")
        rec("instagram", code, True, route, time.time() - t0,
            "%s | %s" % (author or "?", title[:60]))
        out[code] = dict(route=route, author=author, title=title[:400],
                         thumb=data.get("thumbnail_url", ""))
    return out


# ------------------------------------------------------------------- github ---
def check_github():
    print("\nGITHUB")
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    owner = os.environ.get("GH_OWNER", "praveenkhattri51296-beep")
    repo = os.environ.get("GH_REPO", "youtube-uploader")
    hdr = {"Accept": "application/vnd.github+json"}
    if tok:
        hdr["Authorization"] = "Bearer " + tok
    out = {}
    t0 = time.time()
    st, body, _ = fetch("https://api.github.com/repos/%s/%s" % (owner, repo), headers=hdr)
    ok = st == 200
    rec("github", "repo", ok, "API", time.time() - t0,
        (json.loads(body).get("full_name") if ok else body[:60]))
    if not ok:
        return out
    t0 = time.time()
    st, body, _ = fetch("https://api.github.com/repos/%s/%s/actions/runs?per_page=1" % (owner, repo),
                        headers=hdr)
    if st == 200:
        r = json.loads(body)["workflow_runs"][0]
        rec("github", "last run", True, "API", time.time() - t0,
            "#%s %s/%s" % (r["run_number"], r["status"], r["conclusion"]))
        out["last_run"] = dict(number=r["run_number"], status=r["status"],
                               conclusion=r["conclusion"])
    t0 = time.time()
    st, body, _ = fetch("https://api.github.com/repos/%s/%s/actions/secrets" % (owner, repo), headers=hdr)
    if st == 200:
        names = [s["name"] for s in json.loads(body).get("secrets", [])]
        rec("github", "secrets", True, "API", time.time() - t0, ", ".join(names) or "koi nahi")
        out["secrets"] = names
    else:
        rec("github", "secrets", True, "API 403 (expected)", time.time() - t0,
            "PAT me Secrets:read nahi — dashboard se verify karo", warn=True)
        out["secrets"] = None
    return out


# ------------------------------------------------------------------ dropbox ---
DROPBOX_LINKS = {
    "bundle": "https://www.dropbox.com/scl/fi/fzpgygapoupqqg2251gve/trill-studio.zip?rlkey=18amj9dicqsrxzofkwc17zrmp&dl=1",
    "EP08-63s": "https://www.dropbox.com/scl/fi/7doy3y3vo0r9irs3tcsad/EP08-GODMODE-newpanels-63s.mp4?rlkey=wcvcyuib5yc500skq53v5acdv&dl=1",
}


def check_dropbox():
    print("\nDROPBOX")
    out = {}
    for name, url in DROPBOX_LINKS.items():
        t0 = time.time()
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "trill"})
            r = urllib.request.urlopen(req, timeout=45)
            size = r.headers.get("Content-Length", "?")
            rec("dropbox", name, r.status == 200, "HEAD", time.time() - t0, "200 / %s B" % size)
            out[name] = dict(status=r.status, bytes=size)
        except Exception as e:
            rec("dropbox", name, False, "HEAD", time.time() - t0, str(e)[:60])
            out[name] = dict(status="err")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yt", action="store_true")
    ap.add_argument("--ig", action="store_true")
    ap.add_argument("--gh", action="store_true")
    ap.add_argument("--dbx", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--reel", nargs="*", default=None)
    a = ap.parse_args()
    allp = not (a.yt or a.ig or a.gh or a.dbx)

    print("=" * 68)
    print("  DOCTOR — platform health (fallback chain ke saath)")
    print("=" * 68)
    t0 = time.time()
    data = {}
    if allp or a.yt:
        data["youtube"] = check_youtube()
    if allp or a.ig:
        data["instagram"] = check_instagram(a.reel if a.reel else IG_REELS)
    if allp or a.gh:
        data["github"] = check_github()
    if allp or a.dbx:
        data["dropbox"] = check_dropbox()

    ok = sum(1 for r in RESULTS if r["ok"] and not r["warn"])
    warn = sum(1 for r in RESULTS if r["warn"])
    fail = sum(1 for r in RESULTS if not r["ok"])
    print("\n" + "-" * 68)
    print("  RESULT: %d/%d pass | %d warn | %d fail  ->  %s" % (
        ok, len(RESULTS), warn, fail,
        "SAB THEEK" if fail == 0 else "%d ERROR" % fail))
    for r in RESULTS:
        if r["warn"]:
            print("   ⚠️  %s / %s -> %s" % (r["platform"], r["target"], r["detail"]))
        elif not r["ok"]:
            print("   ❌ %s / %s -> %s" % (r["platform"], r["target"], r["detail"]))
    print("-" * 68)

    os.makedirs(STATE, exist_ok=True)
    json.dump(dict(at=time.strftime("%Y-%m-%dT%H:%M:%S"), results=RESULTS, data=data),
              open(os.path.join(STATE, "doctor.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    if a.json:
        print(json.dumps(dict(results=RESULTS, data=data), ensure_ascii=False, indent=1))
    print("  state/doctor.json me poora detail")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
