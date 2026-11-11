"""Evidence-honest Toonbaazi episode exploration and structural preflight.

This module never predicts views and never calls a structural score artistic quality.
"""
from __future__ import annotations

import hashlib
import itertools
import json
from collections import Counter
from pathlib import Path
from typing import Any

DIMENSION_ORDER = ("desire", "mistake", "comedy_engine", "midpoint", "cost", "indian_texture", "ending")


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _signature(recipe: dict[str, dict[str, Any]]) -> str:
    raw = "|".join(recipe[name]["id"] for name in DIMENSION_ORDER)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _tags(item: dict[str, Any]) -> set[str]:
    return set(item.get("tags", []))


def _structural_score(episode: dict[str, Any], recipe: dict[str, dict[str, Any]]) -> tuple[int, dict[str, int]]:
    items = [recipe[name] for name in DIMENSION_ORDER]
    adjacent_links = sum(bool(_tags(a) & _tags(b)) for a, b in zip(items, items[1:]))
    counts = Counter(tag for item in items for tag in _tags(item))
    recurring = sum(1 for value in counts.values() if value >= 2)
    complexity = sum(int(item.get("complexity", 0)) for item in items)
    cast = len(set(episode.get("cast", [])))
    breakdown = {
        "causality": min(18, 9 + adjacent_links),
        "character_agency": min(14, 8 + min(cast, 4) + int(episode.get("lead") != episode.get("payoff_owner"))),
        "tone_coherence": min(14, 7 + recurring),
        "retention_architecture": 12 if len(episode.get("story_beats", [])) >= 10 else 5,
        "originality_preflight": 12,
        "production_feasibility": max(5, 10 - complexity),
        "packaging_alignment": 4 if episode.get("packaging", {}).get("curiosity_gap") else 0,
    }
    # Structural automation is deliberately capped below a perfect/quality score.
    return min(84, sum(breakdown.values())), breakdown


def _red_team(recipe: dict[str, dict[str, Any]], breakdown: dict[str, int]) -> list[str]:
    risks: list[str] = []
    if breakdown["causality"] < 13:
        risks.append("Weak adjacency between desire, mistake, reversal and cost; causality needs a room rewrite.")
    if breakdown["tone_coherence"] < 11:
        risks.append("Genre ingredients may feel stacked rather than unified by one emotional spine.")
    if recipe["indian_texture"]["id"] in {"power_cut_and_generator_timing", "festival_sound_light_interruption"}:
        risks.append("Spectacle texture can become a repeated entry gimmick; prove story causality in the animatic.")
    if recipe["ending"]["id"] == "paid_clue_opens_larger_thread":
        risks.append("Season thread must not weaken the episode's own payoff.")
    risks.append("Humour, acting, visual appeal and audience response remain unmeasured until table read/animatic/analytics.")
    return risks


def generate_battle(root: Path, slug: str, count: int | None = None) -> dict[str, Any]:
    lab = _load(root / "toonbaazi/production/battle-lab.json")
    bank = _load(root / "toonbaazi/episodes.json")
    episode = next((job for job in bank.get("jobs", []) if job.get("slug") == slug), None)
    if episode is None:
        raise ValueError(f"unknown Toonbaazi episode: {slug}")
    limits = lab["count"]
    requested = limits["default"] if count is None else count
    if type(requested) is not int or not limits["minimum"] <= requested <= limits["maximum"]:
        raise ValueError(f"battle count must be {limits['minimum']}..{limits['maximum']}")

    dimensions = lab["dimensions"]
    products = itertools.product(*(dimensions[name] for name in DIMENSION_ORDER))
    seed = hashlib.sha256(slug.encode()).hexdigest()
    ordered = sorted(products, key=lambda combo: hashlib.sha256((seed + "|" + "|".join(x["id"] for x in combo)).encode()).hexdigest())
    candidates: list[dict[str, Any]] = []
    for combo in ordered[:requested]:
        recipe = dict(zip(DIMENSION_ORDER, combo))
        structural, breakdown = _structural_score(episode, recipe)
        candidates.append({
            "candidate_id": _signature(recipe),
            "recipe": {key: value["id"] for key, value in recipe.items()},
            "structural_preflight": structural,
            "breakdown": breakdown,
            "hard_gates": {gate: "requires_evidence" for gate in lab["hard_gates"]},
            "red_team": _red_team(recipe, breakdown),
            "predicted_views": None,
            "artistic_quality_score": None,
        })
    candidates.sort(key=lambda c: (-c["structural_preflight"], c["candidate_id"]))

    # Shortlist for breadth, not merely highest near-duplicate arithmetic score.
    shortlist: list[dict[str, Any]] = []
    midpoint_counts: Counter[str] = Counter()
    ending_counts: Counter[str] = Counter()
    for candidate in candidates:
        midpoint = candidate["recipe"]["midpoint"]
        ending = candidate["recipe"]["ending"]
        if midpoint_counts[midpoint] >= 2 or ending_counts[ending] >= 2:
            continue
        shortlist.append(candidate)
        midpoint_counts[midpoint] += 1
        ending_counts[ending] += 1
        if len(shortlist) == 10:
            break

    return {
        "version": 1,
        "episode": slug,
        "premise": episode.get("premise"),
        "generated": len(candidates),
        "score_semantics": lab["score"],
        "disclaimer": "Structural exploration only. No views, virality, humour, performance or artistic quality are predicted.",
        "shortlist": shortlist,
        "candidate_digest": hashlib.sha256(json.dumps(candidates, sort_keys=True).encode()).hexdigest(),
        "next_required_evidence": lab["human_evidence_required"],
    }


def validate_battle(result: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not 100 <= result.get("generated", 0) <= 200:
        errors.append("battle must explore 100..200 candidates")
    if len(result.get("shortlist", [])) > 10:
        errors.append("shortlist exceeds 10")
    ids = [x.get("candidate_id") for x in result.get("shortlist", [])]
    if len(ids) != len(set(ids)):
        errors.append("duplicate shortlist candidate")
    for candidate in result.get("shortlist", []):
        if candidate.get("structural_preflight", 999) > 84:
            errors.append("automated structural score exceeded evidence cap")
        if candidate.get("predicted_views") is not None:
            errors.append("views must not be predicted without an observed model")
        if candidate.get("artistic_quality_score") is not None:
            errors.append("automation must not self-award artistic quality")
    return errors
