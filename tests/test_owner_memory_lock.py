import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class OwnerMemoryLockTests(unittest.TestCase):
    def test_permanent_operating_memory_verifies(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/owner_memory_lock.py"), "--verify"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["dangerous_actions"], "PERMANENTLY_LOCKED_PENDING_EXPLICIT_OWNER_PERMISSION")
        self.assertEqual(report["repeat_emoji"], "🔁")
        self.assertEqual(report["permanent_locks"], 4)
        self.assertEqual(report["pending_items"], 8)
        self.assertFalse(report["release_ready"])

    def test_permanent_lock_states_and_duplicate_identities_fail_closed(self):
        import copy
        from unittest.mock import patch
        from scripts import owner_memory_lock as gate
        original = json.loads(gate.PATH.read_text())
        for index in range(len(original['permanent_locks'])):
            for mutation in ('unlocked', 'duplicate'):
                with self.subTest(index=index, mutation=mutation):
                    changed = copy.deepcopy(original)
                    if mutation == 'unlocked': changed['permanent_locks'][index]['state'] = 'UNLOCKED'
                    else: changed['permanent_locks'].append(copy.deepcopy(changed['permanent_locks'][index]))
                    with patch.object(gate.json, 'loads', return_value=changed):
                        report = gate.verify()
                    self.assertFalse(report['ok'])
                    self.assertTrue(any('permanent lock' in item for item in report['failures']))
                    self.assertIs(report['release_ready'], False)

    def test_dangerous_action_labels_cannot_be_replaced_by_count_equivalents(self):
        import copy
        from unittest.mock import patch
        from scripts import owner_memory_lock as gate
        original = json.loads(gate.PATH.read_text())
        for index in range(len(original['dangerous_action_lock']['actions'])):
            with self.subTest(index=index):
                changed = copy.deepcopy(original)
                changed['dangerous_action_lock']['actions'][index] = 'unrelated placeholder'
                with patch.object(gate.json, 'loads', return_value=changed):
                    report = gate.verify()
                self.assertFalse(report['ok'])
                self.assertIn('dangerous action coverage incomplete', report['failures'])
                self.assertIs(report['release_ready'], False)

    def test_malformed_lock_and_action_collections_fail_closed(self):
        import copy
        from unittest.mock import patch
        from scripts import owner_memory_lock as gate
        original = json.loads(gate.PATH.read_text())
        for field, invalids in (('permanent_locks', (None, {}, [None], [{'id': [], 'state': 'LOCKED'}])),
                               ('actions', (None, {}, [[]], ['external publishing'] * 9))):
            for invalid in invalids:
                with self.subTest(field=field, invalid=invalid):
                    changed = copy.deepcopy(original)
                    if field == 'actions': changed['dangerous_action_lock']['actions'] = invalid
                    else: changed[field] = invalid
                    with patch.object(gate.json, 'loads', return_value=changed): report = gate.verify()
                    self.assertFalse(report['ok'])
                    self.assertIs(report['release_ready'], False)

    def test_invalid_memory_input_returns_sanitized_hold(self):
        import tempfile
        from unittest.mock import patch
        from scripts import owner_memory_lock as gate
        original = json.loads(gate.PATH.read_text())
        documents = ['[]', '{', '{"name":1,"name":2}', '{"name":NaN}',
                     '{"name":1e999}', ' ' * (256 * 1024 + 1)]
        for key in ('dangerous_action_lock', 'completion_lock_protocol', 'response_protocol',
                    'chat_ui_boundary', 'chat_presentation_template', 'recall_triggers',
                    'cloud_vault_request', 'current_state'):
            documents.append(json.dumps(dict(original, **{key: None})))
        documents.extend(json.dumps(dict(original, numbered_pending=value))
                         for value in (None, {}, [None], [{'number': True}]))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'memory.json'
            for text in documents:
                with self.subTest(sample=text[:50]):
                    path.write_text(text)
                    with patch.object(gate, 'PATH', path): report = gate.verify()
                    self.assertFalse(report['ok'])
                    self.assertIs(report['release_ready'], False)
                    self.assertTrue(report['failures'])
                    self.assertNotIn(directory, json.dumps(report))
            path.write_text(json.dumps(original))
            link = Path(directory) / 'linked.json'
            link.symlink_to(path)
            with patch.object(gate, 'PATH', link):
                self.assertFalse(gate.verify()['ok'])

    def test_dashboard_keeps_owner_lock_and_pending_list_visible(self):
        page = (ROOT / "dashboard/index.html").read_text(encoding="utf-8")
        self.assertIn("🔒✅ PERMANENT OWNER LOCK", page)
        self.assertIn("ULTIMATE LOCK SCREEN", page)
        self.assertIn("🏆 GOAL LOCKED", page)
        self.assertIn("🧿 KHATTRI VAULT SAFE", page)
        self.assertIn('id="permanentPending"', page)
        self.assertIn("Dangerous actions need exact owner permission", page)

    def test_continuity_requires_recap_repeat_and_lock_protocol(self):
        contract = json.loads((ROOT / "config/continuity-contract.json").read_text(encoding="utf-8"))
        prompt = contract["continuation_prompt"]
        self.assertIn("config/owner-operating-memory.json", prompt)
        self.assertIn("🔁", prompt)
        self.assertIn("🔒✅", prompt)
        self.assertTrue(contract["communication_preferences"]["quick_recap_before_work"])
        self.assertFalse(contract["communication_preferences"]["numbered_pending_always"])
        self.assertNotIn("ULTIMATE EXTREME GOD-TIER header", prompt)
        self.assertIn("full numbered pending list only when Owner asks", prompt)
        memory = json.loads((ROOT / "config/owner-operating-memory.json").read_text(encoding="utf-8"))
        self.assertFalse(memory["chat_ui_boundary"]["arena_chat_buttons_controlled_by_repository"])
        self.assertTrue(memory["chat_ui_boundary"]["dashboard_permanent_lock_panel"])
        presentation = memory["chat_presentation_template"]
        self.assertEqual(presentation["status"], "PERMANENT_DEFAULT")
        self.assertEqual(presentation["header"], "short only — no giant headings")
        self.assertNotIn("🔒✅ LOCKED WORK", presentation["order"])
        self.assertEqual(presentation["surface"], "Arena chat response text, not an image and not a screenshot")
        length = presentation["length_rule"]
        self.assertEqual(length["default_max_lines"], 10)
        self.assertEqual(length["default_max_code_blocks"], 0)
        self.assertTrue(length["long_form_requires_explicit_owner_request"])
        self.assertTrue(contract["communication_preferences"]["no_technical_box_by_default"])
        ch2 = memory["recall_triggers"]["CH2"]
        self.assertEqual(ch2["state"], "PERMANENT_CURRENT_PROJECT_RECALL_LOCKED")
        self.assertIn("TOONBAAZI ULTIMATE EXTREME GOD TIER", ch2["meaning"])
        self.assertIn("active internal subproject label", ch2["identity_boundary"])
        self.assertFalse(ch2["presentation_mutation_authorized"])
        self.assertTrue(ch2["silent_removal_forbidden"])


if __name__ == "__main__":
    unittest.main()
