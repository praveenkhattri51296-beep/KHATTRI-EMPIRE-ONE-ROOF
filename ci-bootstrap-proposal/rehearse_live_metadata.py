"""Read-only rehearsal of the NOT-DEPLOYED PR #73 metadata proposal.

Copies only the four proposal files into an isolated temporary fixture, applies
its draft there, and uses gh to fetch live PR/tree metadata. Neither candidate
instruction contents nor protected blobs are fetched from GitHub. This cannot
replace trusted-base deployment, independent content review, or live CI. The
real trusted verifier is expected to reject the instruction paths.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
from fixture_safety import verify_base_files  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = 'praveenkhattri51296-beep/youtube-uploader'
BRANCH = 'arena/4d8f4850-youtube-uploader'
BASE = 'e881ac15e04655d2e4cf9601bc1e523a503e5cb4'
PATCH = ROOT / 'ci-bootstrap-proposal/PR73-METADATA-ONLY-OWNER-RECONCILED-DRAFT.patch'
PATCH_SHA256 = 'cdbe3ff0cefa04b598b300e062b67edd855f5582acc405aa4681bbdb49a1aaf3'
OLD_BLOB = 'ab23e6e19a3113708d4e69280e0c9a023d2e8423'
OLD_BYTES = 41138
PATHS = (
    'scripts/scoped_pr_validation.py',
    '.github/workflows/control-plane.yml',
    'tests/test_scoped_pr_validation.py',
    'docs/scoped-pr-validation.md',
)


def run(args, *, data=None):
    result = subprocess.run(args, cwd=ROOT, input=data, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=45, check=False)
    if result.returncode:
        # Avoid emitting API responses, comment bodies, credentials or signed URLs.
        raise RuntimeError('A local command or metadata request failed')
    return result.stdout


def load(name: str, file: Path):
    spec = importlib.util.spec_from_file_location(name, file)
    if spec is None or spec.loader is None:
        raise RuntimeError('Cannot load fixture verifier')
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def main():
    if hashlib.sha256(PATCH.read_bytes()).hexdigest() != PATCH_SHA256:
        raise RuntimeError('Proposal digest changed; re-review before rehearsing')
    branch = run(['git', 'branch', '--show-current']).decode().strip()
    head = run(['git', 'rev-parse', 'HEAD']).decode().strip()
    if branch != BRANCH:
        raise RuntimeError('Unexpected current branch')
    pr = json.loads(run(['gh', 'api', f'repos/{REPOSITORY}/pulls/73']))
    if (pr['state'] != 'open' or pr['head']['sha'] != head
            or pr['head']['ref'] != BRANCH or pr['base']['sha'] != BASE):
        raise RuntimeError('Live PR identity changed; stop and re-review')
    verify_base_files(ROOT, PATHS)

    def fetch(path, _token, payload=None):
        if path == '/graphql' and type(payload) is dict:
            return json.loads(run(['gh', 'api', 'graphql', '--input', '-'],
                                  data=json.dumps(payload).encode()))
        valid = {f'/repos/{REPOSITORY}/git/trees/{oid}?recursive=1'
                 for oid in (head, BASE)}
        if path not in valid or payload is not None:
            raise RuntimeError('Unexpected metadata request')
        return json.loads(run(['gh', 'api', path.lstrip('/')]))

    scratch = ROOT / '.cache/pr73-ci'
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='live-metadata-fixture-', dir=scratch) as tmp:
        fixture = Path(tmp)
        for rel in PATHS:
            dest = fixture / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, dest)
        result = subprocess.run(['patch', '--batch', '--forward', '-s', '-p1', '-d', tmp],
                                input=PATCH.read_bytes(), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=30, check=False)
        if result.returncode:
            raise RuntimeError('Draft failed to apply in the isolated fixture')
        original = load('original_scoped_rehearsal', ROOT / PATHS[0])
        proposed = load('proposed_scoped_rehearsal', fixture / PATHS[0])

        original_id = original.Identity(73, BRANCH, BASE, head, BASE, 'pull_request_target')
        try:
            original.verify_live(original_id, 'fixture', fetch)
        except original.ScopeError as error:
            if str(error) != 'changed path outside scoped inputs':
                raise RuntimeError('Trusted verifier stopped for a different reason') from None
            print('Live trusted verifier: rejects the two changed instruction paths.')
        else:
            raise RuntimeError('Trusted verifier unexpectedly accepted this scope')

        for event, workflow_sha in (('pull_request_target', BASE), ('pull_request', head)):
            identity = proposed.Identity(73, BRANCH, BASE, head, workflow_sha, event)
            proposed.verify_live(identity, 'fixture', fetch)
            print(f'Local proposal with current metadata: {event} accepted (simulation only).')

        identity = proposed.Identity(73, BRANCH, BASE, head, BASE, 'pull_request_target')
        tree = fetch(f'/repos/{REPOSITORY}/git/trees/{head}?recursive=1', 'fixture')
        running = fetch(f'/repos/{REPOSITORY}/git/trees/{BASE}?recursive=1', 'fixture')
        old = copy.deepcopy(tree)
        changed = 0
        for row in old['tree']:
            if row.get('path') in proposed.METADATA_PATHS:
                row['sha'] = OLD_BLOB
                row['size'] = OLD_BYTES
                changed += 1
        if changed != 2:
            raise RuntimeError('Instruction metadata incomplete')
        try:
            proposed.validate_tree(old, running, identity)
        except proposed.ScopeError as error:
            if str(error) != 'instruction metadata invalid':
                raise RuntimeError('Old pin stopped for a different reason') from None
            print('Local proposal: previous instruction blob rejected.')
        else:
            raise RuntimeError('Old instruction blob unexpectedly accepted')
    print('No trusted controls changed. No owner approval or live CI success is implied.')


if __name__ == '__main__':
    main()
