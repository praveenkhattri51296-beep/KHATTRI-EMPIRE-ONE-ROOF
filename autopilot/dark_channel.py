"""Read-only recovery audit for the separate English dark-psychology channel."""
from __future__ import annotations
import json, os
from pathlib import Path
from typing import Any


def _read(path: Path, default: Any) -> Any:
    try: return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError): return default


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
    promoted=root/"scripts/auto_publish.py"
    publisher_text=promoted.read_text(encoding="utf-8") if promoted.is_file() else ""
    publisher_match=bool(publisher_text and '"--privacy", "private"' in publisher_text and
                         "BLOCKED: live upload disabled" in publisher_text and
                         '"--privacy", "public"' not in publisher_text)
    security=cfg.get("security",{})
    vault_path=root/cfg.get("vault",".secure/ch1-vault.json.enc")
    vault_ready=vault_path.is_file() and not vault_path.is_symlink() and (vault_path.stat().st_mode & 0o077)==0 and (vault_path.parent.stat().st_mode & 0o077)==0
    exact_identity=bool(cfg.get("expected_youtube_channel_id") or os.environ.get("EXPECTED_CHANNEL_ID"))
    analytics_doc=_read(root/cfg.get("analytics","state/dark-analytics.json"),{})
    branding=_read(root/cfg.get("branding","channel1-dark-v3/branding/channel-branding.json"),{})
    branding_assets=branding.get("assets",{})
    branding_ready=branding.get("activation_status")=="assets_approved_locally_not_applied_to_youtube" and all((root/"channel1-dark-v3/branding"/branding_assets.get(key,"")).is_file() for key in ("profile_upload","banner_upload"))
    cloud=_read(root/cfg.get("cloud_evidence","state/dark-cloud-evidence.json"),{})
    cloud_candidates=cloud.get("render_candidates",[])
    recovery_batch=_read(root/cloud.get("recovery_batch","channel1-dark-v3/recovery-batch-v1.json"),{})
    recovery_candidates=recovery_batch.get("candidates",[])
    recovery_slugs={x.get("slug") for x in recovery_candidates}
    cloud_slugs={x.get("slug") for x in cloud_candidates}
    unsafe_rewrites=[]
    for item in recovery_candidates:
        draft=" ".join(str(item.get(key,"")) for key in ("draft_title","hook","script")).lower()
        if len(str(item.get("script","")).split()) < 100 or any(word in draft for word in ("narcissist","psychopath","sociopath")):
            unsafe_rewrites.append(item.get("slug"))
    rewrite_status={
      "drafts":len(recovery_candidates),
      "covers_cloud_candidates":bool(cloud_slugs) and recovery_slugs==cloud_slugs,
      "unsafe_or_thin":sorted(x for x in unsafe_rewrites if x),
      "approved":recovery_batch.get("status")=="approved",
    }
    analytics=bool(analytics_doc.get("owner_export_verified")) and bool(analytics_doc.get("exact_youtube_channel_id"))
    approved=sum(bool(rights.get(slug,{}).get("approved")) for slug in slugs)
    gates={
      "publisher_hardened":publisher_match,
      "live_publish_disabled":security.get("live_publish_enabled") is False,
      "owner_vault_ready":vault_ready,
      "branding_assets_ready":branding_ready,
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
      "vault":{"present":vault_path.is_file(),"permissions_ok":vault_ready,"entries":"locked","secret_values_exposed":False},
      "branding":{"ready":branding_ready,"status":branding.get("activation_status"),"applied_to_youtube":False},
      "recovery_rewrites":rewrite_status,
      "content_review_flags":review_flags,"security_gates":gates,
      "safe_to_activate":all(gates.values()),
      "recommendation":"Keep recovery read-only; rebuild content/rights/render inventory before exact-channel private scheduling." if not all(gates.values()) else "Eligible for explicit owner activation review.",
      "secret_values_exposed":False,
    }
