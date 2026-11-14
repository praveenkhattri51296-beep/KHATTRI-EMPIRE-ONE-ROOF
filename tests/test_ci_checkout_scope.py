import ast
import json
import os
import re
import unittest
from pathlib import Path

from scripts import pr_change_metadata as metadata
from scripts import protected_checkout_scope as scope
from scripts import reviewed_checkout as reviewed


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github/workflows/control-plane.yml'


def workflow_step_blocks():
    lines = WORKFLOW.read_text().splitlines()
    starts = [i for i, line in enumerate(lines) if re.match(r'^      -\s+', line)]
    return ['\n'.join(lines[start:end]) for start, end in zip(starts, starts[1:] + [len(lines)])]


class CICheckoutScopeTests(unittest.TestCase):
    def setUp(self):
        self.workflow = WORKFLOW.read_text()
        self.blocks = workflow_step_blocks()
        self.checkout_blocks = [block for block in self.blocks if re.search(r'uses\s*:\s*actions/checkout@', block)]
        self.assertEqual(len(self.checkout_blocks), 1)
        self.checkout = self.checkout_blocks[0]

    def test_depth_one_blob_filter_sparse_and_exact_pr_head(self):
        self.assertRegex(self.checkout, r'(?m)^\s*fetch-depth:\s*1\s*$')
        self.assertRegex(self.checkout, r'(?m)^\s*filter:\s*blob:none\s*$')
        self.assertRegex(self.checkout, r'(?m)^\s*sparse-checkout-cone-mode:\s*false\s*$')
        self.assertIn('github.event.pull_request.head.sha', self.checkout)
        self.assertNotRegex(self.workflow, r'(?m)^\s*fetch-depth:\s*[\'"]?0')
        for option in ('persist-credentials', 'lfs', 'submodules'):
            self.assertRegex(self.checkout, rf'(?m)^\s*{option}:\s*false\s*$')

    def test_unconditional_guard_blocks_before_checkout_and_after_failure_steps(self):
        self.assertGreaterEqual(len(self.blocks), 2)
        guard = self.blocks[0]
        self.assertIn('Block until the reviewed checkout is authorized', guard)
        self.assertNotRegex(guard, r'(?m)^\s*(if|continue-on-error)\s*:')
        commands = [line.strip() for line in guard.splitlines() if line.startswith('          ')]
        expected = ['echo "::error::BLOCKED: exact-head checkout authorization is not established."',
                    'echo "NOT_VERIFIED_PLATFORM_MANAGED"', 'exit 1']
        self.assertTrue(commands == expected, 'authorization guard is not unconditional')
        jobs = self.workflow.split('\njobs:', 1)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(re.findall(r'(?m)^  ([A-Za-z0-9_-]+):\s*$', jobs[1]), ['audit'])
        self.assertEqual(self.blocks[1], self.checkout_blocks[0])
        self.assertNotRegex(self.workflow, r'(?im)^\s*if\s*:.*\b(?:always|failure|cancelled)\s*\(')
        self.assertNotRegex(self.workflow, r'(?m)^\s*continue-on-error\s*:')

    def test_sparse_patterns_are_exact_and_exclude_protected_and_unverified(self):
        lines = self.checkout.splitlines()
        starts = [i for i, line in enumerate(lines) if re.match(r'^          sparse-checkout:\s*\|\s*$', line)]
        self.assertEqual(len(starts), 1)
        paths = []
        for line in lines[starts[0] + 1:]:
            if not line.startswith('            '):
                break
            item = line.strip()
            self.assertTrue(item.startswith('/'))
            paths.append(item[1:])
        self.assertTrue(paths)
        self.assertEqual(len(paths), len(set(paths)))
        self.assertTrue(all(metadata._valid_path(path) for path in paths))
        self.assertTrue({path.casefold() for path in paths}.isdisjoint(
            {path.casefold() for path in scope.EXCLUDED_PATHS}))
        self.assertTrue(all(not path.lower().endswith(scope.ARCHIVE_SUFFIXES) for path in paths))
        self.assertIn('scripts/reviewed_checkout.py', paths)
        self.assertIn('tests/test_git_transport_preflight.py', paths)

    def test_partial_source_allowlist_pins_reviewed_inputs_but_never_authorizes_checkout(self):
        policy = json.loads((ROOT / 'config/reviewed-source-allowlist.json').read_text())
        self.assertEqual(policy['schema_version'], 1)
        self.assertFalse(policy['complete_for_full_validation'])
        self.assertFalse(policy['checkout_authorized'])
        self.assertFalse(policy['historical_aliases_checked'])
        self.assertFalse(policy['separate_binding_verified'])
        pins = policy['sources']
        self.assertTrue(pins)
        paths = [item['path'] for item in pins]
        self.assertEqual(len(paths), len(set(paths)))
        self.assertTrue({path.casefold() for path in paths}.isdisjoint(
            {path.casefold() for path in scope.EXCLUDED_PATHS}))
        sparse_paths = {match.group(1) for line in self.checkout.splitlines()
                        if (match := re.match(r'^            /(.+)\s*$', line))}
        self.assertTrue(set(paths) | set(policy['separately_bound_paths']) == sparse_paths,
                        'reviewed source inventory mismatch')
        root_fd = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for item in pins:
                path = item['path']
                self.assertTrue(metadata._valid_path(path))
                pin = reviewed._hash_source_beneath(root_fd, path, item['mode'])
                self.assertTrue(pin.git_oid == item['git_oid'] and pin.sha256 == item['sha256'],
                                'reviewed source pin mismatch')
        finally:
            os.close(root_fd)

    def test_no_artifact_upload_or_download_and_no_post_checkout_git_transport(self):
        self.assertNotRegex(self.workflow, r'(?i)(?:upload|download)-artifact')
        self.assertRegex(self.workflow, r"(?m)^\s*GIT_ALLOW_PROTOCOL:\s*''\s*$")
        self.assertRegex(self.workflow, r"(?m)^\s*GIT_NO_LAZY_FETCH:\s*'1'\s*$")
        self.assertRegex(self.checkout, r'(?m)^\s*GIT_ALLOW_PROTOCOL:\s*https\s*$')

    def test_validator_main_has_no_git_history_or_clone_operation(self):
        tree = ast.parse((ROOT / 'scripts/validate_project.py').read_text())
        main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'main')
        literals = {node.value for node in ast.walk(main) if isinstance(node, ast.Constant) and isinstance(node.value, str)}
        self.assertTrue({'clone', 'fetch', 'checkout', 'log', 'show', 'rev-list', 'diff'}.isdisjoint(literals))
        calls = [node for node in ast.walk(main) if isinstance(node, ast.Call)]
        self.assertFalse(any(isinstance(node.func, ast.Attribute) and node.func.attr in ('run', 'Popen') for node in calls))


if __name__ == '__main__':
    unittest.main()
