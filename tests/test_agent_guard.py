import json
import subprocess
import unittest
from pathlib import Path

from autopilot.agents import AGENTS

ROOT=Path(__file__).resolve().parents[1]


class AgentGuardTests(unittest.TestCase):
    def test_cross_agent_resume_guidance_does_not_drift(self):
        primary = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        alternate = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        heading = "## Cross-agent continuity — resume, do not restart"
        end = "## Clock and evidence"
        self.assertIn(heading, primary)
        self.assertIn(heading, alternate)
        self.assertIn('first on every run', primary.split(heading, 1)[1].split(end, 1)[0])
        ledger = (ROOT / 'docs/PR218-RELEASE-GATE-CHECKLIST.md').read_text(encoding='utf-8')
        self.assertEqual(ledger.count('## Single current-state ledger — read first on every run'), 1)
        navigation = (ROOT / 'docs/CONTINUE-HERE.md').read_text(encoding='utf-8')
        self.assertIn('PR218-RELEASE-GATE-CHECKLIST.md#single-current-state-ledger--read-first-on-every-run', navigation)
        self.assertNotIn('Latest completed scoped broad validation:', navigation)
        for field in ('Working branch/base', 'Diff baseline', 'Completed module scope',
                      'Latest broad scoped tests', 'External blockers', 'Percentage scopes'):
            self.assertIn('| ' + field + ' |', ledger)
        section = primary.split(heading, 1)[1].split(end, 1)[0]
        self.assertEqual(section, alternate.split(heading, 1)[1].split(end, 1)[0])
        self.assertIn('not relative message time', section)
        self.assertIn('does not erase completed unchanged work', section)
        self.assertIn('Invalidate only affected evidence', section)
        for document in (
            "docs/CONTINUE-HERE.md",
            "docs/PR218-RELEASE-GATE-CHECKLIST.md",
            "docs/BRIDGE-KIT-CHAIN-CONTINUITY.md",
        ):
            self.assertIn(document, section)
            self.assertTrue((ROOT / document).is_file())
        contract = json.loads((ROOT / "config/continuity-contract.json").read_text(encoding="utf-8"))
        for document in (
            "docs/PR218-RELEASE-GATE-CHECKLIST.md",
            "docs/BRIDGE-KIT-CHAIN-CONTINUITY.md",
            "docs/PR218-V1-CONTINUATION-CROSSCHECK.md",
        ):
            self.assertIn(document, contract["authoritative_files"])
        for filename in ('continuity-contract.json', 'laptop-owner-approval-bridge-contract.json', 'storage-hygiene-contract.json', 'ultimate-master-workboard.json'):
            root_contract = json.loads((ROOT / 'config' / filename).read_text(encoding='utf-8'))
            kit_contract = json.loads((ROOT / 'kit-source-v11.23/app/config' / filename).read_text(encoding='utf-8'))
            self.assertEqual(root_contract, kit_contract, filename)
        self.assertEqual(
            (ROOT / 'scripts/laptop_secret_candidates.py').read_bytes(),
            (ROOT / 'kit-source-v11.23/app/scripts/laptop_secret_candidates.py').read_bytes(),
        )

    def test_packaged_worker_aliases_preserve_current_source(self):
        source = (ROOT / 'deployment/ch1_ch2_worker/worker.py').read_bytes()
        for relative in (
            'kit-source-v11.23/app/deployment/ch1_ch2_worker/worker.py',
            'kit-source-v11.23/app/scripts/laptop_24x7_worker.py',
        ):
            with self.subTest(path=relative):
                self.assertEqual(source, (ROOT / relative).read_bytes())

    def test_existing_shared_source_pairs_stay_aligned(self):
        kit = ROOT / 'kit-source-v11.23/app'
        compared = 0
        source_groups = [(ROOT / group, kit / group) for group in
                         ('scripts', 'config', 'deployment', 'autopilot')]
        source_groups += [(ROOT / 'app' / group, kit / group)
                          for group in ('scripts', 'config')]
        for source_dir, packaged_dir in source_groups:
            group_count = 0
            for packaged in sorted(packaged_dir.rglob('*')):
                if packaged.suffix not in {'.py', '.json'} or not packaged.is_file():
                    continue
                canonical = source_dir / packaged.relative_to(packaged_dir)
                if not canonical.is_file():
                    continue
                with self.subTest(path=str(packaged.relative_to(kit))):
                    self.assertFalse(packaged.is_symlink())
                    self.assertFalse(canonical.is_symlink())
                    self.assertEqual(canonical.read_bytes(), packaged.read_bytes())
                compared += 1
                group_count += 1
            self.assertGreater(group_count, 0, str(source_dir))
        self.assertGreaterEqual(compared, 48)

    def test_exact_registry_matches_current_runtime_and_creative_agents(self):
        registry=json.loads((ROOT/"config/agent-registry.json").read_text(encoding="utf-8"))
        creative=json.loads((ROOT/"toonbaazi/creative-agents.json").read_text(encoding="utf-8"))
        self.assertEqual({agent.__name__ for agent in AGENTS},set(registry["runtime_agents"]))
        self.assertEqual({item["id"] for item in creative["agents"]},set(registry["creative_agents"]))
        self.assertEqual(len(registry["runtime_agents"]),12)
        self.assertEqual(len(registry["creative_agents"]),22)

    def test_guard_passes_and_has_no_mutation_authority(self):
        result=subprocess.run(["python3",str(ROOT/"scripts/agent_guard.py")],cwd=ROOT,capture_output=True,text=True,check=False)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        report=json.loads((ROOT/"reports/agent-guard.json").read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertFalse(report["retired_family_hits"])
        self.assertFalse(any(report["boundaries"].values()))

    def test_agent_guard_is_scheduled(self):
        workflow=(ROOT/".github/workflows/control-plane.yml").read_text(encoding="utf-8")
        self.assertIn("python scripts/agent_guard.py",workflow)


if __name__=="__main__":unittest.main()
