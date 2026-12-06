"""Evidence-honest Toonbaazi episode exploration and structural preflight.

This module never predicts views and never calls a structural score artistic quality.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

DIMENSION_ORDER = ("desire", "mistake", "comedy_engine", "midpoint", "cost", "indian_texture", "ending")
MAX_COMBINATIONS = 300_000


def _load(path: Path) -> dict[str, Any]:
    # Keep source interpretation aligned with the independent verifier while
    # reusing the existing bounded, no-follow evidence reader and strict parser.
    from scripts.v1_release_evidence import _object, _read
    # JSON creative-source inputs are small documents; keep a tight local cap
    # instead of inheriting the (larger) evidence-tree file cap.
    raw, _ = _read(path.absolute(), 2_000_000)
    return _object(raw)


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
    complexity = sum(item.get("complexity", 0) for item in items)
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
    jobs = bank.get('jobs') if isinstance(bank, dict) else None
    if not isinstance(jobs, list) or any(not isinstance(job, dict) for job in jobs):
        raise ValueError('invalid creative episode bank')
    episodes = [job for job in jobs if job.get('slug') == slug]
    if not episodes:
        raise ValueError(f"unknown Toonbaazi episode: {slug}")
    if len(episodes) != 1:
        raise ValueError('ambiguous creative episode selection')
    episode = episodes[0]
    # Runtime import avoids the canon module's existing creative-engine import
    # cycle while keeping delivery/cast/identity rules in one validator.
    from .toonbaazi import validate_episode
    if validate_episode(episode):
        raise ValueError('invalid creative episode contract')
    limits = lab.get("count")
    if (not isinstance(limits, dict)
            or any(type(limits.get(key)) is not int for key in ('minimum', 'default', 'maximum'))
            or not 100 <= limits['minimum'] <= limits['default'] <= limits['maximum'] <= 200):
        raise ValueError('invalid battle count limits: expected integer range within 100..200')
    requested = limits["default"] if count is None else count
    if type(requested) is not int or not limits["minimum"] <= requested <= limits["maximum"]:
        raise ValueError(f"battle count must be {limits['minimum']}..{limits['maximum']}")

    gates = lab.get('hard_gates')
    if (not isinstance(gates, list) or not gates or len(gates) > 100
            or not all(isinstance(gate, str) and bool(gate.strip()) and len(gate) <= 128 for gate in gates)
            or len(gates) != len(set(gates))):
        raise ValueError('invalid creative hard-gate list')
    dimensions = lab["dimensions"]
    if not isinstance(dimensions, dict):
        raise ValueError('invalid creative dimensions')
    for name in DIMENSION_ORDER:
        options = dimensions.get(name)
        if not isinstance(options, list) or not 1 <= len(options) <= 16:
            raise ValueError('invalid creative dimension options')
        for item in options:
            if (not isinstance(item, dict) or not isinstance(item.get('id'), str)
                    or not 0 < len(item['id']) <= 128 or '|' in item['id']
                    or type(item.get('complexity', 0)) is not int or item.get('complexity', 0) < 0
                    or not isinstance(item.get('tags', []), list) or len(item.get('tags', [])) > 64
                    or not all(isinstance(tag, str) and len(tag) <= 128 for tag in item.get('tags', []))):
                raise ValueError('invalid creative option')
        if len({item['id'] for item in options}) != len(options):
            raise ValueError('duplicate creative option identity')
    combinations = math.prod(len(dimensions[name]) for name in DIMENSION_ORDER)
    if combinations > MAX_COMBINATIONS:
        raise ValueError('creative product limit exceeded')
    if combinations < requested:
        raise ValueError('creative product cannot satisfy requested battle count')
    # The copied label must describe the same evidence-limited arithmetic as
    # the scorer; a recipe edit cannot promote it to artistic/quality evidence.
    score_semantics = lab.get('score')
    if (not isinstance(score_semantics, dict)
            or score_semantics.get('name') != 'structural_preflight'
            or type(score_semantics.get('maximum_before_human_evidence')) is not int
            or score_semantics['maximum_before_human_evidence'] != 84
            or score_semantics.get('perfect_score_allowed') is not False):
        raise ValueError('invalid creative score semantics')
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
            "hard_gates": {gate: "requires_evidence" for gate in gates},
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
    if not isinstance(result, dict):
        return ['battle object required']
    generated = result.get('generated')
    if type(generated) is not int or not 100 <= generated <= 200:
        errors.append("battle must explore 100..200 candidates")
    shortlist = result.get('shortlist')
    if not isinstance(shortlist, list):
        return errors + ['shortlist must be a list']
    if not shortlist:
        return errors + ['shortlist is empty']
    if len(shortlist) > 10:
        return errors + ['shortlist exceeds 10']
    ids = set()
    for candidate in shortlist:
        if not isinstance(candidate, dict):
            errors.append('invalid shortlist candidate')
            continue
        identity = candidate.get('candidate_id')
        if not isinstance(identity, str) or not 0 < len(identity) <= 128:
            errors.append('invalid shortlist identity')
        elif identity in ids:
            errors.append('duplicate shortlist candidate')
        else:
            ids.add(identity)
        score = candidate.get('structural_preflight')
        if type(score) not in (int, float) or not 0 <= score <= 84:
            errors.append("automated structural score exceeded evidence cap")
        if candidate.get("predicted_views") is not None:
            errors.append("views must not be predicted without an observed model")
        if candidate.get("artistic_quality_score") is not None:
            errors.append("automation must not self-award artistic quality")
    return errors
