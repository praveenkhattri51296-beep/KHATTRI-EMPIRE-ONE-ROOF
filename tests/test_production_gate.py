import hashlib
import importlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.production_gate import evaluate

ROOT = Path(__file__).resolve().parents[1]


class ProductionGateTests(unittest.TestCase):
    def _owner_receipt_fixture(self, root):
        contract = json.loads(
            (ROOT / "toonbaazi/production/receipt-contract.json").read_text()
        )
        target = root / "toonbaazi/production/receipt-contract.json"
        target.parent.mkdir(parents=True)
        target.write_text(json.dumps(contract))
        evidence = root / contract["evidence_directory"]
        evidence.mkdir(parents=True)
        path = evidence / "owner-approval.json"
        receipt = {
            "schema": 1,
            "episode": contract["episode"],
            **{
                key: True
                for key in contract["receipts"]["owner-approval.json"]["required_true"]
            },
        }
        path.write_text(json.dumps(receipt))
        return path, receipt

    def test_invalid_production_contract_returns_blocked_without_traceback(self):
        for kind in (
            "missing",
            "invalid_json",
            "null",
            "empty",
            "null_receipts",
            "null_spec",
            "null_required",
            "null_directory",
        ):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                self._owner_receipt_fixture(root)
                path = root / "toonbaazi/production/receipt-contract.json"
                contract = json.loads(path.read_text())
                if kind == "missing":
                    path.unlink()
                elif kind == "invalid_json":
                    path.write_bytes(b"{broken")
                elif kind == "null":
                    path.write_bytes(b"null")
                elif kind == "empty":
                    path.write_bytes(b"{}")
                else:
                    if kind == "null_receipts":
                        contract["receipts"] = None
                    elif kind == "null_spec":
                        contract["receipts"]["owner-approval.json"] = None
                    elif kind == "null_required":
                        contract["receipts"]["owner-approval.json"][
                            "required_true"
                        ] = None
                    elif kind == "null_directory":
                        contract["evidence_directory"] = None
                    path.write_text(json.dumps(contract))
                report, failures = evaluate(root)
                self.assertTrue(failures)
                self.assertEqual(report["overall"], "BLOCKED")
                self.assertFalse(report["release_ready"])
                self.assertFalse(any(report["boundaries"].values()))

    def test_contract_paths_cannot_escape_local_evidence_tree(self):
        values = (
            "/synthetic-production-evidence",
            "../synthetic-production-evidence",
            "C:/synthetic/evidence",
            "C:synthetic/evidence",
            r"\\server\synthetic\evidence",
            r"folder\..\synthetic",
        )
        for field in ("evidence_directory", "receipt_filename"):
            for value in values:
                with self.subTest(
                    field=field, value=value
                ), tempfile.TemporaryDirectory() as temp:
                    root = Path(temp)
                    self._owner_receipt_fixture(root)
                    path = root / "toonbaazi/production/receipt-contract.json"
                    contract = json.loads(path.read_text())
                    if field == "evidence_directory":
                        contract[field] = value
                    else:
                        contract["receipts"][value] = contract["receipts"].pop(
                            "owner-approval.json"
                        )
                    path.write_text(json.dumps(contract))
                    report, failures = evaluate(root)
                    self.assertTrue(failures)
                    self.assertEqual(report["overall"], "BLOCKED")
                    self.assertEqual(report["receipts"], {})
                    self.assertFalse(report["release_ready"])
                    self.assertFalse(any(report["boundaries"].values()))

    def test_alternate_local_evidence_directories_keep_pending_boundaries(self):
        for value in (
            "local-evidence",
            "folder with spaces/evidence",
            "evidence/subtree",
        ):
            with self.subTest(directory=value), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                receipt_path, _ = self._owner_receipt_fixture(root)
                path = root / "toonbaazi/production/receipt-contract.json"
                contract = json.loads(path.read_text())
                contract["evidence_directory"] = value
                path.write_text(json.dumps(contract))
                destination = root / value
                destination.mkdir(parents=True)
                shutil.copyfile(receipt_path, destination / "owner-approval.json")
                report, failures = evaluate(root)
                self.assertFalse(failures)
                self.assertEqual(report["overall"], "PENDING")
                self.assertEqual(
                    report["counts"], {"verified": 1, "pending": 6, "blocked": 0}
                )
                self.assertFalse(report["release_ready"])
                self.assertFalse(any(report["boundaries"].values()))

    def test_linked_evidence_directory_is_not_missing_evidence(self):
        for dangling in (False, True):
            with self.subTest(dangling=dangling), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                self._owner_receipt_fixture(root)
                contract_path = root / "toonbaazi/production/receipt-contract.json"
                contract = json.loads(contract_path.read_text())
                contract["evidence_directory"] = "linked-evidence/subdir"
                contract_path.write_text(json.dumps(contract))
                destination = root / "synthetic-destination"
                if not dangling:
                    destination.mkdir()
                (root / "linked-evidence").symlink_to(
                    destination, target_is_directory=True
                )
                report, failures = evaluate(root)
                self.assertTrue(failures)
                self.assertEqual(report["overall"], "BLOCKED")
                self.assertEqual(report["receipts"], {})
                self.assertFalse(report["release_ready"])
                self.assertFalse(any(report["boundaries"].values()))

    def test_specialist_dispatch_preserves_each_independent_gate(self):
        gates = {
            "originality-review.json": "evaluate_originality",
            "animatic-qc.json": "evaluate_animatic_qc",
            "table-read.json": "evaluate_table_read",
            "platform-policy-review.json": "evaluate_platform_policy",
            "rights-clearance.json": "evaluate_rights",
        }
        for filename, function in gates.items():
            for state, detail_failures in (
                ("VERIFIED", []),
                ("PENDING", []),
                ("VERIFIED", ["synthetic review failure"]),
            ):
                with self.subTest(
                    filename=filename, state=state, failures=detail_failures
                ), tempfile.TemporaryDirectory() as temp:
                    root = Path(temp)
                    owner_path, _ = self._owner_receipt_fixture(root)
                    contract = json.loads(
                        (
                            root / "toonbaazi/production/receipt-contract.json"
                        ).read_text()
                    )
                    receipt = {
                        "schema": 1,
                        "episode": contract["episode"],
                        **{
                            key: True
                            for key in contract["receipts"][filename]["required_true"]
                        },
                    }
                    (owner_path.parent / filename).write_text(json.dumps(receipt))
                    with patch(
                        "scripts.production_gate." + function,
                        return_value=({"state": state}, detail_failures),
                    ) as specialist:
                        report, failures = evaluate(root)
                    specialist.assert_called_once_with(root)
                    expected = state == "VERIFIED" and not detail_failures
                    self.assertEqual(report["receipts"][filename]["passed"], expected)
                    self.assertEqual(bool(failures), not expected)
                    self.assertFalse(report["release_ready"])
                    self.assertFalse(any(report["boundaries"].values()))

    def test_missing_specialist_authority_blocks_instead_of_crashing(self):
        for filename in (
            "originality-review.json",
            "animatic-qc.json",
            "table-read.json",
            "platform-policy-review.json",
            "rights-clearance.json",
        ):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                owner_path, _ = self._owner_receipt_fixture(root)
                contract = json.loads(
                    (root / "toonbaazi/production/receipt-contract.json").read_text()
                )
                receipt = {
                    "schema": 1,
                    "episode": contract["episode"],
                    **{
                        key: True
                        for key in contract["receipts"][filename]["required_true"]
                    },
                }
                (owner_path.parent / filename).write_text(json.dumps(receipt))
                report, failures = evaluate(root)
                self.assertTrue(failures)
                self.assertEqual(report["receipts"][filename]["state"], "BLOCKED")
                self.assertFalse(report["release_ready"])
                self.assertNotIn(str(root), json.dumps(report))
                self.assertFalse(any(report["boundaries"].values()))

    def test_contract_requires_exact_version_and_all_receipts_policy(self):
        for field, value in (
            ("version", True),
            ("version", 1.0),
            ("version", 2),
            ("version", None),
            ("release_requires_all", False),
            ("release_requires_all", 1),
            ("release_requires_all", None),
        ):
            with self.subTest(
                field=field, value=value
            ), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                self._owner_receipt_fixture(root)
                path = root / "toonbaazi/production/receipt-contract.json"
                contract = json.loads(path.read_text())
                contract[field] = value
                path.write_text(json.dumps(contract))
                report, failures = evaluate(root)
                self.assertTrue(failures)
                self.assertEqual(report["overall"], "BLOCKED")
                self.assertEqual(report["receipts"], {})
                self.assertFalse(report["release_ready"])
                self.assertFalse(any(report["boundaries"].values()))

    def test_receipt_contract_cannot_silently_drop_required_gate(self):
        for mode in ("missing", "renamed", "extra"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                self._owner_receipt_fixture(root)
                path = root / "toonbaazi/production/receipt-contract.json"
                contract = json.loads(path.read_text())
                if mode == "missing":
                    del contract["receipts"]["rights-clearance.json"]
                elif mode == "renamed":
                    contract["receipts"]["renamed-rights.json"] = contract[
                        "receipts"
                    ].pop("rights-clearance.json")
                else:
                    contract["receipts"]["extra-receipt.json"] = {
                        "required_true": ["approved"]
                    }
                path.write_text(json.dumps(contract))
                report, failures = evaluate(root)
                self.assertTrue(failures)
                self.assertEqual(report["overall"], "BLOCKED")
                self.assertEqual(report["receipts"], {})
                self.assertFalse(report["release_ready"])
                self.assertFalse(any(report["boundaries"].values()))

    def test_specialist_loaders_share_strict_object_boundaries(self):
        modules = (
            "originality_review_gate",
            "animatic_qc_review_gate",
            "platform_policy_review_gate",
            "table_read_review_gate",
        )
        malformed = (
            b"null",
            b"[]",
            b'{"approved":true,"approved":false}',
            b'{"score":NaN}',
            b'{"score":1e999}',
        )
        for name in modules:
            module = importlib.import_module("scripts." + name)
            with self.subTest(module=name), tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / "synthetic.json"
                for content in malformed:
                    with self.subTest(content=content):
                        path.write_bytes(content)
                        with self.assertRaises(ValueError):
                            module.load(path)
                path.write_text('{"synthetic":true}')
                self.assertEqual(module.load(path), {"synthetic": True})
                link = Path(temp) / "linked.json"
                link.symlink_to(path)
                with self.assertRaises((OSError, ValueError)):
                    module.load(link)

    def test_specialist_privacy_walks_share_nonrecursive_behavior(self):
        functions = {
            "originality_review_gate": "keys",
            "animatic_qc_review_gate": "private_keys",
            "platform_policy_review_gate": "forbidden_keys",
            "table_read_review_gate": "forbidden",
        }
        leaf = {"token": "synthetic", "approved": True}
        nested = leaf
        for _ in range(2000):
            nested = {"branch": [nested]}
        for name, function in functions.items():
            with self.subTest(module=name):
                walk = getattr(importlib.import_module("scripts." + name), function)
                self.assertEqual(walk(nested, {"token", "credentials"}), {"token"})
                self.assertEqual(
                    walk({"ordinary": [None, 1, "token"]}, {"token"}), set()
                )
                current = nested
                for _ in range(2000):
                    current = current["branch"][0]
                self.assertIs(current, leaf)
                self.assertEqual(leaf, {"token": "synthetic", "approved": True})

    def test_specialist_unsafe_receipt_presence_is_not_pending(self):
        contracts = {
            "originality_review_gate": "originality-review-contract.json",
            "animatic_qc_review_gate": "animatic-qc-review-contract.json",
            "platform_policy_review_gate": "platform-policy-review-contract.json",
            "table_read_review_gate": "table-read-review-contract.json",
        }
        for name, filename in contracts.items():
            module = importlib.import_module("scripts." + name)
            for kind in ("directory", "dangling_link"):
                with self.subTest(
                    module=name, kind=kind
                ), tempfile.TemporaryDirectory() as temp:
                    root = Path(temp)
                    rel = "toonbaazi/production/" + filename
                    contract = json.loads((ROOT / rel).read_text())
                    inputs = [rel] + [
                        contract[key]
                        for key in (
                            "candidate_source",
                            "plan_path",
                            "review_packet_path",
                            "packet_path",
                        )
                        if key in contract
                    ]
                    for relative in inputs:
                        target = root / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(ROOT / relative, target)
                    pending, failures = module.evaluate(root)
                    self.assertFalse(failures)
                    self.assertFalse(pending["present"])
                    path = root / contract["receipt_path"]
                    path.parent.mkdir(parents=True, exist_ok=True)
                    if kind == "directory":
                        path.mkdir()
                    else:
                        path.symlink_to(root / "synthetic-absent")
                    report, failures = module.evaluate(root)
                    self.assertTrue(failures)
                    self.assertEqual(report["state"], "BLOCKED")
                    self.assertTrue(report["present"])
                    self.assertFalse(report["publish_authorized"])

    def test_nested_private_fields_never_mark_receipt_verified(self):
        for key in (
            "token",
            "credentials",
            "passphrase",
            "private_conversation",
            "personal_filename",
        ):
            for depth in (1, 4, 12):
                with self.subTest(
                    key=key, depth=depth
                ), tempfile.TemporaryDirectory() as temp:
                    root = Path(temp)
                    path, receipt = self._owner_receipt_fixture(root)
                    nested = {key: "synthetic-private-marker"}
                    for _ in range(depth):
                        nested = {"nested": [nested]}
                    receipt["review_notes"] = nested
                    path.write_text(json.dumps(receipt))
                    report, failures = evaluate(root)
                    self.assertTrue(failures)
                    self.assertEqual(
                        report["receipts"]["owner-approval.json"]["state"], "BLOCKED"
                    )
                    self.assertFalse(report["release_ready"])
                    self.assertNotIn("synthetic-private-marker", json.dumps(report))
                    self.assertFalse(any(report["boundaries"].values()))

    def test_existing_unsafe_receipt_is_blocked_not_missing(self):
        for kind in ("directory", "dangling_symlink"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                path, _ = self._owner_receipt_fixture(root)
                path.unlink()
                if kind == "directory":
                    path.mkdir()
                else:
                    path.symlink_to(root / "nonexistent-fixture")
                report, failures = evaluate(root)
                self.assertTrue(failures)
                self.assertEqual(
                    report["receipts"]["owner-approval.json"]["state"], "BLOCKED"
                )
                self.assertTrue(report["receipts"]["owner-approval.json"]["present"])
                self.assertFalse(report["release_ready"])

    def test_outer_gate_blocks_unsafe_owner_receipts_before_marking_verified(self):
        import os

        kinds = (
            "boolean_schema",
            "float_schema",
            "null",
            "array",
            "duplicate",
            "nan",
            "overflow",
            "deep",
            "symlink",
            "hardlink",
            "oversize",
            "invalid_utf8",
        )
        for kind in kinds:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                path, receipt = self._owner_receipt_fixture(root)
                if kind == "boolean_schema":
                    receipt["schema"] = True
                if kind == "float_schema":
                    receipt["schema"] = 1.0
                raw = json.dumps(receipt).encode()
                if kind == "null":
                    raw = b"null"
                elif kind == "array":
                    raw = b"[]"
                elif kind == "duplicate":
                    raw = b'{"schema":0,' + raw[1:]
                elif kind == "nan":
                    raw = b'{"extra":NaN,' + raw[1:]
                elif kind == "overflow":
                    raw = b'{"extra":1e999,' + raw[1:]
                elif kind == "deep":
                    raw = (
                        b'{"extra":' + b"[" * 1500 + b"0" + b"]" * 1500 + b"," + raw[1:]
                    )
                elif kind == "oversize":
                    raw += b" " * 2000001
                elif kind == "invalid_utf8":
                    raw = b"\xff"
                path.write_bytes(raw)
                if kind in ("symlink", "hardlink"):
                    original = root / "synthetic-owner-receipt.json"
                    path.rename(original)
                    if kind == "symlink":
                        path.symlink_to(original)
                    else:
                        os.link(original, path)
                report, failures = evaluate(root)
                self.assertTrue(failures)
                self.assertFalse(report["release_ready"])
                self.assertEqual(
                    report["receipts"]["owner-approval.json"]["state"], "BLOCKED"
                )
                self.assertFalse(any(report["boundaries"].values()))

    def test_repository_without_receipts_is_pending_not_falsely_ready(self):
        report, failures = evaluate(ROOT)
        self.assertFalse(failures)
        self.assertEqual(report["overall"], "PENDING")
        self.assertFalse(report["release_ready"])
        # Receipt 0d94940 (platform-policy-review) shipped with PR606: the
        # expected set is verified=1 / pending=6 / blocked=0 from here on.
        self.assertEqual(report["counts"], {"verified": 1, "pending": 6, "blocked": 0})
        self.assertFalse(any(report["boundaries"].values()))

    def test_complete_privacy_minimal_receipts_can_pass(self):
        contract = json.loads(
            (ROOT / "toonbaazi/production/receipt-contract.json").read_text(
                encoding="utf-8"
            )
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            contract_path = root / "toonbaazi/production/receipt-contract.json"
            contract_path.parent.mkdir(parents=True)
            contract_path.write_text(json.dumps(contract), encoding="utf-8")
            evidence = root / contract["evidence_directory"]
            evidence.mkdir(parents=True)
            rights_contract = (
                root / "toonbaazi/production/rights-clearance-contract.json"
            )
            rights_contract.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(
                ROOT / "toonbaazi/production/rights-clearance-contract.json",
                rights_contract,
            )
            originality_contract = (
                root / "toonbaazi/production/originality-review-contract.json"
            )
            shutil.copy2(
                ROOT / "toonbaazi/production/originality-review-contract.json",
                originality_contract,
            )
            policy_contract = (
                root / "toonbaazi/production/platform-policy-review-contract.json"
            )
            shutil.copy2(
                ROOT / "toonbaazi/production/platform-policy-review-contract.json",
                policy_contract,
            )
            table_contract = (
                root / "toonbaazi/production/table-read-review-contract.json"
            )
            shutil.copy2(
                ROOT / "toonbaazi/production/table-read-review-contract.json",
                table_contract,
            )
            animatic_contract = (
                root / "toonbaazi/production/animatic-qc-review-contract.json"
            )
            shutil.copy2(
                ROOT / "toonbaazi/production/animatic-qc-review-contract.json",
                animatic_contract,
            )
            selection = (
                root / "toonbaazi/production/episodes/tb-s01e01/active-selection.json"
            )
            selection.parent.mkdir(parents=True)
            shutil.copy2(
                ROOT / "toonbaazi/production/episodes/tb-s01e01/active-selection.json",
                selection,
            )
            table_packet = (
                root
                / "toonbaazi/production/episodes/tb-s01e01/active-table-read-packet.json"
            )
            shutil.copy2(
                ROOT
                / "toonbaazi/production/episodes/tb-s01e01/active-table-read-packet.json",
                table_packet,
            )
            animatic_plan = (
                root
                / "toonbaazi/production/episodes/tb-s01e01/active-animatic-plan.json"
            )
            shutil.copy2(
                ROOT
                / "toonbaazi/production/episodes/tb-s01e01/active-animatic-plan.json",
                animatic_plan,
            )
            animatic_packet = (
                root
                / "toonbaazi/production/episodes/tb-s01e01/active-animatic-retention-packet.json"
            )
            shutil.copy2(
                ROOT
                / "toonbaazi/production/episodes/tb-s01e01/active-animatic-retention-packet.json",
                animatic_packet,
            )
            for filename, spec in contract["receipts"].items():
                receipt = {
                    "schema": 1,
                    "episode": "tb-s01e01",
                    **{key: True for key in spec["required_true"]},
                }
                (evidence / filename).write_text(json.dumps(receipt), encoding="utf-8")
            animatic = json.loads((evidence / "animatic-qc.json").read_text())
            ac = json.loads(animatic_contract.read_text())
            plan = json.loads(animatic_plan.read_text())
            render = evidence / "animatic/review.mp4"
            render.parent.mkdir()
            render.write_bytes(b"rendered animatic fixture")
            animatic.update(
                {
                    "candidate_sha256": json.loads(selection.read_text())[
                        "active_script_sha256"
                    ],
                    "production_revision": 4,
                    "plan_sha256": hashlib.sha256(
                        animatic_plan.read_bytes()
                    ).hexdigest(),
                    "review_packet_sha256": hashlib.sha256(
                        animatic_packet.read_bytes()
                    ).hexdigest(),
                    "render_path": str(render.relative_to(root)).replace("\\", "/"),
                    "render_sha256": hashlib.sha256(render.read_bytes()).hexdigest(),
                    "render_bytes": render.stat().st_size,
                    "runtime_seconds": 510,
                    "mobile_viewport_width": 360,
                    "human_reviewer": {
                        "watched_full_runtime": True,
                        "role": "animatic_qc_reviewer",
                        "evidence_reference": "animatic-review-ref",
                        "device_class": "phone",
                    },
                    "review_passes": {
                        key: "PASS" for key in ac["required_review_passes"]
                    },
                    "shot_results": [
                        {
                            "shot_id": shot["id"],
                            "render_observed": True,
                            "result": "PASS",
                            "mobile_legibility": "PASS",
                            "story_clarity": "PASS",
                            "pacing": "PASS",
                            "notes_reference": "note-" + shot["id"],
                        }
                        for shot in plan["shots"]
                    ],
                    "dead_zone_ranges": [],
                    "mobile_text_failures": [],
                }
            )
            (evidence / "animatic-qc.json").write_text(
                json.dumps(animatic), encoding="utf-8"
            )
            table = json.loads((evidence / "table-read.json").read_text())
            tc = json.loads(table_contract.read_text())
            packet = json.loads(table_packet.read_text())
            recording = evidence / "table-read/session.wav"
            recording.parent.mkdir()
            recording.write_bytes(b"consented full table read")
            table.update(
                {
                    "candidate_sha256": json.loads(selection.read_text())[
                        "active_script_sha256"
                    ],
                    "production_revision": 4,
                    "packet_sha256": hashlib.sha256(
                        table_packet.read_bytes()
                    ).hexdigest(),
                    "session_recording_path": str(recording.relative_to(root)).replace(
                        "\\", "/"
                    ),
                    "session_recording_sha256": hashlib.sha256(
                        recording.read_bytes()
                    ).hexdigest(),
                    "session_recording_bytes": recording.stat().st_size,
                    "speaker_consents": [
                        {
                            "speaker": speaker,
                            "consent_verified": True,
                            "scope": "internal_table_read",
                            "evidence_reference": "consent-" + speaker.lower(),
                        }
                        for speaker in tc["required_speakers"]
                    ],
                    "human_listener": {
                        "listened_full_session": True,
                        "role": "table_read_reviewer",
                        "evidence_reference": "listen-ref",
                    },
                    "cue_results": [
                        {
                            "cue_id": cue["id"],
                            "result": "PASS",
                            "human_listened": True,
                            "notes_reference": "note-" + cue["id"],
                        }
                        for scene in packet["scenes"]
                        for cue in scene["cues"]
                    ],
                    "revision_decision": "LOCK_CURRENT",
                }
            )
            (evidence / "table-read.json").write_text(
                json.dumps(table), encoding="utf-8"
            )
            originality = json.loads((evidence / "originality-review.json").read_text())
            originality.update(
                {
                    "candidate_sha256": json.loads(selection.read_text())[
                        "active_script_sha256"
                    ],
                    "reviewer": {
                        "human_independent": True,
                        "is_owner": False,
                        "is_author": False,
                        "conflict_disclosed": True,
                        "reviewer_role": "independent_originality_reviewer",
                        "evidence_reference": "owner-vault-review-ref",
                    },
                    "methods": {
                        key: "PASS"
                        for key in json.loads(originality_contract.read_text())[
                            "required_methods"
                        ]
                    },
                    "findings": [],
                    "conclusion": "PASS",
                }
            )
            (evidence / "originality-review.json").write_text(
                json.dumps(originality), encoding="utf-8"
            )
            policy = json.loads((evidence / "platform-policy-review.json").read_text())
            pc = json.loads(policy_contract.read_text())
            policy.update(
                {
                    "candidate_sha256": json.loads(selection.read_text())[
                        "active_script_sha256"
                    ],
                    "sources": [
                        {
                            "topic": topic,
                            "url": "https://support.google.com/youtube/answer/"
                            + str(1000 + i),
                            "title": topic,
                            "checked_at": "2026-11-13T00:00:00Z",
                            "evidence_reference": "policy-ref-" + str(i),
                        }
                        for i, topic in enumerate(pc["required_source_topics"])
                    ],
                    "assessments": {key: "PASS" for key in pc["required_assessments"]},
                    "conflicts": [],
                    "conclusion": "PASS",
                }
            )
            (evidence / "platform-policy-review.json").write_text(
                json.dumps(policy), encoding="utf-8"
            )
            categories = ["script", "visuals", "voices", "music", "sfx", "thumbnail"]
            assets = []
            items = []
            for category in categories:
                asset_id = category + "-01"
                asset_hash = hashlib.sha256(asset_id.encode()).hexdigest()
                assets.append(
                    {"asset_id": asset_id, "category": category, "sha256": asset_hash}
                )
                basis = {
                    "script": "owner_original",
                    "visuals": "owner_original",
                    "voices": "performer_consent",
                    "music": "owner_original",
                    "sfx": "recorded_original",
                    "thumbnail": "owner_original",
                }[category]
                item = {
                    "asset_id": asset_id,
                    "category": category,
                    "sha256": asset_hash,
                    "basis": basis,
                    "evidence_reference": "vault-ref-" + category,
                    "commercial_youtube": True,
                    "intended_territory_covered": True,
                    "derivative_use_allowed": True,
                    "checked_at": "2026-11-13T00:00:00Z",
                    "verifier_role": "policy_rights_reviewer",
                }
                if category == "voices":
                    item.update(
                        {
                            "exact_take_id": "take-01",
                            "performer_or_model_identity_reference": "identity-ref",
                            "consent_or_model_license_reference": "consent-ref",
                            "reference_voice_consent_required": False,
                            "reference_voice_consent_verified": False,
                        }
                    )
                items.append(item)
            inventory = evidence / "final-inventory.json"
            inventory.write_text(json.dumps({"assets": assets}), encoding="utf-8")
            rights = json.loads((evidence / "rights-clearance.json").read_text())
            rights.update(
                {
                    "candidate_sha256": json.loads(selection.read_text())[
                        "active_script_sha256"
                    ],
                    "categories": {c: True for c in categories},
                    "final_inventory_path": str(inventory.relative_to(root)).replace(
                        "\\", "/"
                    ),
                    "final_inventory_sha256": hashlib.sha256(
                        inventory.read_bytes()
                    ).hexdigest(),
                    "items": items,
                }
            )
            (evidence / "rights-clearance.json").write_text(
                json.dumps(rights), encoding="utf-8"
            )
            report, failures = evaluate(root)
        self.assertFalse(failures)
        self.assertTrue(report["release_ready"])
        self.assertEqual(report["counts"]["verified"], 7)

    def test_false_or_private_receipt_blocks(self):
        contract = json.loads(
            (ROOT / "toonbaazi/production/receipt-contract.json").read_text(
                encoding="utf-8"
            )
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            contract_path = root / "toonbaazi/production/receipt-contract.json"
            contract_path.parent.mkdir(parents=True)
            contract_path.write_text(json.dumps(contract), encoding="utf-8")
            evidence = root / contract["evidence_directory"]
            evidence.mkdir(parents=True)
            (evidence / "owner-approval.json").write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "episode": "tb-s01e01",
                        "story_approved": False,
                        "final_render_approved": False,
                        "publish_approved": False,
                        "token": "forbidden",
                    }
                ),
                encoding="utf-8",
            )
            report, failures = evaluate(root)
        self.assertTrue(failures)
        self.assertEqual(report["overall"], "BLOCKED")
        self.assertFalse(report["release_ready"])


if __name__ == "__main__":
    unittest.main()
