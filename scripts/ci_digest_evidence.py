#!/usr/bin/env python3
"""Independent, bounded derivations for exact job-controlled agent-report digests.

Only the explicitly reviewed source paths supplied by the caller may be read.
No network, archive, Git-history or private-vault access is performed here.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import os
import stat
from collections import Counter
from pathlib import Path

EPISODE_PREFIX = 'toonbaazi/production/episodes/tb-s01e01/'
CREATIVE_LAB = 'toonbaazi/production/battle-lab.json'
EPISODES = 'toonbaazi/episodes.json'
CREATIVE_DIMENSIONS = ('desire', 'mistake', 'comedy_engine', 'midpoint', 'cost', 'indian_texture', 'ending')
MAX_TREE_BYTES = 12_000_000
MAX_TREE_FILES = 256
MAX_COMBINATIONS = 300_000

# The exact JSON sources used by the current job's canon digest. This is not
# permission to discover or read additional files under any of these directories.
CANON_INPUTS = {
    'dna': 'toonbaazi/series-canon.json',
    'bank': EPISODES,
    'manifest': 'toonbaazi/dna/drive-source-manifest.json',
    'characters': 'toonbaazi/characters.json',
    'continuity': 'toonbaazi/production/continuity-ledger.json',
    'pipeline': 'toonbaazi/production/pipeline.json',
    'constitution': 'toonbaazi/creative-constitution.json',
    'agents': 'toonbaazi/creative-agents.json',
    'references': 'toonbaazi/reference-lessons.json',
    'lab': CREATIVE_LAB,
    'visual': 'toonbaazi/production/visual-bible.json',
    'voice': 'toonbaazi/production/voice-bible.json',
    'learning': 'toonbaazi/production/learning-loop.json',
    'policy': 'toonbaazi/production/policy-matrix.json',
    'brand': 'toonbaazi/brand.json',
    'room': 'toonbaazi/development/tb-s01e01-room-status.json',
    'ep01_battle': 'toonbaazi/development/tb-s01e01-battle.json',
    'completeness': 'toonbaazi/production/completeness-matrix.json',
    'audio': 'toonbaazi/production/audio-bible.json',
    'localization': 'toonbaazi/production/localization-accessibility.json',
    'owner_lock': 'toonbaazi/owner-creative-lock.json',
    'reality_board': 'toonbaazi/production/reality-check-board.json',
    'evaluation': 'toonbaazi/production/evaluation-system.json',
    'review_protocol': 'toonbaazi/production/adversarial-review-protocol.json',
    'language_bible': 'toonbaazi/production/language-bible.json',
    'anticipation': 'toonbaazi/production/anticipation-bible.json',
    'team_accountability': 'toonbaazi/production/team-accountability-system.json',
    'reference_ledger': 'toonbaazi/production/reference-intake-ledger.json',
    'governance_audit': 'toonbaazi/production/reality-board-structure-audit.json',
    'reference_discovery': 'toonbaazi/production/reference-discovery-policy.json',
    'executive_orchestration': 'toonbaazi/production/executive-orchestration-charter.json',
}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON member')
        result[key] = value
    return result


def load_json(root: Path, path: str, allowed: frozenset[str], read_regular):
    if path not in allowed:
        raise ValueError('source is not reviewed')
    def reject(_value):
        raise ValueError('non-finite JSON evidence')

    def finite(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError('non-finite JSON evidence')
        return number

    return json.loads(read_regular(root, path), object_pairs_hook=unique,
                      parse_constant=reject, parse_float=finite)


def episode_tree_digest(root: Path, allowed: frozenset[str], read_regular) -> str:
    """Recompute the job's tree algorithm over a reviewed, exact file inventory."""
    expected = {p for p in allowed if p.startswith(EPISODE_PREFIX)}
    if not expected or len(expected) > MAX_TREE_FILES:
        raise ValueError('invalid episode inventory')
    base = root / EPISODE_PREFIX.rstrip('/')
    if any(p.is_symlink() for p in (base, *base.parents)) or not base.is_dir():
        raise ValueError('unsafe episode directory')
    allowed_dirs = {EPISODE_PREFIX.rstrip('/')}
    for path in expected:
        parent = Path(path).parent
        while parent.as_posix().startswith(EPISODE_PREFIX):
            allowed_dirs.add(parent.as_posix())
            parent = parent.parent
    seen = set()
    def bad_walk(_error):
        raise ValueError('episode inventory unavailable')
    for directory, dirs, files in os.walk(base, topdown=True, followlinks=False, onerror=bad_walk):
        parent = Path(directory)
        if parent.relative_to(root).as_posix() not in allowed_dirs:
            raise ValueError('unreviewed episode directory')
        for name in dirs:
            child = parent / name
            if child.relative_to(root).as_posix() not in allowed_dirs or child.is_symlink():
                raise ValueError('unreviewed episode directory')
        for name in files:
            child = parent / name
            relative = child.relative_to(root).as_posix()
            if relative not in expected:
                raise ValueError('unreviewed episode file')
            metadata = child.lstat()
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or metadata.st_size > 2_000_000:
                raise ValueError('unsafe episode file')
            seen.add(relative)
    if seen != expected:
        raise ValueError('episode inventory differs from reviewed paths')
    digest = hashlib.sha256()
    total = 0
    for path in sorted(expected):
        data = read_regular(root, path)
        total += len(data)
        if total > MAX_TREE_BYTES:
            raise ValueError('episode input limit exceeded')
        digest.update(path[len(EPISODE_PREFIX):].encode('utf-8'))
        digest.update(b'\0')
        digest.update(data)
        digest.update(b'\0')
    return digest.hexdigest()


def canon_digest(root: Path, allowed: frozenset[str], read_regular) -> str:
    if not set(CANON_INPUTS.values()).issubset(allowed):
        raise ValueError('canon source not reviewed')
    data = {key: load_json(root, path, allowed, read_regular) for key, path in CANON_INPUTS.items()}
    data['ep01_package_digest'] = episode_tree_digest(root, allowed, read_regular)
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def creative_digest(root: Path, allowed: frozenset[str], read_regular) -> str:
    """Independently reproduce only the bounded candidate-list hash, in memory."""
    lab = load_json(root, CREATIVE_LAB, allowed, read_regular)
    bank = load_json(root, EPISODES, allowed, read_regular)
    if not isinstance(lab, dict) or not isinstance(bank, dict) or not isinstance(bank.get('jobs'), list):
        raise ValueError('invalid creative inputs')
    episodes = [item for item in bank['jobs'] if isinstance(item, dict) and item.get('slug') == 'tb-s01e01']
    if len(episodes) != 1:
        raise ValueError('episode selection is ambiguous')
    episode = episodes[0]
    limits, dimensions, gates = lab['count'], lab['dimensions'], lab['hard_gates']
    if (not isinstance(limits, dict) or type(limits.get('minimum')) is not int
            or type(limits.get('maximum')) is not int or not limits['minimum'] <= 200 <= limits['maximum']
            or not isinstance(dimensions, dict) or not isinstance(gates, list) or len(gates) > 100
            or not all(isinstance(g, str) and len(g) <= 128 for g in gates) or len(gates) != len(set(gates))):
        raise ValueError('creative budget or gate list invalid')
    choices = []
    for dimension in CREATIVE_DIMENSIONS:
        options = dimensions.get(dimension)
        if not isinstance(options, list) or not 1 <= len(options) <= 16:
            raise ValueError('creative dimensions invalid')
        for item in options:
            if (not isinstance(item, dict) or not isinstance(item.get('id'), str)
                    or not 0 < len(item['id']) <= 128 or '|' in item['id']
                    or not isinstance(item.get('tags', []), list)
                    or len(item.get('tags', [])) > 64
                    or not all(isinstance(tag, str) and len(tag) <= 128 for tag in item.get('tags', []))
                    or type(item.get('complexity', 0)) is not int or item.get('complexity', 0) < 0):
                raise ValueError('creative option invalid')
        if len({item['id'] for item in options}) != len(options):
            raise ValueError('duplicate creative option identity')
        choices.append(options)
    if math.prod(map(len, choices)) > MAX_COMBINATIONS:
        raise ValueError('creative product limit exceeded')
    seed = hashlib.sha256(b'tb-s01e01').hexdigest()
    ordered = sorted(itertools.product(*choices), key=lambda combo: hashlib.sha256(
        (seed + '|' + '|'.join(item['id'] for item in combo)).encode()).hexdigest())
    candidates = []
    for combo in ordered[:200]:
        recipe = dict(zip(CREATIVE_DIMENSIONS, combo))
        items = list(recipe.values())
        tags = [set(item.get('tags', [])) for item in items]
        adjacent = sum(bool(a & b) for a, b in zip(tags, tags[1:]))
        recurring = sum(1 for count in Counter(tag for group in tags for tag in group).values() if count >= 2)
        complexity = sum(item.get('complexity', 0) for item in items)
        cast = len(set(episode.get('cast', [])))
        breakdown = {
            'causality': min(18, 9 + adjacent),
            'character_agency': min(14, 8 + min(cast, 4) + int(episode.get('lead') != episode.get('payoff_owner'))),
            'tone_coherence': min(14, 7 + recurring),
            'retention_architecture': 12 if len(episode.get('story_beats', [])) >= 10 else 5,
            'originality_preflight': 12,
            'production_feasibility': max(5, 10 - complexity),
            'packaging_alignment': 4 if episode.get('packaging', {}).get('curiosity_gap') else 0,
        }
        risks = []
        if breakdown['causality'] < 13:
            risks.append('Weak adjacency between desire, mistake, reversal and cost; causality needs a room rewrite.')
        if breakdown['tone_coherence'] < 11:
            risks.append('Genre ingredients may feel stacked rather than unified by one emotional spine.')
        if recipe['indian_texture']['id'] in {'power_cut_and_generator_timing', 'festival_sound_light_interruption'}:
            risks.append('Spectacle texture can become a repeated entry gimmick; prove story causality in the animatic.')
        if recipe['ending']['id'] == 'paid_clue_opens_larger_thread':
            risks.append("Season thread must not weaken the episode's own payoff.")
        risks.append('Humour, acting, visual appeal and audience response remain unmeasured until table read/animatic/analytics.')
        signature = '|'.join(recipe[name]['id'] for name in CREATIVE_DIMENSIONS)
        candidates.append({
            'candidate_id': hashlib.sha256(signature.encode()).hexdigest()[:16],
            'recipe': {key: value['id'] for key, value in recipe.items()},
            'structural_preflight': min(84, sum(breakdown.values())),
            'breakdown': breakdown,
            'hard_gates': {gate: 'requires_evidence' for gate in gates},
            'red_team': risks,
            'predicted_views': None,
            'artistic_quality_score': None,
        })
    candidates.sort(key=lambda item: (-item['structural_preflight'], item['candidate_id']))
    return hashlib.sha256(json.dumps(candidates, sort_keys=True).encode()).hexdigest()


def classify_agent_field(root: Path, report: dict, path: tuple, value: str,
                         allowed: frozenset[str], read_regular) -> bool:
    """Bind each digest to the intended unique agent, field, and recomputed inputs."""
    if (len(path) != 4 or path[0] != 'agents' or type(path[1]) is not int or path[1] < 0
            or path[2] != 'detail' or path[3] not in ('digest', 'ep01_package_digest', 'canon_digest')
            or len(value) != 64):
        return False
    rows = report.get('agents')
    if not isinstance(rows, list) or path[1] >= len(rows) or not isinstance(rows[path[1]], dict):
        return False
    row = rows[path[1]]
    expected_agent = 'creative_room' if path[3] == 'digest' else 'toonbaazi_canon'
    if (row.get('name') != expected_agent or not isinstance(row.get('detail'), dict)
            or row['detail'].get(path[3]) != value
            or sum(isinstance(item, dict) and item.get('name') == expected_agent for item in rows) != 1):
        return False
    if path[3] == 'digest':
        actual = creative_digest(root, allowed, read_regular)
    elif path[3] == 'ep01_package_digest':
        actual = episode_tree_digest(root, allowed, read_regular)
    else:
        actual = canon_digest(root, allowed, read_regular)
    return actual == value
