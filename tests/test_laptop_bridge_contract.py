import contextlib
import copy
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import laptop_bridge_contract_gate as gate

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "config/laptop-owner-approval-bridge-contract.json"
GATE = ROOT / "scripts/laptop_bridge_contract_gate.py"


class LaptopBridgeContractTests(unittest.TestCase):
    def test_gate_passes_without_claiming_remote_access(self):
        result = subprocess.run(
            ["python3", str(GATE)], cwd=ROOT, capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["contract_process_completion"], 100)
        self.assertEqual(report["live_bridge_readiness"], 0)
        self.assertFalse(report["remote_laptop_access_available"])

    def assert_contract_held(self, path):
        output = io.StringIO()
        with patch.object(gate, "PATH", path), contextlib.redirect_stdout(output):
            self.assertEqual(gate.main(), 1)
        report = json.loads(output.getvalue())
        self.assertFalse(report["ok"])
        self.assertIs(report["remote_laptop_access_available"], False)
        self.assertNotIn(str(path), output.getvalue())
        return report

    def test_invalid_contract_json_and_numeric_inputs_emit_sanitized_hold(self):
        variants = [b'{bad', b'[]', b'null', b'{"a":1,"a":2}',
                    b'{"x":NaN}', b'{"x":Infinity}', b'{"x":1e9999}',
                    b'{"x":-1e9999}', b'\xff',
                    b'{"x":' + b'[' * 5000 + b'0' + b']' * 5000 + b'}']
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "contract.json"
            for raw in variants:
                with self.subTest(raw=raw[:32]):
                    path.write_bytes(raw)
                    self.assertEqual(self.assert_contract_held(path)["state"], "HOLD")

    def test_invalid_contract_section_types_never_raise_attribute_errors(self):
        original = json.loads(CONTRACT.read_text())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "contract.json"
            for key in ("readiness", "connection_model", "default_capability",
                        "owner_signature_policy", "mutation_gate", "superseded_paths",
                        "current_evidence", "ch2_laptop_sync"):
                for value in (None, [], "invalid", 0):
                    variant = copy.deepcopy(original)
                    variant[key] = value
                    path.write_text(json.dumps(variant))
                    with self.subTest(key=key, value=value):
                        self.assert_contract_held(path)
            for section, key, value in ((None, "always_excluded", [None]),
                                        ("owner_signature_policy", "signed_fields", [{}]),
                                        ("current_evidence", "google_drive_vault_metadata_observation", [])):
                variant = copy.deepcopy(original)
                (variant if section is None else variant[section])[key] = value
                path.write_text(json.dumps(variant))
                self.assert_contract_held(path)

    def test_missing_oversized_and_linked_contract_hold_without_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "contract.json"
            self.assert_contract_held(path)
            path.write_bytes(b' ' * (gate.MAX_CONTRACT_BYTES + 1))
            self.assert_contract_held(path)
            self.assertEqual(path.stat().st_size, gate.MAX_CONTRACT_BYTES + 1)
            link = Path(tmp) / "linked.json"
            try:
                link.symlink_to(CONTRACT)
            except (OSError, NotImplementedError):
                return
            self.assert_contract_held(link)

    def test_hardlinked_contract_cannot_supply_bridge_readiness_evidence(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'original.json'
            raw = CONTRACT.read_bytes(); source.write_bytes(raw)
            linked = Path(tmp) / 'shared.json'; os.link(source, linked)
            self.assert_contract_held(linked)
            self.assertEqual(source.read_bytes(), raw)
            self.assertEqual(linked.read_bytes(), raw)

    def test_contract_forbids_backdoor_secrets_and_automatic_wipe(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        connection = contract["connection_model"]
        self.assertTrue(connection["device_initiated_outbound_only"])
        self.assertFalse(connection["inbound_listener"])
        self.assertFalse(connection["arbitrary_remote_shell"])
        self.assertFalse(connection["unattended_permanent_session"])
        self.assertFalse(connection["owner_passphrase_collected_by_chat_or_cloud"])
        self.assertFalse(contract["mutation_gate"]["automatic_permanent_deletion"])
        self.assertFalse(contract["mutation_gate"]["ambiguous_or_unique_file_deletion"])
        self.assertIn("trading and finance material", contract["always_excluded"])

    def test_v4_and_policy_bypass_paths_remain_retired(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        self.assertTrue(all(value is False for value in contract["superseded_paths"].values()))
        self.assertFalse(contract["readiness"]["device_agent_installed"])
        self.assertEqual(contract["default_capability"]["mode"], "READ_ONLY_METADATA")

    def test_drive_vault_observation_does_not_claim_laptop_sync_or_quota(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        evidence = contract["current_evidence"]
        observation = evidence["google_drive_vault_metadata_observation"]
        self.assertTrue(evidence["google_drive_personal_encrypted_vault_folder_has_active_vault_files"])
        self.assertTrue(observation["folder_owner_only"])
        self.assertGreater(observation["my_vault_01_direct_items"], 0)
        self.assertGreater(observation["nested_c9r_named_files"], 0)
        self.assertFalse(observation["content_opened"])
        self.assertFalse(observation["laptop_sync_verified"])
        self.assertIsNone(observation["account_quota_bytes"])
        self.assertNotIn("dropbox_used_bytes", evidence)

    def test_owner_signature_policy_requires_a_pinned_non_cloud_trust_root(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        signature = contract["owner_signature_policy"]
        self.assertEqual(signature["state"], "DESIGNED_NOT_PROVISIONED")
        self.assertEqual(signature["algorithm"], "Ed25519")
        self.assertTrue(signature["trust_anchor_fingerprint_required"])
        self.assertFalse(signature["trust_anchor_fingerprint_provisioned"])
        self.assertFalse(signature["public_key_supplied_with_request_is_authority"])
        self.assertFalse(signature["private_key_exported"])
        self.assertFalse(signature["cloud_attestation_authorizes_laptop"])
        self.assertFalse(signature["verifier_deployed"])
        self.assertEqual(signature["maximum_signature_age_seconds"], 300)
        self.assertEqual(set(signature["signed_fields"]), {
            "action", "target", "nonce", "issued_at", "expires_at",
            "device_id", "scope", "contract_sha256",
        })

    def test_owner_reported_drives_are_candidates_not_observed_evidence(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        default = contract["default_capability"]
        self.assertEqual(default["candidate_drives"], ["C:", "D:", "E:", "F:", "G:"])
        self.assertIs(default["drive_presence_must_be_observed"], True)
        self.assertIs(contract["current_evidence"]["laptop_c_e_f_g_inventory_observed"], False)
        self.assertIs(contract["current_evidence"]["laptop_c_d_e_f_g_inventory_observed"], False)
        self.assertFalse(default["reads_file_contents"])
        self.assertFalse(default["opens_encrypted_vaults"])

    def test_drive_scope_presence_and_unobserved_claims_fail_closed(self):
        original = json.loads(CONTRACT.read_text(encoding="utf-8"))
        cases = []
        for drives in (["C:", "E:", "F:", "G:"], ["C:", "D:", "E:", "F:", "G:", "H:"]):
            variant = copy.deepcopy(original)
            variant["default_capability"]["candidate_drives"] = drives
            cases.append(variant)
        for value in (False, None, "true"):
            variant = copy.deepcopy(original)
            variant["default_capability"]["drive_presence_must_be_observed"] = value
            cases.append(variant)
        for key in ("laptop_c_e_f_g_inventory_observed", "laptop_c_d_e_f_g_inventory_observed"):
            variant = copy.deepcopy(original)
            variant["current_evidence"][key] = True
            cases.append(variant)
        for key, value in (("content_opened", True), ("laptop_sync_verified", True), ("account_quota_bytes", 1_000_000_000_000)):
            variant = copy.deepcopy(original)
            variant["current_evidence"]["google_drive_vault_metadata_observation"][key] = value
            cases.append(variant)
        for key, value in (("trust_anchor_fingerprint_provisioned", True),
                           ("public_key_supplied_with_request_is_authority", True),
                           ("private_key_exported", True), ("verifier_deployed", True)):
            variant = copy.deepcopy(original)
            variant["owner_signature_policy"][key] = value
            cases.append(variant)
        for key in ("cloud_command_mailbox", "legacy_credential_reuse"):
            for value in (True, "false", 0, None):
                variant = copy.deepcopy(original)
                variant["connection_model"][key] = value
                cases.append(variant)
        with tempfile.TemporaryDirectory(prefix="laptop-bridge-contract-fixture-") as directory:
            path = Path(directory) / "contract.json"
            for variant in cases:
                with self.subTest(variant=variant):
                    path.write_text(json.dumps(variant), encoding="utf-8")
                    output = io.StringIO()
                    with patch.object(gate, "PATH", path), contextlib.redirect_stdout(output):
                        result = gate.main()
                    self.assertEqual(result, 1)
                    report = json.loads(output.getvalue())
                    self.assertFalse(report["ok"])
                    self.assertFalse(report["remote_laptop_access_available"])


if __name__ == "__main__":
    unittest.main()


def _load_skeleton():
    """Import the TRINETRA skeleton that lives beside the v10 verifier."""
    import importlib.util
    path = ROOT / "bridge/ch1-verifier-v10/verifier.py"
    spec = importlib.util.spec_from_file_location("_trinetra_skeleton", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TrinetraBridgeSkeletonTests(unittest.TestCase):
    """The envelope layer must be strict, and must never become a backdoor.

    The skeleton's value is that a well-formed envelope is still not executable,
    so the assertions below check both directions: bad input is refused, and good
    input is accepted but held.
    """

    @classmethod
    def setUpClass(cls):
        cls.sk = _load_skeleton()

    def skip_without_trinetra_contract(self):
        """CI fetches only SCOPED_PATHS, and this contract is outside it."""
        if not (ROOT / "config/trinetra-sovereign-mesh-contract.json").is_file():
            self.skipTest("trinetra contract is outside SCOPED_PATHS in this checkout")

    def envelope(self, **overrides):
        base = {
            "action": "READ_ONLY_INVENTORY",
            "target": "C:\\",
            "nonce": "abcdefgh12345678",
            "issued_at": "2026-11-20T10:00:00Z",
            "expires_at": "2026-11-20T10:02:00Z",
            "device_id": "bridge-owner-laptop-01",
            "scope": "READ_ONLY",
        }
        base.update(overrides)
        return self.sk.build_command_envelope(**base)

    def test_the_contract_audit_is_clean_and_declares_no_route(self):
        self.skip_without_trinetra_contract()
        audit = self.sk.bridge_capability_audit()
        self.assertTrue(audit["ok"], audit["findings"])
        self.assertEqual(audit["routes"], [])
        self.assertIs(audit["remote_access_live"], False)
        self.assertIs(audit["inbound_listener"], False)
        self.assertIs(audit["open_router_port"], False)
        self.assertIs(audit["drive_command_mailbox"], False)

    def test_a_valid_envelope_is_built_but_never_executable(self):
        self.skip_without_trinetra_contract()
        envelope = self.envelope()
        self.assertEqual(envelope["direction"], "DEVICE_OUTBOUND_ONLY")
        self.assertIs(envelope["executable"], False)
        self.assertIs(envelope["remote_access_live"], False)
        self.assertIs(envelope["offline_queued"], False)
        executable, reason = self.sk.envelope_is_executable(envelope)
        self.assertFalse(executable)
        self.assertIn("device_agent_installed", reason)

    def test_destructive_actions_are_refused_outright(self):
        for action in ("WIPE", "DELETE", "REMOTE_SHELL", "UNLOCK_WINDOWS",
                       "TRADING_ACCESS", "OPEN_PORT", "INSTALL_SOFTWARE"):
            with self.subTest(action=action):
                with self.assertRaises(self.sk.BridgeRefused):
                    self.envelope(action=action)

    def test_an_unlisted_action_is_refused(self):
        with self.assertRaises(self.sk.BridgeRefused):
            self.envelope(action="RUN_ANYTHING")

    def test_a_long_lived_envelope_is_refused(self):
        with self.assertRaises(self.sk.BridgeRefused):
            self.envelope(expires_at="2026-11-20T12:00:00Z")
        with self.assertRaises(self.sk.BridgeRefused):
            self.envelope(expires_at="2026-11-20T09:00:00Z")

    def test_naive_timestamps_and_bad_nonces_are_refused(self):
        with self.assertRaises(self.sk.BridgeRefused):
            self.envelope(issued_at="2026-11-20T10:00:00")
        with self.assertRaises(self.sk.BridgeRefused):
            self.envelope(nonce="short")
        with self.assertRaises(self.sk.BridgeRefused):
            self.envelope(device_id="laptop")

    def test_an_empty_or_oversized_target_is_refused(self):
        with self.assertRaises(self.sk.BridgeRefused):
            self.envelope(target="   ")
        with self.assertRaises(self.sk.BridgeRefused):
            self.envelope(target="x" * 300)

    def test_a_mutation_plan_requires_the_mutation_scope(self):
        with self.assertRaises(self.sk.BridgeRefused):
            self.envelope(action="PREPARE_MUTATION_PLAN", scope="READ_ONLY")
        plan = self.envelope(action="PREPARE_MUTATION_PLAN",
                             scope="MUTATION_PLAN_ONLY")
        self.assertIs(plan["executable"], False)

    def test_the_hold_state_cannot_be_optimistic(self):
        with self.assertRaises(self.sk.BridgeRefused):
            self.envelope(hold_state="FIRE_ANYWAY")

    def test_an_offline_queued_envelope_is_never_executable(self):
        executable, reason = self.sk.envelope_is_executable(
            dict(self.envelope(), offline_queued=True))
        self.assertFalse(executable)
        self.assertTrue(reason)

    def test_concurrent_agents_cannot_claim_the_same_process_nonce(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        ledger = self.sk._NonceLedger()
        barrier = Barrier(16)

        def attempt(_):
            barrier.wait(timeout=10)
            try:
                ledger.claim("abcdefgh12345678", expires_epoch=2000.0, now=1000.0)
                return "claimed"
            except self.sk.BridgeRefused:
                return "refused"

        with ThreadPoolExecutor(max_workers=16) as pool:
            outcomes = list(pool.map(attempt, range(16)))
        self.assertEqual(outcomes.count("claimed"), 1)
        self.assertEqual(outcomes.count("refused"), 15)

    def test_claimed_chat_or_signature_flags_cannot_enable_execution(self):
        self.skip_without_trinetra_contract()
        for extra in (
            {"signature_present": True, "executable": True, "remote_access_live": True},
            {"owner_approved_in_chat": True, "agent_role": "trusted"},
            {"offline_queued": True, "resume_automatically": True},
        ):
            with self.subTest(extra=extra):
                allowed, reason = self.sk.envelope_is_executable(dict(self.envelope(), **extra))
                self.assertFalse(allowed)
                self.assertTrue(reason)

    def test_process_nonce_claim_is_not_durable_device_authorization(self):
        # Separate ledgers deliberately do not coordinate: do not mistake this
        # process-local skeleton for a cross-agent/device replay store.
        first, second = self.sk._NonceLedger(), self.sk._NonceLedger()
        first.claim("abcdefgh12345678", expires_epoch=2000.0, now=1000.0)
        second.claim("abcdefgh12345678", expires_epoch=2000.0, now=1000.0)
        self.assertFalse(self.sk.envelope_is_executable(self.envelope())[0])

    def test_the_nonce_ledger_rejects_a_replay(self):
        ledger = self.sk._NonceLedger()
        ledger.claim("abcdefgh12345678", expires_epoch=2000.0, now=1000.0)
        with self.assertRaises(self.sk.BridgeRefused):
            ledger.claim("abcdefgh12345678", expires_epoch=2000.0, now=1001.0)
        # After expiry the slot is released, so a new command may reuse the id.
        ledger.claim("abcdefgh12345678", expires_epoch=3000.0, now=2500.0)

    def test_the_skeleton_opens_no_socket_of_its_own(self):
        """The module must not add a listener, a connect call or a port bind."""
        import re as _re
        source = (ROOT / "bridge/ch1-verifier-v10/verifier.py").read_text("utf-8")
        skeleton = source[source.index("TRINETRA / BRIDGE"):]
        for forbidden in ("socketserver", "socket.socket", ".bind(", ".listen(",
                          "HTTPServer(", "Flask", "fastapi", "0.0.0.0"):
            self.assertNotIn(forbidden, skeleton, forbidden)
        # No Drive API path may appear in the skeleton either.
        self.assertNotIn("googleapis.com/drive", skeleton)
        self.assertNotIn("drive/v3", skeleton)


class TrinetraSparseCheckoutTests(unittest.TestCase):
    """CI fetches only SCOPED_PATHS, and the trinetra contract is outside it.

    That made the skeleton raise FileNotFoundError on a clean runner while
    passing locally. An unreadable contract is not evidence of safety, so the
    audit must report unverified rather than ok.
    """

    @classmethod
    def setUpClass(cls):
        cls.sk = _load_skeleton()

    def skip_without_trinetra_contract(self):
        if not (ROOT / "config/trinetra-sovereign-mesh-contract.json").is_file():
            self.skipTest("trinetra contract is outside SCOPED_PATHS in this checkout")

    def test_a_missing_contract_is_reported_unverified_not_ok(self):
        audit = self.sk.bridge_capability_audit(ROOT / "does-not-exist-here")
        self.assertFalse(audit["ok"])
        self.assertFalse(audit["verified"])
        self.assertFalse(audit["contract_available"])
        self.assertEqual(audit["state"], "CONTRACT_NOT_IN_CHECKOUT")
        self.assertTrue(audit["findings"])
        # It must still open nothing, whatever it could not read.
        self.assertEqual(audit["routes"], [])
        self.assertIs(audit["inbound_listener"], False)
        self.assertIs(audit["open_router_port"], False)

    def test_an_envelope_cannot_execute_without_a_readable_contract(self):
        envelope = {"schema": "TRINETRA_COMMAND_ENVELOPE_V1",
                    "action": "READ_ONLY_INVENTORY", "offline_queued": False}
        executable, reason = self.sk.envelope_is_executable(
            envelope, root=ROOT / "does-not-exist-here")
        self.assertFalse(executable)
        self.assertIn("contract not in this checkout", reason)

    def test_the_real_checkout_is_verifiable(self):
        self.skip_without_trinetra_contract()
        audit = self.sk.bridge_capability_audit()
        self.assertTrue(audit["contract_available"])
        self.assertTrue(audit["verified"])


class TrinetraStateGuardTests(unittest.TestCase):
    """The audit must catch a contract that starts claiming to be live.

    Both contracts are copied into a temp root and edited, so the real config
    files are never touched and the test still runs in a sparse checkout as
    long as the source contracts exist.
    """

    @classmethod
    def setUpClass(cls):
        cls.sk = _load_skeleton()
        cls._tmp = tempfile.TemporaryDirectory(prefix="trinetra-state-guard-")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def root_with(self, trinetra_edit=None, bridge_edit=None):
        """Copy both live contracts into a scratch root and apply one edit."""
        import shutil
        root = Path(self._tmp.name) / f"case-{next(self._counter)}"
        (root / "config").mkdir(parents=True, exist_ok=True)
        for rel in ("config/trinetra-sovereign-mesh-contract.json",
                    "config/laptop-owner-approval-bridge-contract.json"):
            shutil.copyfile(ROOT / rel, root / rel)
        if trinetra_edit:
            p = root / "config/trinetra-sovereign-mesh-contract.json"
            data = json.loads(p.read_text(encoding="utf-8"))
            trinetra_edit(data)
            p.write_text(json.dumps(data), encoding="utf-8")
        if bridge_edit:
            p = root / "config/laptop-owner-approval-bridge-contract.json"
            data = json.loads(p.read_text(encoding="utf-8"))
            bridge_edit(data)
            p.write_text(json.dumps(data), encoding="utf-8")
        return root

    _counter = iter(range(1000))

    def setUp(self):
        for rel in ("config/trinetra-sovereign-mesh-contract.json",
                    "config/laptop-owner-approval-bridge-contract.json"):
            if not (ROOT / rel).is_file():
                self.skipTest("contract not in this sparse checkout")

    def test_a_live_claim_is_caught(self):
        root = self.root_with(trinetra_edit=lambda d: d.__setitem__("state", "LIVE"))
        audit = self.sk.bridge_capability_audit(root)
        self.assertFalse(audit["ok"])
        self.assertTrue([f for f in audit["findings"] if "DESIGNED_NOT_DEPLOYED" in f])

    def test_an_empty_truth_statement_is_caught(self):
        root = self.root_with(trinetra_edit=lambda d: d.__setitem__("truth", ""))
        audit = self.sk.bridge_capability_audit(root)
        self.assertFalse(audit["ok"])
        self.assertTrue([f for f in audit["findings"] if "truth" in f])

    def test_an_extra_advertised_action_is_caught(self):
        def add_wipe(d):
            d.setdefault("command_envelope", {})["allowed_actions"] = [
                "READ_ONLY_INVENTORY", "WIPE"]
        root = self.root_with(trinetra_edit=add_wipe)
        audit = self.sk.bridge_capability_audit(root)
        self.assertFalse(audit["ok"])
        self.assertTrue([f for f in audit["findings"] if "allowlist" in f])

    def test_a_clean_copy_is_still_green(self):
        audit = self.sk.bridge_capability_audit(self.root_with())
        self.assertTrue(audit["ok"], audit["findings"])
        self.assertEqual(audit["routes"], [])

    def test_the_guards_never_open_anything(self):
        root = self.root_with(trinetra_edit=lambda d: d.__setitem__("state", "LIVE"))
        audit = self.sk.bridge_capability_audit(root)
        self.assertIs(audit["remote_access_live"], False)
        self.assertIs(audit["inbound_listener"], False)
        self.assertIs(audit["open_router_port"], False)
        self.assertEqual(audit["routes"], [])
