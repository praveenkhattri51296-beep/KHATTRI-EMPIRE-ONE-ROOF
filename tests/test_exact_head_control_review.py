import copy
import errno
import hashlib
import json
import socket
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import exact_head_control_review as review


class ExactHeadControlReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = (ROOT / "config" / "unattested-control-binding-proposals.json").read_text(encoding="utf-8")
        cls.original = json.loads(cls.raw)

    def altered(self):
        return copy.deepcopy(self.original)

    def assert_blocked(self, value):
        result = review.assess_json(json.dumps(value))
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIs(result["checkout_authorized"], False)
        self.assertEqual(set(result["classifications"].values()), {"UNKNOWN_BLOCKED"})

    def test_valid_metadata_stays_unbound_and_unauthorized(self):
        result = review.assess_json(self.raw)
        self.assertEqual(result["status"], "UNBOUND")
        self.assertEqual(result["reason"], "INDEPENDENT_ATTESTATION_REQUIRED")
        self.assertIs(result["checkout_authorized"], False)
        self.assertEqual(set(result["classifications"].values()), {"UNKNOWN_BLOCKED"})

    def test_existing_v1_binding_payload_digests(self):
        expected = {
            review.WORKFLOW_PATH: "671e9790cb4fcfd4ea750dbba3ee905e1f58933ad35022d8de0aeb2f0972bb6a",
            review.ALLOWLIST_PATH: "2453b78dda929e503f9da1f8223401c66a9adc91679bbf372ee1eb4bc40ccf51",
        }
        for entry in self.original["records"]:
            raw = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
            self.assertEqual(hashlib.sha256(raw).hexdigest(), expected[entry["path"]])

    def test_record_order_does_not_confer_approval(self):
        data = self.altered()
        data["records"].reverse()
        result = review.assess_json(json.dumps(data))
        self.assertEqual(result["status"], "UNBOUND")
        self.assertIs(result["checkout_authorized"], False)

    def test_missing_or_extra_record_blocks(self):
        for kind in ("missing", "extra"):
            with self.subTest(kind=kind):
                data = self.altered()
                if kind == "missing":
                    data["records"].pop()
                else:
                    data["records"].append(copy.deepcopy(data["records"][0]))
                self.assert_blocked(data)

    def test_duplicate_record_blocks(self):
        data = self.altered()
        data["records"][1] = copy.deepcopy(data["records"][0])
        self.assert_blocked(data)

    def test_unknown_or_renamed_paths_block(self):
        for path in ("unknown/file", "./" + review.WORKFLOW_PATH,
                     review.WORKFLOW_PATH.upper(), "config/../" + review.ALLOWLIST_PATH):
            with self.subTest(path_kind=len(path)):
                data = self.altered()
                data["records"][0]["path"] = path
                self.assert_blocked(data)

    def test_context_sha_mismatch_and_stale_values_block(self):
        for key in ("base_commit", "tree_metadata_sha256", "policy_sha256"):
            for transform in (lambda s: "0" * len(s), lambda s: s[:-1], str.upper):
                with self.subTest(field=key):
                    data = self.altered()
                    data["context"][key] = transform(data["context"][key])
                    self.assert_blocked(data)

    def test_record_sha_mismatch_blocks(self):
        for key in ("base_commit", "policy_sha256"):
            data = self.altered()
            data["records"][0][key] = "0" * len(data["records"][0][key])
            self.assert_blocked(data)

    def test_missing_or_extra_context_fields_block(self):
        data = self.altered()
        del data["context"]["tree_metadata_sha256"]
        self.assert_blocked(data)
        data = self.altered()
        data["context"]["independently_attested"] = True
        self.assert_blocked(data)

    def test_missing_or_extra_schema_fields_block(self):
        data = self.altered()
        del data["records"][0]["base_mode"]
        self.assert_blocked(data)
        data = self.altered()
        data["records"][0]["tree_metadata_sha256"] = review.TREE_METADATA_SHA256
        self.assert_blocked(data)

    def test_forged_approval_fields_block(self):
        for key in ("approved", "signature_valid", "independently_attested"):
            data = self.altered()
            data["records"][0][key] = True
            self.assert_blocked(data)

    def test_no_checkout_or_authorized_classification(self):
        for key, value in (("checkout_authorized", True), ("checkout_authorized", 0),
                           ("classification", "AUTHORIZED_CURRENT_SOURCE"),
                           ("classification", "GENERATED_SYNTHETIC_ONLY")):
            with self.subTest(field=key):
                data = self.altered()
                data["records"][0][key] = value
                self.assert_blocked(data)

    def test_workflow_presence_or_mode_tampering_blocks(self):
        for key, value in (("base_tree_presence", "ABSENT"), ("base_mode", "120000"),
                           ("base_mode", "100755"), ("base_mode", None),
                           ("candidate_mode", "100644")):
            with self.subTest(field=key):
                data = self.altered()
                data["records"][0][key] = value
                self.assert_blocked(data)

    def test_untracked_allowlist_is_not_treated_as_tracked(self):
        for key, value in (("base_tree_presence", "TRACKED"), ("base_mode", "100644"),
                           ("candidate_mode", "120000")):
            with self.subTest(field=key):
                data = self.altered()
                data["records"][1][key] = value
                self.assert_blocked(data)

    def test_schema_mismatch_blocks(self):
        data = self.altered()
        data["records"][0]["schema"] = "PINNED_CONTROL_BINDING_V2"
        self.assert_blocked(data)

    def test_malformed_json_and_nonfinite_numbers_block(self):
        for raw in ("", "{}", "[]", "null", "NaN", '{"context":NaN,"records":[]}',
                    "{" + "x" * 17000, None, b"{}"):
            with self.subTest(kind=type(raw).__name__):
                result = review.assess_json(raw)
                self.assertEqual(result["status"], "BLOCKED")
                self.assertIs(result["checkout_authorized"], False)

    def test_duplicate_json_keys_block(self):
        duplicate = '{"context":null,"context":null,"records":[]}'
        self.assertEqual(review.assess_json(duplicate)["status"], "BLOCKED")
        raw = json.dumps(self.original)
        changed = raw.replace('"checkout_authorized": false',
                              '"checkout_authorized": true, "checkout_authorized": false', 1)
        self.assertNotEqual(raw, changed)
        self.assertEqual(review.assess_json(changed)["status"], "BLOCKED")

    def test_default_blocks_all_unproven_paths(self):
        for path in (review.WORKFLOW_PATH, review.ALLOWLIST_PATH, "unknown/file", "", None):
            self.assertEqual(review.default_classification(path), "UNKNOWN_BLOCKED")

    def test_assessment_does_not_open_files_or_sockets(self):
        with mock.patch("builtins.open", side_effect=AssertionError("file access")), \
             mock.patch("socket.socket", side_effect=AssertionError("socket access")):
            self.assertEqual(review.assess_json(self.raw)["status"], "UNBOUND")

    def test_unavailable_git_metadata_fails_closed(self):
        # Normal CI may have networking. Test the reviewer's own failure
        # behavior instead of assuming a process-wide sandbox is installed.
        with mock.patch("subprocess.run", side_effect=OSError("unavailable")):
            self.assertFalse(review._owner_exact_head_index(".", "a" * 40))



# A separate module instance keeps owner-binding pin mutation isolated.
import importlib.util as _owner_importlib
import sys as _owner_sys
from pathlib import Path as _OwnerPath
_owner_spec = _owner_importlib.spec_from_file_location("owner_binding_test_reviewer", _OwnerPath(__file__).resolve().parents[1] / "scripts/exact_head_control_review.py")
_owner_module = _owner_importlib.module_from_spec(_owner_spec)
_owner_spec.loader.exec_module(_owner_module)
_owner_sys.modules["owner_binding_test_reviewer"] = _owner_module

class OwnerAuthorizationBindingTests(unittest.TestCase):
    def setUp(self):
        import importlib.util
        import sys
        self._json = __import__("json")
        self._hashlib = __import__("hashlib")
        self._tempfile = __import__("tempfile")
        from pathlib import Path
        self.Path = Path
        self.root = Path(__file__).resolve().parents[1]
        self.module = sys.modules["owner_binding_test_reviewer"]
        self.original_pin = self.module.OWNER_BINDING_SHA256
        self.addCleanup(setattr, self.module, "OWNER_BINDING_SHA256", self.original_pin)
        self.proposal = (self.root / self.module.OWNER_PROPOSAL_PATH).read_text(encoding="utf-8")
        self.binding = (self.root / self.module.OWNER_BINDING_PATH).read_bytes()
        self.allowlist = (self.root / self.module.ALLOWLIST_PATH).read_bytes()


    def _historical_bytes(self, rel):
        from scripts import owner_validation_authorization as auth
        result = auth._git(self.root, "cat-file", "blob", auth.INITIAL_HEAD + ":" + rel)
        self.assertEqual(result.returncode, 0)
        return result.stdout

    def _write_synthetic_index(self, root, listing):
        import os
        import stat
        import struct
        paths = [entry["path"] for entry in listing["sources"]]
        paths += [self.module.OWNER_PROPOSAL_PATH, self.module.OWNER_BINDING_PATH,
                  self.module.ALLOWLIST_PATH, self.module.OWNER_WORKFLOW_PATH,
                  "scripts/exact_head_control_review.py"]
        self.assertEqual(len(paths), len(set(paths)))
        records = []
        for rel in sorted(paths, key=os.fsencode):
            path = root / rel
            data = path.read_bytes()
            mode = 0o100755 if stat.S_IMODE(path.stat().st_mode) == 0o755 else 0o100644
            blob = self._hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).digest()
            name = os.fsencode(rel)
            record = struct.pack(">10I20sH", 0, 0, 0, 0, 0, 0, mode, 0, 0, len(data), blob, len(name)) + name + b"\0"
            records.append(record + b"\0" * (-len(record) % 8))
        data = b"DIRC" + struct.pack(">II", 2, len(records)) + b"".join(records)
        git_dir = root / ".git"
        git_dir.mkdir(exist_ok=True)
        (git_dir / "index").write_bytes(data + self._hashlib.sha1(data).digest())

    def _bytes(self, obj):
        return (self._json.dumps(obj, sort_keys=True, indent=2) + "\n").encode()

    def _bound(self, proposal=None, binding=None, allowlist=None):
        return self.module.assess_json(self.proposal if proposal is None else proposal,
                                       self.binding if binding is None else binding,
                                       self.allowlist if allowlist is None else allowlist)

    def test_matching_candidate_documents_are_not_approval(self):
        result = self._bound()
        self.assertEqual(result["status"], "UNBOUND")
        self.assertEqual(result["reason"], "INDEPENDENT_ATTESTATION_AND_HEAD_REQUIRED")
        self.assertIs(result["checkout_authorized"], False)
        self.assertEqual(result["source_count"], 20)
        self.assertIs(result["control_checkout_authorized"], False)
        self.assertIs(result["protected_zip_access_authorized"], False)
        self.assertIs(result["history_sweep_authorized"], False)
        self.assertIs(result["head_verified"], False)
        self.assertIs(result["independent_attestation_verified"], False)
        self.assertEqual(set(result["classifications"].values()), {"UNKNOWN_BLOCKED"})
        self.assertEqual(self.module.assess_json(self.proposal)["status"], "UNBOUND")
        for kwargs in ({"proposal": self.proposal + " "}, {"binding": self.binding + b" "},
                       {"allowlist": self.allowlist + b" "}):
            self.assertEqual(self._bound(**kwargs)["status"], "BLOCKED")

    def test_repinning_cannot_confer_authority_or_expand_paths(self):
        binding = self._json.loads(self.binding)
        for key in ("source_checkout_authorized", "control_checkout_authorized",
                    "protected_zip_access_authorized", "history_sweep_authorized"):
            altered = dict(binding)
            altered[key] = True
            raw = self._bytes(altered)
            self.module.OWNER_BINDING_SHA256 = self._hashlib.sha256(raw).hexdigest()
            self.assertEqual(self._bound(binding=raw)["status"], "BLOCKED")
        self.module.OWNER_BINDING_SHA256 = self.original_pin
        listing = self._json.loads(self.allowlist)
        listing["sources"][0]["path"] = "config/unapproved-source.json"
        new_allowlist = self._bytes(listing)
        altered = dict(binding)
        altered["revised_allowlist_sha256"] = self._hashlib.sha256(new_allowlist).hexdigest()
        raw = self._bytes(altered)
        self.module.OWNER_BINDING_SHA256 = self._hashlib.sha256(raw).hexdigest()
        self.assertEqual(self._bound(binding=raw, allowlist=new_allowlist)["status"], "BLOCKED")

    def test_repinning_allowlist_cannot_confer_authority(self):
        binding = self._json.loads(self.binding)
        for key in ("checkout_authorized", "separate_binding_verified"):
            listing = self._json.loads(self.allowlist)
            listing[key] = True
            allowlist = self._bytes(listing)
            altered = dict(binding)
            altered["revised_allowlist_sha256"] = self._hashlib.sha256(allowlist).hexdigest()
            raw = self._bytes(altered)
            self.module.OWNER_BINDING_SHA256 = self._hashlib.sha256(raw).hexdigest()
            self.assertEqual(self._bound(binding=raw, allowlist=allowlist)["status"], "BLOCKED")

    def test_plausible_base_oid_is_not_exact_head_proof(self):
        binding = self._json.loads(self.binding)
        binding["workflow_base_git_oid"] = "0" * 40
        raw = self._bytes(binding)
        self.module.OWNER_BINDING_SHA256 = self._hashlib.sha256(raw).hexdigest()
        result = self._bound(binding=raw)
        self.assertEqual(result["status"], "UNBOUND")
        self.assertIs(result["head_verified"], False)
        self.assertIs(result["checkout_authorized"], False)

    def test_duplicate_json_keys_and_missing_binding_fail_closed(self):
        raw = b'{"schema":"candidate-control-binding-v1","schema":"candidate-control-binding-v1"}'
        self.module.OWNER_BINDING_SHA256 = self._hashlib.sha256(raw).hexdigest()
        self.assertEqual(self._bound(binding=raw)["status"], "BLOCKED")
        self.assertEqual(self.module.assess_json(self.proposal, None, self.allowlist)["status"], "BLOCKED")

    def test_source_pin_and_filesystem_identity_are_enforced(self):
        import os
        from scripts import owner_validation_authorization as auth
        # This is specifically an immutable historical-binding integration
        # test. A source-only/shallow fixture cannot replace its pinned blobs
        # with current files or manufacture equivalent authorization evidence.
        baseline = auth._git(self.root, "cat-file", "-e", auth.INITIAL_HEAD + "^{commit}")
        if baseline.returncode != 0:
            self.skipTest("immutable historical authorization baseline is unavailable; no current-source fallback")
        with self._tempfile.TemporaryDirectory() as tmp:
            root = self.Path(tmp)
            listing = self._json.loads(self.allowlist)
            for rel in (self.module.OWNER_PROPOSAL_PATH, self.module.OWNER_BINDING_PATH,
                        self.module.ALLOWLIST_PATH, self.module.OWNER_WORKFLOW_PATH,
                        "scripts/exact_head_control_review.py"):
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                # The legacy binding is historical; exercise its exact pinned
                # files rather than treating current delegated changes as approved.
                target.write_bytes(self._historical_bytes(rel))
                target.chmod(0o644)
            for entry in listing["sources"]:
                target = root / entry["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(self._historical_bytes(entry["path"]))
                target.chmod(int(entry["mode"][-3:], 8))
            self.assertEqual(self.module.verify_owner_binding(root)["status"], "BLOCKED")
            self._write_synthetic_index(root, listing)
            verified = self.module.verify_owner_binding(root)
            self.assertEqual(verified["status"], "UNBOUND")
            self.assertIs(verified["checkout_authorized"], False)
            self.assertIs(verified["control_checkout_authorized"], False)
            self.assertIs(verified["head_verified"], False)
            self.assertIs(verified["independent_attestation_verified"], False)
            self.assertEqual(verified["staged_source_count"], 20)
            self.assertEqual(verified["staged_control_count"], 5)
            self.assertEqual(set(verified["classifications"].values()), {"UNKNOWN_BLOCKED"})
            with mock.patch.object(self.module, "_owner_exact_head_index", return_value=True), \
                 mock.patch.object(self.module, "_owner_base_workflow_matches", return_value=True):
                pinned = self.module.verify_owner_binding(root, "a" * 40)
            self.assertEqual(pinned["status"], "UNBOUND")
            self.assertTrue(pinned["head_index_matches_supplied_pin"])
            self.assertTrue(pinned["workflow_base_oid_matches"])
            self.assertFalse(pinned["head_verified"])
            self.assertFalse(pinned["checkout_authorized"])
            with mock.patch.object(self.module, "_owner_exact_head_index", return_value=False):
                self.assertEqual(self.module.verify_owner_binding(root, "a" * 40)["reason"], "HEAD_OR_INDEX_MISMATCH")
            with mock.patch.object(self.module, "_owner_exact_head_index", return_value=True), \
                 mock.patch.object(self.module, "_owner_base_workflow_matches", return_value=False):
                self.assertEqual(self.module.verify_owner_binding(root, "a" * 40)["reason"], "WORKFLOW_BASE_MISMATCH")
            workflow = root / self.module.OWNER_WORKFLOW_PATH
            workflow_original = workflow.read_bytes()
            workflow.write_bytes(workflow_original + b" ")
            self.assertEqual(self.module.verify_owner_binding(root)["status"], "BLOCKED")
            workflow.write_bytes(workflow_original)
            self.assertEqual(self.module.verify_owner_binding(root)["status"], "UNBOUND")
            index = root / ".git" / "index"
            original_index = index.read_bytes()
            wrong = bytearray(original_index)
            pin = bytes.fromhex(listing["sources"][0]["git_oid"])
            self.assertEqual(wrong.count(pin), 1)
            position = wrong.index(pin)
            wrong[position] ^= 1
            wrong[-20:] = self._hashlib.sha1(wrong[:-20]).digest()
            index.write_bytes(wrong)
            self.assertEqual(self.module.verify_owner_binding(root)["status"], "BLOCKED")
            index.write_bytes(original_index)
            self.assertEqual(self.module.verify_owner_binding(root)["status"], "UNBOUND")
            index_link = root / ".git" / "index-alias"
            os.link(index, index_link)
            self.assertEqual(self.module.verify_owner_binding(root)["status"], "BLOCKED")
            index_link.unlink()
            self.assertEqual(self.module.verify_owner_binding(root)["status"], "UNBOUND")
            target = root / listing["sources"][0]["path"]
            old = target.read_bytes()
            target.write_bytes(old + b" ")
            self.assertEqual(self.module.verify_owner_binding(root)["status"], "BLOCKED")
            target.write_bytes(old)
            self.assertEqual(self.module.verify_owner_binding(root)["status"], "UNBOUND")
            alias = root / "alias"
            os.link(target, alias)
            self.assertEqual(self.module.verify_owner_binding(root)["status"], "BLOCKED")
            alias.unlink()
            target.unlink()
            target.symlink_to(self.root / listing["sources"][0]["path"])
            self.assertEqual(self.module.verify_owner_binding(root)["status"], "BLOCKED")

    def test_validator_and_queue_observe_same_binding(self):
        import importlib.util
        import sys
        modules = []
        for name, rel in (("scripts.validate_project", "scripts/validate_project.py"),
                          ("scripts.safe_improvement_runner", "scripts/safe_improvement_runner.py")):
            spec = importlib.util.spec_from_file_location(name, self.root / rel)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            modules.append(module)
        validator, queue = modules
        self.assertEqual(len(validator.STEPS), 69)
        result = self.module.verify_owner_binding(self.root)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["reason"], "OWNER_CONTROL_PIN_MISMATCH")
        self.assertIs(result["checkout_authorized"], False)
        # The historical proposal remains unbound; the newer owner-delegated
        # bootstrap is a distinct authorization and must not be assumed here.
        with mock.patch.dict("os.environ", {"OWNER_VALIDATION_CONTEXT": ""}):
            self.assertFalse(queue._checkout_authorized())
        self.assertEqual(validator.OWNER_PROPOSAL_SHA256, queue.OWNER_PROPOSAL_SHA256)
        self.assertEqual(validator.OWNER_ORIGINAL_ALLOWLIST_SHA256, queue.OWNER_ORIGINAL_ALLOWLIST_SHA256)

    def test_each_excluded_input_must_be_absent(self):
        from scripts.protected_checkout_scope import EXCLUDED_PATHS
        self.assertEqual(self.module._PROTECTED_PATHS, EXCLUDED_PATHS)
        with self._tempfile.TemporaryDirectory() as tmp:
            root = self.Path(tmp)
            self.assertTrue(self.module.protected_zip_hidden(root))
            for rel in sorted(EXCLUDED_PATHS):
                fixture = root / rel
                fixture.parent.mkdir(parents=True, exist_ok=True)
                fixture.write_text("synthetic fixture", encoding="utf-8")
                self.assertFalse(self.module._owner_path_valid(rel))
                self.assertFalse(self.module.protected_zip_hidden(root))
                fixture.unlink()
                self.assertTrue(self.module.protected_zip_hidden(root))


class ExactHeadMetadataTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = _OwnerPath(self.temp.name)
        self.module = _owner_module
        self.git("init", "-q")
        workflow = self.root / self.module.OWNER_WORKFLOW_PATH
        workflow.parent.mkdir(parents=True)
        workflow.write_bytes(b"synthetic workflow\n")
        self.git("add", "--", self.module.OWNER_WORKFLOW_PATH)
        self.git("-c", "user.name=Synthetic Test", "-c", "user.email=test@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "synthetic base")
        self.head = self.git("rev-parse", "HEAD").decode().strip()
        self.workflow_oid = hashlib.sha1(b"blob 19\0synthetic workflow\n").hexdigest()

    def git(self, *args):
        import subprocess
        return subprocess.run(["git", *args], cwd=self.root, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout

    def test_clean_index_matches_only_the_supplied_exact_head(self):
        self.assertTrue(self.module._owner_exact_head_index(self.root, self.head))
        self.assertFalse(self.module._owner_exact_head_index(self.root, "0" * 40))
        self.assertFalse(self.module._owner_exact_head_index(self.root, self.head[:12]))
        workflow = self.root / self.module.OWNER_WORKFLOW_PATH
        workflow.write_bytes(b"changed but unstaged\n")
        # The helper deliberately makes no worktree-cleanliness claim.
        self.assertTrue(self.module._owner_exact_head_index(self.root, self.head))
        self.git("add", "--", self.module.OWNER_WORKFLOW_PATH)
        self.assertFalse(self.module._owner_exact_head_index(self.root, self.head))

    def test_named_base_workflow_oid_is_actually_compared(self):
        self.assertTrue(self.module._owner_base_workflow_matches(self.root, self.head, self.workflow_oid))
        self.assertFalse(self.module._owner_base_workflow_matches(self.root, self.head, "0" * 40))
        self.assertFalse(self.module._owner_base_workflow_matches(self.root, "0" * 40, self.workflow_oid))
        self.assertFalse(self.module._owner_base_workflow_matches(self.root, self.head[:12], self.workflow_oid))

    def test_invalid_head_is_rejected_without_running_git(self):
        with mock.patch.object(self.module, "_owner_git_metadata", side_effect=AssertionError("unexpected Git")):
            for invalid in (None, "HEAD", "a" * 12, "G" * 40):
                self.assertFalse(self.module._owner_exact_head_index(self.root, invalid))

    def test_git_metadata_drops_untrusted_git_overrides(self):
        import os
        import subprocess
        completed = subprocess.CompletedProcess(["git"], 0, stdout=b"", stderr=b"")
        with mock.patch.dict(os.environ, {"GIT_INDEX_FILE": "untrusted-index",
                                         "GIT_OBJECT_DIRECTORY": "untrusted-objects",
                                         "GIT_ALLOW_PROTOCOL": "https"}), \
             mock.patch("subprocess.run", return_value=completed) as run:
            self.module._owner_git_metadata(self.root, "rev-parse", "--verify", "HEAD")
        env = run.call_args.kwargs["env"]
        self.assertNotIn("GIT_INDEX_FILE", env)
        self.assertNotIn("GIT_OBJECT_DIRECTORY", env)
        self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "")
        self.assertEqual(env["GIT_NO_REPLACE_OBJECTS"], "1")


if __name__ == "__main__":
    unittest.main()
