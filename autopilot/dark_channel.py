"""Read-only recovery audit for the separate English dark-psychology channel."""
from __future__ import annotations
import hashlib, json, os
from pathlib import Path
from typing import Any


def _read(path: Path, default: Any) -> Any:
    try: return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError): return default


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def audit(root: Path) -> dict[str, Any]:
    cfg=_read(root/"config/dark-psychology.json",{})
    bank=_read(root/cfg.get("bank","channel1-dark-v3/scripts-bank.json"),{})
    queue=_read(root/cfg.get("queue","state/publish-queue.json"),{"items":[]})
    rights=_read(root/cfg.get("rights","state/dark-rights-manifest.json"),{"items":{}}).get("items",{})
    jobs=bank.get("jobs",[]); slugs=[j.get("slug") for j in jobs]
    output=root/cfg.get("output","channel1-dark-v3/output")
    renders={p.stem:p for p in output.glob("*.mp4") if p.is_file() and p.stat().st_size>0} if output.exists() else {}
    queued=[x for x in queue.get("items",[]) if x.get("slug") in set(slugs) and x.get("state")=="queued"]
    missing_files=[]
    for item in queued:
        file=item.get("file")
        if not file or not (root/file).is_file(): missing_files.append(item.get("slug"))
    text=" ".join(json.dumps(j,ensure_ascii=False).lower() for j in jobs)
    review_flags={
      "clinical_or_personality_labels":sum(word in json.dumps(j,ensure_ascii=False).lower() for j in jobs for word in ("narcissist","psychopath","sociopath")),
      "absolute_motive_language":sum(any(word in json.dumps(j,ensure_ascii=False).lower() for word in ("always","never","already chosen you","cannot")) for j in jobs),
    }
    hardened=root/"JARVIS-PATCH/scripts/auto_publish.py"; promoted=root/"scripts/auto_publish.py"
    publisher_match=bool(_sha(hardened) and _sha(hardened)==_sha(promoted))
    security=cfg.get("security",{})
    exact_identity=bool(cfg.get("expected_youtube_channel_id") or os.environ.get("EXPECTED_CHANNEL_ID"))
    analytics_doc=_read(root/cfg.get("analytics","state/dark-analytics.json"),{})
    cloud=_read(root/cfg.get("cloud_evidence","state/dark-cloud-evidence.json"),{})
    cloud_candidates=cloud.get("render_candidates",[])
    analytics=bool(analytics_doc.get("owner_export_verified")) and bool(analytics_doc.get("exact_youtube_channel_id"))
    approved=sum(bool(rights.get(slug,{}).get("approved")) for slug in slugs)
    gates={
      "publisher_hardened":publisher_match,
      "live_publish_disabled":security.get("live_publish_enabled") is False,
      "exact_channel_identity":exact_identity,
      "analytics_available":analytics,
      "queue_files_exist":bool(queued) and not missing_files,
      "renders_exist":bool(renders),
      "rights_approved":bool(slugs) and approved==len(slugs),
      "content_review_clear":not any(review_flags.values()),
    }
    return {
      "channel":cfg.get("channel_id"),"mode":cfg.get("status"),"jobs":len(jobs),
      "unique_slugs":len(slugs)==len(set(slugs)) and None not in slugs,
      "inventory":{"renders":len(renders),"cloud_render_candidates":len(cloud_candidates),"cloud_candidates_on_hold":sum(bool(x.get("holds")) for x in cloud_candidates),"queued":len(queued),"queue_missing_files":sorted(set(missing_files)),"rights_approved":approved},
      "historical_duplicate_holds":len(cloud.get("historical_duplicate_evidence",[])),
      "content_review_flags":review_flags,"security_gates":gates,
      "safe_to_activate":all(gates.values()),
      "recommendation":"Keep recovery read-only; rebuild content/rights/render inventory before exact-channel private scheduling." if not all(gates.values()) else "Eligible for explicit owner activation review.",
      "secret_values_exposed":False,
    }
