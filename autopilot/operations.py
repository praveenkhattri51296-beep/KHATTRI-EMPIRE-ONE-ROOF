"""Reversible operations: manifests, QC, reports, backup proofs and safe pipeline plans."""
from __future__ import annotations
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def now() -> str: return datetime.now(timezone.utc).isoformat(timespec="seconds")
def read_json(path: Path, default: Any) -> Any:
    try: return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError): return default

def atomic_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)

def digest(path: Path) -> str:
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024), b""): h.update(block)
    return h.hexdigest()

def primary_bank(root: Path) -> Path:
    config = read_json(root / "config/control-plane.json", {})
    channels = config.get("channels", [])
    primary = next((c for c in channels if c.get("primary") and not c.get("paused")), None)
    candidate = root / primary["bank"] if primary and primary.get("bank") else root / "channel1-dark-v3/scripts-bank.json"
    return candidate

TOPICS = [
 "The fake attendance screenshot", "The canteen credit conspiracy", "The accidental college livestream",
 "The group project ghost", "The borrowed bike bluff", "The impossible gym challenge",
 "The anonymous confession page", "The hostel Wi-Fi detective", "The placement interview shortcut",
 "The birthday surprise leak", "The professor's mistaken voice note", "The influencer coupon disaster",
 "The lost ID card auction", "The exam timetable rumour", "The duplicate assignment mystery",
 "The farewell speech sabotage", "The library silent challenge", "The college fest VIP pass",
 "The fake internship email", "The midnight Maggi business"
]

def create_drafts(root: Path, count: int = 10) -> dict[str, Any]:
    bank_path = primary_bank(root)
    bank = read_json(bank_path, {})
    if bank_path.as_posix().endswith("toonbaazi/episodes.json"):
        proposals = [{"id": j["slug"], "episode": j.get("episode"), "title": j.get("title"),
                      "premise": j.get("premise"), "status": j.get("status"),
                      "approval": j.get("approval"), "note": "Development proposal; not owner-approved canon or publish-ready."}
                     for j in bank.get("jobs", []) if j.get("canon") == "proposal"]
        data = {"version": 1, "scope": "toonbaazi", "drafts": proposals}
        atomic_json(root / "state/toonbaazi-development.json", data)
        return {"created": 0, "total": len(proposals), "existing_bank_jobs": len(bank.get("jobs", [])),
                "scope": "toonbaazi_proposals"}
    dna = read_json(root/"config/channel-dna.json", {})
    out = read_json(root/"state/content-drafts.json", {"drafts": []})
    used = {d["topic"] for d in out["drafts"]}
    start = len(out["drafts"]) + 1
    for topic in TOPICS:
        if len(out["drafts"]) >= start-1+count or topic in used: continue
        n=len(out["drafts"])+1
        out["drafts"].append({"id": f"tb-draft-{n:03d}", "topic": topic, "status": "draft",
          "format": dna.get("episode_shape", []), "characters": list(dna.get("characters",{}))[:4],
          "hook": f"Sabko laga {topic.lower()} normal tha—phir Khattri ne ek detail notice ki.",
          "rights": "original-script-required", "created_at": now(),
          "note": "Concept only; dialogue, art, audio and final editorial review remain required."})
    atomic_json(root/"state/content-drafts.json", out)
    return {"created": len(out["drafts"])-(start-1), "total": len(out["drafts"]), "existing_bank_jobs": len(bank.get("jobs",[]))}

def build_rights_manifest(root: Path) -> dict[str, Any]:
    bank=read_json(primary_bank(root), {})
    old=read_json(root/"state/rights-manifest.json", {"items":{}})
    previous_items=old.get("items",{})
    items={}
    for job in bank.get("jobs",[]):
        slug=job.get("slug")
        if not slug: continue
        previous=previous_items.get(slug,{})
        items[slug]={
          "script": previous.get("script","original-unverified"),
          "visuals": previous.get("visuals","unverified"),
          "music": previous.get("music","none-or-unverified"),
          "sfx": previous.get("sfx","unverified"),
          "reviewer": previous.get("reviewer"), "evidence": previous.get("evidence",[]),
          "approved": bool(previous.get("approved",False)), "updated_at": previous.get("updated_at",now())
        }
    data={"version":1,"generated_at":now(),"items":items}
    atomic_json(root/"state/rights-manifest.json",data)
    return {"total":len(items),"approved":sum(bool(x["approved"]) for x in items.values())}

def quality_report(root: Path) -> dict[str, Any]:
    bank=read_json(primary_bank(root), {})
    rights=read_json(root/"state/rights-manifest.json", {"items":{}})["items"]
    queue=read_json(root/"state/publish-queue.json", {"items":[]})
    qmap={x.get("slug"):x for x in queue.get("items",[])}
    rows=[]
    for job in bank.get("jobs",[]):
        slug=job.get("slug",""); title=job.get("title","")
        runtime=job.get("runtime_target_sec", job.get("est_sec"))
        toonbaazi = primary_bank(root).as_posix().endswith("toonbaazi/episodes.json")
        render_file=qmap.get(slug,{}).get("file")
        checks={"slug":bool(slug), "title":0<len(title)<=100,
          "long_form": bool(job.get("kind") == "long" and isinstance(runtime, int) and 300 <= runtime <= 600) if toonbaazi else True,
          "story": bool(job.get("story_beats")) if toonbaazi else bool(job.get("points") or job.get("hook_say")),
          "owner_approval": job.get("approval") == "approved" if toonbaazi else True,
          "rights":bool(rights.get(slug,{}).get("approved")),
          "render":bool(render_file and (root/render_file).is_file() and job.get("render_status") in (None,"qc_passed"))}
        rows.append({"slug":slug,"checks":checks,"ready_to_publish":all(checks.values())})
    report={"generated_at":now(),"scope":"toonbaazi_production_readiness" if primary_bank(root).as_posix().endswith("toonbaazi/episodes.json") else "legacy",
            "jobs":rows,"ready":sum(r["ready_to_publish"] for r in rows),"total":len(rows)}
    atomic_json(root/"reports/quality.json",report); return {"ready":report["ready"],"total":report["total"]}

def backup_manifest(root: Path) -> dict[str, Any]:
    files=[]
    include=[root/"config", root/"policy", root/"autopilot", root/"toonbaazi", primary_bank(root), root/"state/publish-queue.json"]
    for item in include:
        paths=item.rglob('*') if item.is_dir() else [item]
        for p in paths:
            if p.is_file() and not p.name.endswith(('.db','.db-wal','.db-shm')):
                files.append({"path":str(p.relative_to(root)),"bytes":p.stat().st_size,"sha256":digest(p)})
    manifest={"version":1,"created_at":now(),"files":sorted(files,key=lambda x:x["path"])}
    atomic_json(root/"reports/backup-manifest.json",manifest); return {"files":len(files),"bytes":sum(x["bytes"] for x in files)}

def analytics_summary(root: Path) -> dict[str, Any]:
    data=read_json(root/"state/analytics.json", {"videos":[]})
    videos=data.get("videos",[])
    def avg(k):
        nums=[float(v[k]) for v in videos if isinstance(v.get(k),(int,float))]
        return round(sum(nums)/len(nums),2) if nums else None
    result={"videos":len(videos),"avg_ctr":avg("ctr"),"avg_view_percentage":avg("avg_view_percentage"),
            "returning_viewers":sum(int(v.get("returning_viewers",0)) for v in videos),
            "source":"owner export or official API only","updated_at":now()}
    atomic_json(root/"reports/analytics-summary.json",result); return result

def repair_overdue_queue(root: Path) -> dict[str, Any]:
    """Move stale queued slots forward. Never changes published records or triggers uploads."""
    path=root/"state/publish-queue.json"; data=read_json(path,{"items":[]})
    bank_path = primary_bank(root)
    active_slugs = {j.get("slug") for j in read_json(bank_path, {}).get("jobs", [])}
    scoped = bank_path.as_posix().endswith("toonbaazi/episodes.json")
    ist=timezone(timedelta(hours=5,minutes=30)); cursor=datetime.now(ist)+timedelta(hours=1)
    moved=0
    for item in sorted(data.get("items",[]),key=lambda x:x.get("slot","")):
        if item.get("state")!="queued" or (scoped and item.get("slug") not in active_slugs): continue
        try: slot=datetime.fromisoformat(item["slot"])
        except (KeyError,TypeError,ValueError): slot=cursor-timedelta(seconds=1)
        if slot.astimezone(ist)>cursor: continue
        kind=item.get("kind","long"); hour,minute=((19,30) if kind=="long" else (8,30))
        candidate=cursor.replace(hour=hour,minute=minute,second=0,microsecond=0)
        if candidate<=cursor: candidate+=timedelta(days=1)
        if kind=="short" and any(x.get("slot")==candidate.isoformat(timespec="minutes") for x in data["items"]):
            candidate=candidate.replace(hour=17,minute=30)
        item["slot"]=candidate.isoformat(timespec="minutes"); item["rescheduled_at"]=now(); moved+=1
        cursor=candidate+timedelta(minutes=1)
    if moved: atomic_json(path,data)
    return {"rescheduled":moved}


def pipeline_plan(root: Path, external_publish: bool=False) -> dict[str, Any]:
    queue=repair_overdue_queue(root)
    rights=build_rights_manifest(root); qc=quality_report(root); drafts=create_drafts(root,10)
    backup=backup_manifest(root); analytics=analytics_summary(root)
    actions=[
      {"stage":"memory","status":"done"}, {"stage":"queue_repair","status":"done","detail":queue},
      {"stage":"content_replenishment","status":"done","detail":drafts},
      {"stage":"rights","status":"blocked" if rights["approved"]<rights["total"] else "done","detail":rights},
      {"stage":"quality","status":"blocked" if qc["ready"]<qc["total"] else "done","detail":qc},
      {"stage":"backup_proof","status":"done","detail":backup},
      {"stage":"analytics","status":"waiting-data" if not analytics["videos"] else "done","detail":analytics},
      {"stage":"publish","status":"disabled" if not external_publish else "eligible-only"}
    ]
    plan={"generated_at":now(),"actions":actions,"fail_closed":True}
    atomic_json(root/"reports/pipeline-plan.json",plan); return plan

def run_tests(root: Path) -> dict[str, Any]:
    p=subprocess.run([sys.executable,"-m","unittest","discover","-s","tests","-v"],cwd=root,capture_output=True,text=True,timeout=180)
    return {"ok":p.returncode==0,"returncode":p.returncode,"tail":((p.stdout or '')+(p.stderr or '')).splitlines()[-12:]}
