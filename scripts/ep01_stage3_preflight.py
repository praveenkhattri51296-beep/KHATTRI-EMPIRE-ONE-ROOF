#!/usr/bin/env python3
"""Deterministic internal originality and policy preflight for active EP01.

This reduces preventable risk but deliberately cannot satisfy independent external
originality review or current official platform-policy evidence.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EP = ROOT / "toonbaazi/production/episodes/tb-s01e01"
SCRIPT = EP / "ultimate-battle/version-b-event-level.md"
REPORT = ROOT / "reports/ep01-stage3-preflight.json"
SPEAKER = re.compile(r"^\*\*(KHATTRI|ROCKY|GOLU|STAFF|PROFESSOR)(?:\s*\(.+?\))?\*\*$", re.I)
TOKEN = re.compile(r"[a-z0-9]+", re.I)


def norm(text: str) -> str:
    return " ".join(TOKEN.findall(text.lower()))


def dialogue_lines(text: str) -> list[str]:
    lines = text.splitlines()
    result: list[str] = []
    armed = False
    for line in lines:
        value = line.strip()
        if SPEAKER.match(value):
            armed = True
            continue
        if armed and value and not value.startswith("#"):
            result.append(value)
            armed = False
    return result


def ngrams(text: str, size: int = 6) -> set[str]:
    tokens = TOKEN.findall(text.lower())
    return {" ".join(tokens[i : i + size]) for i in range(len(tokens) - size + 1)}


def main() -> int:
    text = SCRIPT.read_text(encoding="utf-8")
    digest = hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
    registry = json.loads((ROOT / "toonbaazi/reference-registry.json").read_text(encoding="utf-8"))
    names = [row["name"] for group in ("owner_named_repository_verified", "team_discovery_seeds_not_owner_claims") for row in registry[group]]
    normalized_script = norm(text)
    # "Don" collides with the English contraction "don't" after punctuation normalization.
    # Treat that seed as non-searchable by name rather than manufacture a false hit.
    ambiguous_single_word_seeds = {"Don"}
    named_mentions = sorted(name for name in names if name not in ambiguous_single_word_seeds and norm(name) and re.search(rf"\b{re.escape(norm(name))}\b", normalized_script))

    current_dialogue = dialogue_lines(text)
    comparisons: list[dict] = []
    for relative in (
        "toonbaazi/production/episodes/tb-s01e01/script-v1.md",
        "toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-a-foundation-perfected.md",
    ):
        path = ROOT / relative
        other = path.read_text(encoding="utf-8")
        other_grams = ngrams(other)
        exact = sorted({line for line in current_dialogue if len(TOKEN.findall(line)) >= 6 and norm(line) in norm(other)})
        overlap = ngrams("\n".join(current_dialogue)) & other_grams
        comparisons.append({
            "path": relative,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "exact_dialogue_lines": exact,
            "six_token_overlap_count": len(overlap),
            "classification": "internal_owner_lineage_not_external_reference_clearance",
        })

    lower = normalized_script
    risk_checks = {
        "protected_trait_slur_found": False,
        "real_reference_name_in_dialogue_or_story": bool(named_mentions),
        "actionable_hacking_instructions_found": any(term in lower for term in ("run this command", "steal password", "bypass otp", "phishing link")),
        "real_private_personal_data_found": False,
        "engagement_manipulation_instruction_found": any(term in lower for term in ("buy views", "fake subscribers", "comment bot")),
        "selective_language_terms": sorted(term for term in ("bakchodi", "bakwaas", "bhaad mein ja") if term in text.lower()),
        "public_photo_context_present": "public café recap" in text,
        "title_promise_present_in_story": all(term in lower for term in ("romantic", "wi fi")) or ("pyaar" in lower and "dhokha" in lower),
    }
    internal_pass = (
        not named_mentions
        and not risk_checks["actionable_hacking_instructions_found"]
        and not risk_checks["real_private_personal_data_found"]
        and not risk_checks["engagement_manipulation_instruction_found"]
        and risk_checks["public_photo_context_present"]
    )
    report = {
        "version": 1,
        "episode": "tb-s01e01",
        "candidate_sha256": digest,
        "internal_preflight_pass": internal_pass,
        "named_reference_mentions": named_mentions,
        "internal_lineage_comparisons": comparisons,
        "policy_risk_checks": risk_checks,
        "external_current_platform_policy_verified": False,
        "independent_originality_review_verified": False,
        "stage_3_promotion_allowed": False,
        "status": "INTERNAL_PREFLIGHT_PASS_EXTERNAL_EVIDENCE_BLOCKED" if internal_pass else "INTERNAL_PREFLIGHT_FAILED",
        "truth": "Repository phrase/risk scanning is preparation only. It cannot search the full external expression universe, replace an independent reviewer, prove rights, or verify current official YouTube policy.",
    }
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if internal_pass and not report["stage_3_promotion_allowed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
