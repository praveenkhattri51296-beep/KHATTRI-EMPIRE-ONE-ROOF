#!/usr/bin/env python3
"""Scan the exact job-controlled upload files; never print candidate material.

GitHub-managed automatic logs are outside this gate. The detector is heuristic,
not a proof of secret absence. Upload must consume only the staged directory.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

try:
    from scripts import ci_digest_evidence
except ModuleNotFoundError:
    import ci_digest_evidence

ROOT = Path(__file__).resolve().parents[1]
MAX_FILE = 2_000_000
MAX_TOTAL = 12_000_000
MAX_FILES = 256
MAX_EVIDENCE_BYTES = 12_000_000
MAX_EVIDENCE_READS = 1024
FIXED = ('config/retention-policy.json', 'state/rights-manifest.json', 'state/toonbaazi-development.json')
CONTINUITY = ('state/agent-resume-ledger.json', 'config/canon-continuity-registry.json',
              'config/ch1-subline-canon.json', 'state/tracked-archive-provenance-2026-11-13.json')
DIGEST_EVIDENCE = {
    ('reports/design-brief-preflight.json', ('source_sha256',)): 'toonbaazi/production/episodes/tb-s01e01/p0-asset-design-briefs-v1.json',
    ('reports/ep01-active-preflight.json', ('active_script_sha256',)): 'toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md',
    ('reports/rights-clearance-gate.json', ('candidate_sha256',)): 'toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md',
    ('reports/creative-lineage-preflight.json', ('active_candidate_sha256',)): 'toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md',
    ('reports/ep01-stage3-preflight.json', ('candidate_sha256',)): 'toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md',
    ('reports/safe-improvement-queue.json', ('config_sha256',)): 'config/safe-improvement-queue.json',
}
LINEAGE_EVIDENCE = {
    0: 'toonbaazi/production/episodes/tb-s01e01/script-v1.md',
    1: 'toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-a-foundation-perfected.md',
}
COMMIT_FIELDS = {('reports/disaster-recovery-gate.json', ('source_commit',)),
                 ('reports/disaster-recovery-gate.json', ('current_head',)),
                 ('status-proof-manifest.json', ('commit',))}
BACKUP_EVIDENCE = frozenset((*FIXED, *CONTINUITY, *DIGEST_EVIDENCE.values(), *LINEAGE_EVIDENCE.values()))
BACKUP_EVIDENCE_LIST = 'config/ci-backup-evidence-paths.json'
# Domain-separated commitment to the reviewed source-path inventory, not a file digest candidate.
BACKUP_EVIDENCE_LIST_COMMITMENT = '50530f2aeeb0d0bca574b74c34b0a2741e883a00a0808a258932aa0617263257'
RESTRICTED_EVIDENCE = re.compile(
    r'(finance|financial|trading|money|bank|tax|jarvis|personal|vault|credentials|tokens|oauth|password|private|__pycache__|\.zip$|\.log$)',
    re.IGNORECASE,
)
# The owner authorized an in-memory rehash of this tracked code module only.
# It does not authorize reading any vault data or another vault-named path.
EXACT_OWNER_AUTHORIZED_CODE_REHASH = 'autopilot/secret_vault.py'


def restricted_evidence(path: str) -> bool:
    return bool(RESTRICTED_EVIDENCE.search(path)) and path != EXACT_OWNER_AUTHORIZED_CODE_REHASH
CLASSIFIABLE_FILES = {logical for logical, _ in DIGEST_EVIDENCE} | {
    logical for logical, _ in COMMIT_FIELDS
} | {'reports/hygiene-gate.json', 'reports/backup-manifest.json', 'reports/latest.json'}
# Fingerprints of action commit identifiers independently checked against each
# action repository's GitHub commit metadata. Not a detector-wide allowlist.
ACTION_PIN_FINGERPRINTS = {
    'actions/checkout': '7b92dfb0a41ae84b79dafe0925806c266871ceef70145c35b95f65591f617393',
    'actions/setup-python': 'c5039c8e72ac52d98b249bfc3e855930620800f1f04cfb14256aa263e7dcb6f9',
    'actions/upload-artifact': '65825d60038dc7d4b712b527e3fe6d7a48df2ed35acd3bb34e3f78382ead2600',
}
JSON_HEX_LINE = re.compile(r'\s*"([A-Za-z0-9_]+)"\s*:\s*"([0-9a-f]+)"\s*,?\s*')
REVIEWED_PLUGINS = frozenset({
    'AWSKeyDetector', 'ArtifactoryDetector', 'AzureStorageKeyDetector', 'Base64HighEntropyString',
    'BasicAuthDetector', 'CloudantDetector', 'DiscordBotTokenDetector', 'GitHubTokenDetector',
    'GitLabTokenDetector', 'HexHighEntropyString', 'IPPublicDetector', 'IbmCloudIamDetector',
    'IbmCosHmacDetector', 'JwtTokenDetector', 'KeywordDetector', 'MailchimpDetector', 'NpmDetector',
    'OpenAIDetector', 'PrivateKeyDetector', 'PypiTokenDetector', 'SendGridDetector', 'SlackDetector',
    'SoftlayerDetector', 'SquareOAuthDetector', 'StripeDetector', 'TelegramBotTokenDetector',
    'TwilioKeyDetector',
})


def unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError('duplicate key')
        out[key] = value
    return out


def json_hex_line_key(line) -> str | None:
    match = JSON_HEX_LINE.fullmatch(line) if isinstance(line, str) else None
    return match.group(1) + ':' + match.group(2) if match else None


def scalar_hex_lines(value, path=()):
    """Yield normalized hex object-field lines and their exact JSON paths."""
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = path + (key,)
            if isinstance(child, (dict, list)):
                yield from scalar_hex_lines(child, child_path)
                continue
            normalized = json_hex_line_key(json.dumps(key) + ':' + json.dumps(child))
            if normalized is not None:
                yield normalized, child_path
    elif isinstance(value, list):
        for index, child in enumerate(value):
            child_path = path + (index,)
            if isinstance(child, (dict, list)):
                yield from scalar_hex_lines(child, child_path)


def candidate_json_path(lines, line_number, report):
    """Bind a candidate line to one parsed path in a canonical pretty JSON document.

    Canonical formatting ensures every scalar object field occupies its own line.
    Otherwise an earlier inline duplicate could be mistaken for the detected line.
    Unrecognized formatting is intentionally unclassifiable, not ignored.
    """
    if type(line_number) is not int or not 1 <= line_number <= len(lines):
        return None
    text = '\n'.join(lines)
    if text not in (json.dumps(report, indent=2), json.dumps(report, indent=2, ensure_ascii=False)):
        return None
    normalized = json_hex_line_key(lines[line_number - 1])
    if normalized is None:
        return None
    occurrence = sum(json_hex_line_key(line) == normalized for line in lines[:line_number - 1])
    matches = [path for key, path in scalar_hex_lines(report) if key == normalized]
    return matches[occurrence] if occurrence < len(matches) else None


def read_regular(root: Path, relative: str) -> bytes:
    if (not relative or relative.startswith('/') or any(p in ('', '.', '..') for p in relative.split('/'))
            or not re.fullmatch(r'[A-Za-z0-9_./-]+', relative)):
        raise ValueError('unsafe path')
    root = Path(os.path.abspath(root))
    if any(p.is_symlink() for p in (root, *root.parents)):
        raise ValueError('unsafe root')
    descriptors = []
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        descriptors.append(fd)
        parts = relative.split('/')
        for part in parts[:-1]:
            fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            descriptors.append(fd)
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        descriptors.append(fd)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > MAX_FILE:
            raise ValueError('unsafe file')
        data = bytearray()
        while len(data) <= MAX_FILE:
            chunk = os.read(fd, min(65536, MAX_FILE + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
        if len(data) > MAX_FILE:
            raise ValueError('oversized file')
        return bytes(data)
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def reviewed_backup_evidence(root: Path, reader=None) -> frozenset[str]:
    """Load the separately reviewed, exact job-source inventory; never infer it from a report."""
    reader = reader or read_regular
    data = reader(root, BACKUP_EVIDENCE_LIST)
    commitment = hashlib.sha256(b'ci-backup-evidence-paths/v1\0' + data).hexdigest()
    if commitment != BACKUP_EVIDENCE_LIST_COMMITMENT:
        raise ValueError('unreviewed evidence inventory')
    obj = json.loads(data, object_pairs_hook=unique)
    if (not isinstance(obj, dict) or set(obj) != {'version', 'scope', 'paths'}
            or obj['version'] != 1 or obj['scope'] != 'exact-job-controlled-sources-for-digest-rehash-only'):
        raise ValueError('invalid evidence inventory')
    paths = obj['paths']
    if not isinstance(paths, list) or not 0 < len(paths) <= MAX_FILES or not all(isinstance(p, str) for p in paths):
        raise ValueError('invalid evidence inventory paths')
    if paths != sorted(set(paths)) or BACKUP_EVIDENCE_LIST not in paths:
        raise ValueError('ambiguous evidence inventory')
    for path in paths:
        if (not re.fullmatch(r'[A-Za-z0-9_./-]+', path)
                or any(part in ('', '.', '..') for part in path.split('/'))
                or restricted_evidence(path)
                or not (path.startswith(('autopilot/', 'config/', 'policy/', 'toonbaazi/'))
                        or path == 'state/publish-queue.json')):
            raise ValueError('restricted evidence path')
    return frozenset(paths)


def inputs(root: Path, temp: Path) -> dict[str, bytes]:
    report_dir = root / 'reports'
    if report_dir.is_symlink() or not report_dir.is_dir():
        raise ValueError('unsafe reports')
    reports = sorted('reports/' + p.name for p in report_dir.glob('*.json'))
    if not reports or len(reports) + len(FIXED) + 2 > MAX_FILES:
        raise ValueError('report count')
    files = {p: read_regular(root, p) for p in (*reports, *FIXED)}
    for p in ('unit-tests.log', 'status-proof-manifest.json'):
        files[p] = read_regular(temp, p)
    if sum(map(len, files.values())) > MAX_TOTAL:
        raise ValueError('aggregate limit')
    return files


def verified_manifest_hashes(files: dict[str, bytes], root: Path) -> set[str]:
    manifest = json.loads(files['status-proof-manifest.json'], object_pairs_hook=unique)
    if not isinstance(manifest, dict) or manifest.get('ok') is not True:
        raise ValueError('bad manifest')
    result = set()
    for field, allowed in (('files', set(files) - {'unit-tests.log', 'status-proof-manifest.json'}),
                           ('continuity_input_digests', set(CONTINUITY))):
        entries = manifest.get(field)
        if not isinstance(entries, list) or len(entries) != len(allowed):
            raise ValueError('manifest inventory mismatch')
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != {'path', 'bytes', 'sha256'}:
                raise ValueError('manifest entry')
            path = entry['path']
            if not isinstance(path, str) or path not in allowed or path in seen:
                raise ValueError('manifest path')
            seen.add(path)
            data = files[path] if field == 'files' else read_regular(root, path)
            digest = hashlib.sha256(data).hexdigest()
            if type(entry['bytes']) is not int or entry['bytes'] != len(data) or entry['sha256'] != digest:
                raise ValueError('manifest digest mismatch')
            result.add(digest)
    return result


def is_commit(root: Path, value: str) -> bool:
    if not re.fullmatch(r'[0-9a-f]{40}', value):
        return False
    run = subprocess.run(['git', 'cat-file', '--batch-check=%(objecttype)'], input=value + '\n',
                         cwd=root, text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
    return run.returncode == 0 and run.stdout.strip() == 'commit'


def is_reviewed_action_pin(root: Path, report: dict, path: tuple, value: str, reader=None) -> bool:
    """Classify only an exact reviewed action-pin field, never any commit value."""
    reader = reader or read_regular
    if (len(path) != 4 or path[:2] != ('evidence', 'github_action_pins')
            or path[3] != 'commit' or not isinstance(path[2], str)
            or not re.fullmatch(r'[0-9a-f]{40}', value)):
        return False
    action = path[2]
    fingerprint = ACTION_PIN_FINGERPRINTS.get(action)
    if fingerprint is None or hashlib.sha256(value.encode('utf-8')).hexdigest() != fingerprint:
        return False
    evidence = report.get('evidence')
    pins = evidence.get('github_action_pins') if isinstance(evidence, dict) else None
    entry = pins.get(action) if isinstance(pins, dict) else None
    if not isinstance(entry, dict) or entry.get('commit') != value:
        return False
    workflow = reader(root, '.github/workflows/control-plane.yml').decode('utf-8')
    pin = re.escape(action + '@' + value)
    return re.search(r'(?m)^\s*(?:-\s*)?uses:\s*' + pin + r'\s*$', workflow) is not None


def classify(root: Path, logical: str, lines: list[str], candidate, manifest_hashes: set[str],
             evidence_reader=None) -> bool:
    evidence_reader = evidence_reader or read_regular
    if (logical not in CLASSIFIABLE_FILES or candidate.type != 'Hex High Entropy String'
            or type(candidate.line_number) is not int or not 1 <= candidate.line_number <= len(lines)):
        return False
    # Only exact standalone fields at independently reviewed parsed JSON paths qualify.
    match = JSON_HEX_LINE.fullmatch(lines[candidate.line_number - 1])
    if not match or match.group(2) != candidate.secret_value:
        return False
    value = match.group(2)
    try:
        report = json.loads('\n'.join(lines), object_pairs_hook=unique)
        path = candidate_json_path(lines, candidate.line_number, report)
        if not isinstance(report, dict) or path is None:
            return False
        if logical == 'reports/hygiene-gate.json':
            return is_reviewed_action_pin(root, report, path, value, evidence_reader)
        if logical == 'reports/latest.json':
            return ci_digest_evidence.classify_agent_field(root, report, path, value,
                                                            reviewed_backup_evidence(root, evidence_reader), evidence_reader)
        if (logical, path) in COMMIT_FIELDS:
            return is_commit(root, value)
        if (logical == 'status-proof-manifest.json' and len(path) == 3
                and path[0] in ('files', 'continuity_input_digests')
                and type(path[1]) is int and path[2] == 'sha256'):
            return value in manifest_hashes
        if (logical == 'reports/backup-manifest.json' and len(path) == 3
                and path[0] == 'files' and type(path[1]) is int and path[2] == 'sha256'):
            rows = report.get('files')
            if not isinstance(rows, list) or path[1] >= len(rows) or not isinstance(rows[path[1]], dict):
                return False
            row = rows[path[1]]
            evidence = row.get('path')
            if (set(row) != {'path', 'bytes', 'sha256'} or not isinstance(evidence, str)
                    or restricted_evidence(evidence) or type(row.get('bytes')) is not int
                    or row.get('sha256') != value):
                return False
            if evidence not in BACKUP_EVIDENCE and evidence not in reviewed_backup_evidence(root, evidence_reader):
                return False
            data = evidence_reader(root, evidence)
            return row['bytes'] == len(data) and value == hashlib.sha256(data).hexdigest()
        if (logical == 'reports/ep01-stage3-preflight.json' and len(path) == 3
                and path[0] == 'internal_lineage_comparisons'
                and type(path[1]) is int and path[2] == 'sha256'):
            evidence = LINEAGE_EVIDENCE.get(path[1])
            rows = report.get('internal_lineage_comparisons')
            if (evidence is None or not isinstance(rows, list) or path[1] >= len(rows)
                    or not isinstance(rows[path[1]], dict) or rows[path[1]].get('path') != evidence):
                return False
            return len(value) == 64 and value == hashlib.sha256(evidence_reader(root, evidence)).hexdigest()
        evidence = DIGEST_EVIDENCE.get((logical, path))
        if evidence is not None:
            return len(value) == 64 and value == hashlib.sha256(evidence_reader(root, evidence)).hexdigest()
    except (KeyError, OSError, TypeError, UnicodeDecodeError, ValueError):
        return False
    return False


class EvidenceBudgetExceeded(Exception):
    pass


def run(root: Path, temp: Path, detector) -> dict:
    result = {'pass': False, 'files': [], 'candidate_count': 0, 'classified_count': 0,
              'unclassified_count': 0, 'checks': [],
              'automatic_logs': 'NOT_VERIFIED_PLATFORM_MANAGED'}
    evidence_bytes = evidence_reads = 0
    inventory_bytes = None
    def bounded_evidence(source_root, path):
        nonlocal evidence_bytes, evidence_reads, inventory_bytes
        if source_root != root:
            raise EvidenceBudgetExceeded('unexpected evidence root')
        if path == BACKUP_EVIDENCE_LIST and inventory_bytes is not None:
            return inventory_bytes
        evidence_reads += 1
        if evidence_reads > MAX_EVIDENCE_READS:
            raise EvidenceBudgetExceeded('evidence read limit exceeded')
        data = read_regular(source_root, path)
        evidence_bytes += len(data)
        if evidence_bytes > MAX_EVIDENCE_BYTES:
            raise EvidenceBudgetExceeded('evidence byte limit exceeded')
        if path == BACKUP_EVIDENCE_LIST:
            inventory_bytes = data
        return data
    try:
        # The canary also proves that an inline allowlist marker cannot silence the scanner.
        control = 'AK' + 'IA' + '0123456789ABCDEF'
        fixture = 'fixture = "' + control + '"  # pragma: allowlist secret'
        controls = list(detector([(1, fixture)], 'control.txt'))
        if not any(c.type == 'AWS Access Key' and c.line_number == 1 and c.secret_value == control
                   for c in controls):
            raise ValueError('detector positive control failed')
        result['checks'].append('POSITIVE_CONTROL_NO_INLINE_ALLOWLIST')
        files = inputs(root, temp)
        result['checks'].append('BOUNDED_EXACT_INPUTS')
        manifest_hashes = verified_manifest_hashes(files, root)
        result['checks'].append('MANIFEST_BINDING')
        for logical, data in sorted(files.items()):
            text = data.decode('utf-8')
            lines = text.splitlines()
            findings = list(detector(list(enumerate(lines, 1)), logical))
            result['candidate_count'] += len(findings)
            for finding in findings:
                if classify(root, logical, lines, finding, manifest_hashes, bounded_evidence):
                    result['classified_count'] += 1
                else:
                    result['unclassified_count'] += 1
            # Domain-separated commitments avoid repeating a raw candidate digest
            # from the manifest in the publicly visible step summary.
            result['files'].append({
                'path_commitment_sha256': hashlib.sha256(b'ci-scan/path/v1\0' + logical.encode()).hexdigest(),
                'content_commitment_sha256': hashlib.sha256(b'ci-scan/content/v1\0' + data).hexdigest(),
                'bytes': len(data),
            })
        result['checks'].extend(['OFFLINE_DETECTOR', 'NARROW_INDEPENDENT_EVIDENCE', 'BOUNDED_EVIDENCE_READS'])
        if result['unclassified_count']:
            return result
        stage = temp / 'scanned-status'
        stage.mkdir(mode=0o700)  # must not exist: no overwrite or stale entries
        for logical, data in sorted(files.items()):
            target = stage / logical
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as output:
                output.write(data)
        result['checks'].append('STAGED_UPLOAD')
        result['pass'] = True
    except Exception:
        # No exception text, filename, line, detector value, or raw output is disclosed.
        result['pass'] = False
    return result


def main() -> int:
    result = {'pass': False, 'files': [], 'candidate_count': 0, 'classified_count': 0,
              'unclassified_count': 0, 'checks': [],
              'automatic_logs': 'NOT_VERIFIED_PLATFORM_MANAGED'}
    if os.environ.get('SCANNER_INSTALL_STEP_OUTCOME') != 'success':
        result['checks'].append('SCANNER_INSTALL_NOT_SUCCESS')
    if os.environ.get('MANIFEST_STEP_OUTCOME') != 'success':
        result['checks'].append('MANIFEST_STEP_NOT_SUCCESS')
    if not result['checks']:
        try:
            from importlib.metadata import version
            from detect_secrets.settings import default_settings
            from detect_secrets.core.scan import _process_line_based_plugins, get_plugins
            if version('detect-secrets') != '1.5.0':
                raise ValueError('unreviewed detector version')
            with default_settings() as settings:
                plugins = list(get_plugins())
                if len(plugins) != len(REVIEWED_PLUGINS) or {type(p).__name__ for p in plugins} != REVIEWED_PLUGINS:
                    raise ValueError('unreviewed or incomplete plugin set')
                # Do not let file-supplied pragmas or global ID/UUID exclusions hide findings.
                # The API performs offline line analysis; it never invokes remote verification.
                disabled = {
                    'detect_secrets.filters.common.is_ignored_due_to_verification_policies',
                    'detect_secrets.filters.allowlist.is_line_allowlisted',
                    'detect_secrets.filters.heuristic.is_likely_id_string',
                    'detect_secrets.filters.heuristic.is_potential_uuid',
                }
                settings.disable_filters(*sorted(disabled))
                if disabled & {row['path'] for row in settings.json()['filters_used']}:
                    raise ValueError('required filter configuration unavailable')
                result = run(ROOT, Path(os.environ['RUNNER_TEMP']), _process_line_based_plugins)
                result['checks'].insert(0, 'REVIEWED_PLUGIN_SET')
        except Exception:
            result['checks'].append('SCANNER_UNAVAILABLE_OR_ERROR')
    # This redacted JSON is the entire attestation: no candidate values or raw paths.
    text = json.dumps(result, sort_keys=True, separators=(',', ':'))
    try:
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as summary:
            summary.write('### Job-controlled artifact scan\n\n```json\n' + text + '\n```\n')
    except (OSError, KeyError):
        return 1
    return 0 if result['pass'] else 1


if __name__ == '__main__':
    sys.exit(main())
