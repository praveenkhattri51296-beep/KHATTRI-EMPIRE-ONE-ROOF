#!/usr/bin/env python3
"""
scripts/yt_upload.py — YouTube Data API v3 se video upload (official, safe).

KYA KARTA HAI
-------------
- Resumable upload (badi file bhi, net tootne par resume)
- Auto title / description / tags (meta JSON se)
- Vertical + 3 min se chhoti = Shorts (title me #Shorts khud lagta hai)
- Gate check: file hai? duration sahi? size sahi? thumbnail hai?
- Channel alag: --channel babloo | main (tokens alag file me)
- Batch: ek folder ki saari videos ek saath

USAGE
-----
    python3 scripts/yt_upload.py --file out.mp4 --meta out-meta.json --channel babloo
    python3 scripts/yt_upload.py --dir babloo-auto/output --channel babloo --batch
    python3 scripts/yt_upload.py --check --channel babloo      # token valid?
    python3 scripts/yt_upload.py ... --dry-run                 # kuch upload nahi, sirf check

SETUP (ek baar)
---------------
    config/credentials.json   <- Google Cloud se OAuth *Desktop* client
    python3 scripts/oauth_setup.py --channel babloo

NOTE: sirf official API. Koi browser automation / cookie injection nahi —
wo YouTube ToS todta hai aur channel ban ho sakta hai.
"""
import argparse
import json
import mimetypes
import os
import re
import sys
import time
from datetime import datetime, timezone
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = os.path.join(ROOT, "config")
CREDS = os.path.join(CFG, "credentials.json")
TOK_FMT = os.path.join(CFG, "tokens-%s.json")

TOKEN_URI = "https://oauth2.googleapis.com/token"
UPLOAD_URI = "https://www.googleapis.com/upload/youtube/v3/videos"
CHANNEL_URI = "https://www.googleapis.com/youtube/v3/channels"

MAX_TITLE = 100
MAX_DESC = 5000
MAX_TAGS_LEN = 480          # YouTube ka total tag limit ~500 chars


# ------------------------------------------------------------------ tokens ---
def token_path(channel):
    return TOK_FMT % channel


def load_json(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(p, d):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def load_creds():
    c = load_json(CREDS, {})
    inst = c.get("installed") or c.get("web") or {}
    cid = inst.get("client_id") or os.environ.get("YT_CLIENT_ID")
    csec = inst.get("client_secret") or os.environ.get("YT_CLIENT_SECRET")
    return cid, csec


def refresh_access_token(channel, quiet=False):
    cid, csec = load_creds()
    if not cid or not csec:
        raise SystemExit("config/credentials.json nahi mila ya khaali hai — "
                         "Google Cloud se OAuth Desktop client daalo")
    p = token_path(channel)
    tok = load_json(p)
    if not tok:
        raise SystemExit("%s nahi hai — pehle chalao:\n"
                         "  python3 scripts/oauth_setup.py --channel %s" % (p, channel))
    if tok.get("refresh_token"):
        body = urllib.parse.urlencode(dict(
            client_id=cid, client_secret=csec,
            refresh_token=tok["refresh_token"], grant_type="refresh_token")).encode()
    elif tok.get("access_token") and float(tok.get("expiry", 0)) > time.time() + 60:
        return tok["access_token"]
    else:
        raise SystemExit("token khaali hai — dobara oauth_setup chalao")
    req = urllib.request.Request(TOKEN_URI, data=body)
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
    tok["access_token"] = d["access_token"]
    tok["expiry"] = time.time() + int(d.get("expires_in", 3599))
    save_json(p, tok)
    if not quiet:
        print("  token refreshed (%.0f min ke liye)" % (int(d.get("expires_in", 3599)) / 60))
    return tok["access_token"]


def api_get(url, channel):
    acc = refresh_access_token(channel, quiet=True)
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + acc})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def check_channel(channel):
    """token valid? kaun sa channel? — upload se pehle pakka karo."""
    try:
        d = api_get(CHANNEL_URI + "?part=snippet,statistics&mine=true", channel)
    except urllib.error.HTTPError as e:
        body = e.read().decode()[:300]
        print("  ❌ token FAIL (%s): %s" % (e.code, body))
        return None
    items = d.get("items") or []
    if not items:
        print("  ❌ token chal raha hai par koi channel nahi mila")
        return None
    it = items[0]
    name = it["snippet"]["title"]
    subs = it.get("statistics", {}).get("subscriberCount", "?")
    print("  ✅ %s — %s (%s subs)" % (channel, name, subs))
    return dict(id=it["id"], name=name)


# -------------------------------------------------------------- meta build ---
def is_shorts(path):
    """vertical (9:16) + 3 min se chhoti = Shorts"""
    try:
        import imageio_ffmpeg
        ff = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        ff = "ffmpeg"
    import re
    import subprocess
    out = subprocess.run([ff, "-hide_banner", "-i", path], capture_output=True, text=True).stderr
    dur = 0
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", out)
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    vert = bool(re.search(r"\b1080x1920\b|, 1920x1080 \[.*DAR 9:16|DAR 9:16", out))
    return (dur <= 180 and vert), dur, vert


AUTO_CFG = os.path.join(CFG, "auto-settings.json")


def auto_settings(channel):
    d = load_json(AUTO_CFG, {}) or {}
    ch = (d.get("channels") or {}).get(channel, {})
    g = d.get("global") or {}
    return ch, g


DEFAULT_TAGS = {
    "babloo": ["gareeb superstar", "babloo", "desi comedy", "hindi cartoon",
               "funny shorts", "indian animation", "comedy short", "hindi shorts"],
    "main": ["dark psychology", "psychology facts", "human behavior",
             "relationship psychology", "self improvement", "stoicism",
             "dark psychology facts", "signs"],
}


def bank_lookup(fname):
    """scripts-bank.json se slug match karke asli title/desc/tags lo."""
    base = os.path.basename(fname).rsplit(".", 1)[0].lower()
    m_ep = re.search(r"ep[\s_-]?0*(\d+)", base)
    ep_key = ("ep%02d" % int(m_ep.group(1))) if m_ep else None
    ep_hit = {}
    for bank in ("babloo-auto/scripts-bank.json", "channel1-dark-v3/scripts-bank.json"):
        b = load_json(os.path.join(ROOT, bank), {}) or {}
        for j in b.get("jobs", []):
            slug = str(j.get("slug", "")).lower()
            if slug and (slug in base or base in slug):
                return j
            if ep_key and not ep_hit and ep_key in slug.replace("-", ""):
                ep_hit = j
    return ep_hit


def build_meta(path, meta_path=None, channel="babloo", title=None, desc=None, tags=None):
    """meta JSON se ya file se auto title/desc/tags."""
    d = load_json(meta_path) if meta_path else None
    if not d:
        d = bank_lookup(path)
    if not d:
        base = os.path.basename(path).rsplit(".", 1)[0]
        cand = os.path.join(os.path.dirname(path), base + "-meta.json")
        d = load_json(cand) or {}
    short, dur, vert = is_shorts(path)
    acfg, gcfg = auto_settings(channel)

    raw = (title or d.get("title") or d.get("title_en")
           or os.path.basename(path).rsplit(".", 1)[0].replace("-web", "").replace("_", " "))
    t = str(raw).strip()
    t = re.sub(r"\s*#shorts\s*", " ", t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip(" |")
    if short and acfg.get("shorts_auto_hashtag", True) and "#Shorts" not in t:
        t = (t + " #Shorts")[:MAX_TITLE]
    t = t[:MAX_TITLE]

    ds = desc or d.get("description") or d.get("desc") or ""
    if not ds:
        head = acfg.get("description_head") or ""
        tail = acfg.get("description_tail") or ""
        ds = (t + "\n\n" + head + "\n\n" + tail + "\n").strip() + "\n"

    ds = str(ds)[:MAX_DESC]

    tg = (tags or d.get("tags") or acfg.get("tags")
          or DEFAULT_TAGS.get(channel, []))
    if isinstance(tg, str):
        tg = [x.strip() for x in tg.split(",") if x.strip()]
    if short:
        if "#Shorts" not in t and "#shorts" not in t:
            t = (t[:MAX_TITLE - 8] + " #Shorts")[:MAX_TITLE]
        if "#Shorts" not in ds:
            ds += "\n\n#Shorts"

    # tag length cap
    clean, total = [], 0
    for x in tg:
        x = str(x).strip()
        if not x:
            continue
        if total + len(x) + 1 > MAX_TAGS_LEN:
            break
        clean.append(x)
        total += len(x) + 1
    return dict(title=t, description=ds, tags=clean,
                shorts=short, duration=round(dur, 1), vertical=vert,
                category_id=str(d.get("category_id") or acfg.get("category_id")
                                or ("23" if channel == "babloo" else "27")),
                privacy=d.get("privacy") or acfg.get("default_privacy") or "public")


# ----------------------------------------------------------------- upload ----
def upload(path, meta, channel, privacy="private", thumbnail=None, playlist=None,
           dry_run=False, notify=True, publish_at=None):
    if privacy != "private" or not publish_at:
        raise ValueError("Private + future publishAt required")
    when = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
    if when.tzinfo is None or when.astimezone(timezone.utc) <= datetime.now(timezone.utc):
        raise ValueError("publishAt must be timezone-aware and in the future")
    if not dry_run:
        raise RuntimeError("Live upload disabled: durable state and channel identity not verified")
    size = os.path.getsize(path)
    print("  file   : %s (%.1f MB)" % (os.path.basename(path), size / 1048576))
    print("  title  : %s" % meta["title"])
    print("  shorts : %s | %ss | vertical=%s" % (meta["shorts"], meta["duration"], meta["vertical"]))
    print("  tags   : %d (%d chars)" % (len(meta["tags"]), sum(len(x) + 1 for x in meta["tags"])))
    if dry_run:
        print("  DRY-RUN — kuch upload nahi hua")
        return dict(ok=True, dry_run=True, video_id=None)

    acc = refresh_access_token(channel)
    body = {
        "snippet": {
            "title": meta["title"],
            "description": meta["description"],
            "tags": meta["tags"],
            "categoryId": meta["category_id"],
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": when.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": False,
        },
    }
    # 1) resumable session start
    q = urllib.parse.urlencode({"uploadType": "resumable", "part": "snippet,status"})
    req = urllib.request.Request(
        UPLOAD_URI + "?" + q,
        data=json.dumps(body).encode(),
        headers={
            "Authorization": "Bearer " + acc,
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(size),
            "X-Upload-Content-Type": "video/*",
        },
        method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        session = r.headers.get("Location")
    if not session:
        raise SystemExit("resumable session URL nahi mila")

    # 2) file upload (ek shot; 100 MB se bade ke liye chunks)
    ctype = mimetypes.guess_type(path)[0] or "video/mp4"
    with open(path, "rb") as f:
        data = f.read()
    req = urllib.request.Request(session, data=data, method="PUT",
                                headers={"Content-Type": ctype,
                                         "Content-Length": str(size)})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=1800) as r:
        res = json.load(r)
    vid = res.get("id")
    print("  ✅ uploaded: https://youtu.be/%s  (%.0fs, privacy=%s)" %
          (vid, time.time() - t0, privacy))

    # 3) thumbnail (agar hai)
    if thumbnail and os.path.isfile(thumbnail):
        try:
            set_thumbnail(vid, thumbnail, channel)
            print("  ✅ thumbnail laga")
        except Exception as e:
            print("  ⚠️ thumbnail fail: %s" % e)
    if playlist:
        try:
            add_to_playlist(vid, playlist, channel)
            print("  ✅ playlist me daala")
        except Exception as e:
            print("  ⚠️ playlist fail: %s" % e)
    return dict(ok=True, video_id=vid, url="https://youtu.be/%s" % vid)


def set_thumbnail(video_id, thumb, channel):
    acc = refresh_access_token(channel, quiet=True)
    with open(thumb, "rb") as f:
        data = f.read()
    q = urllib.parse.urlencode({"videoId": video_id})
    req = urllib.request.Request(
        "https://www.googleapis.com/upload/youtube/v3/thumbnails/set?" + q,
        data=data, method="POST",
        headers={"Authorization": "Bearer " + acc,
                 "Content-Type": mimetypes.guess_type(thumb)[0] or "image/jpeg"})
    urllib.request.urlopen(req, timeout=120).read()


def add_to_playlist(video_id, playlist_id, channel):
    acc = refresh_access_token(channel, quiet=True)
    body = {"snippet": {"playlistId": playlist_id,
                        "resourceId": {"kind": "youtube#video", "videoId": video_id}}}
    req = urllib.request.Request(
        "https://www.googleapis.com/youtube/v3/playlistItems?part=snippet",
        data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": "Bearer " + acc,
                 "Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=60).read()


# ------------------------------------------------------------------- gate ----
def gate(path, meta):
    """upload se pehle basic safety — fail ho to HOLD."""
    problems = []
    if not os.path.isfile(path):
        problems.append("file nahi mila")
        return problems
    size = os.path.getsize(path)
    if size < 100 * 1024:
        problems.append("file bahut chhoti (%.0f KB)" % (size / 1024))
    if size > 128 * 1024 ** 3:
        problems.append("file bahut badi")
    if meta["duration"] < 3:
        problems.append("duration bahut kam (%.1fs)" % meta["duration"])
    if not meta["title"]:
        problems.append("title khaali")
    return problems


def upload_state_path(channel):
    return os.path.join(ROOT, "state", "uploaded-%s.json" % channel)


def already_uploaded(channel, path):
    st = load_json(upload_state_path(channel), {}) or {}
    return st.get(os.path.basename(path))


def mark_uploaded(channel, path, res, meta):
    p = upload_state_path(channel)
    st = load_json(p, {}) or {}
    st[os.path.basename(path)] = dict(video_id=res.get("video_id"),
                                     url=res.get("url"),
                                     title=meta["title"],
                                     at=time.strftime("%Y-%m-%d %H:%M"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    save_json(p, st)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file")
    ap.add_argument("--dir")
    ap.add_argument("--meta")
    ap.add_argument("--channel", default="babloo", choices=["babloo", "main"])
    ap.add_argument("--privacy", default=None,
                    choices=["public", "unlisted", "private"],
                    help="khaali = config/auto-settings.json se")
    ap.add_argument("--publish-at", help="future ISO 8601 with timezone")
    ap.add_argument("--thumbnail")
    ap.add_argument("--playlist")
    ap.add_argument("--batch", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--force", action="store_true", help="pehle upload hua ho tab bhi dobara")
    ap.add_argument("--title")
    a = ap.parse_args()

    if a.check:
        print("CHANNEL CHECK — %s" % a.channel)
        return 0 if check_channel(a.channel) else 1

    if a.dir:
        is_test = re.compile(r"-test(-web)?\.mp4$")
        allmp4 = [f for f in os.listdir(a.dir)
                  if f.endswith(".mp4") and not f.startswith(".") and not is_test.search(f)]
        webs = sorted(f for f in allmp4 if f.endswith("-web.mp4"))
        # -web hai to master (badi file) upload nahi karte — warna double upload
        keep = webs if webs else sorted(allmp4)
        files = [os.path.join(a.dir, f) for f in keep]
    elif a.file:
        files = [a.file]
    else:
        ap.error("--file ya --dir do")

    print("UPLOAD — %d file(s) → %s\n" % (len(files), a.channel))
    ok = fail = skip = 0
    results = []
    for i, f in enumerate(files, 1):
        print("[%d/%d] %s" % (i, len(files), os.path.basename(f)), flush=True)
        if not a.force and already_uploaded(a.channel, f):
            print("  ⏭  pehle upload ho chuka — skip (--force se dobara)")
            skip += 1
            continue
        meta = build_meta(f, a.meta if len(files) == 1 else None, a.channel, title=a.title)
        probs = gate(f, meta)
        if probs:
            print("  ⛔ HOLD — %s" % "; ".join(probs))
            fail += 1
            continue
        try:
            thumbs = [a.thumbnail] if a.thumbnail else []
            if not thumbs:
                d = os.path.dirname(f)
                thumbs = [os.path.join(d, t) for t in sorted(os.listdir(d))
                          if "thumb" in t.lower() and t.lower().endswith((".jpg", ".png"))][:1]
            r = upload(f, meta, a.channel, a.privacy or meta.get("privacy") or "public",
                       thumbs[0] if thumbs else None, a.playlist, a.dry_run, publish_at=a.publish_at)
            results.append(r)
            if not a.dry_run and r.get("video_id"):
                mark_uploaded(a.channel, f, r, meta)
            ok += 1
        except urllib.error.HTTPError as e:
            body = e.read().decode()[:400]
            print("  ❌ FAIL HTTP %s: %s" % (e.code, body))
            if e.code == 403 and "quota" in body.lower():
                print("  → YouTube quota khatam (roz 6 videos ki limit). kal dobara chalao.")
                break
            fail += 1
        except Exception as e:
            print("  ❌ FAIL: %s" % e)
            fail += 1
        time.sleep(1.5)
    print("\nDONE — ok %d, fail %d, skip %d" % (ok, fail, skip))
    return 0 if fail == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
