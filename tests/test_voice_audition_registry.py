import hashlib, json, shutil, tempfile, unittest
from pathlib import Path
from scripts.voice_audition_registry_gate import evaluate

ROOT = Path(__file__).resolve().parents[1]


class VoiceAuditionRegistryTests(unittest.TestCase):
    def test_audio_root_must_be_unambiguous_local_relative_path_even_without_takes(
        self,
    ):
        roots = (
            "/external-fixture/audio",
            "../external-fixture",
            "C:/fixture/audio",
            "C:fixture/audio",
            r"\\server\share\audio",
            r"folder\..\external",
        )
        for value in roots:
            with self.subTest(audio_root=value), tempfile.TemporaryDirectory() as temp:
                root = self.fixture(temp)
                path = (
                    root
                    / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
                )
                reg = json.loads(path.read_text())
                reg.update(audio_root=value, takes=[])
                path.write_text(json.dumps(reg))
                report, fail = evaluate(root)
                self.assertFalse(report["ok"])
                self.assertEqual(report["state"], "BLOCKED")
                self.assertEqual(report["takes_verified"], 0)
                self.assertTrue(fail)

    def test_local_relative_audio_roots_remain_compatible_without_takes(self):
        for value in ("audio", "nested/audio", "folder with spaces/audio"):
            with self.subTest(audio_root=value), tempfile.TemporaryDirectory() as temp:
                root = self.fixture(temp)
                path = (
                    root
                    / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
                )
                reg = json.loads(path.read_text())
                reg.update(audio_root=value, takes=[])
                path.write_text(json.dumps(reg))
                report, fail = evaluate(root)
                self.assertFalse(fail)
                self.assertEqual(
                    report["state"], "FULL_CAST_IDENTITY_LOCK_AUDITIONS_PENDING"
                )
                self.assertEqual(report["takes_verified"], 0)

    def test_current_registry_preserves_identity_truth_without_audio_claim(self):
        report, fail = evaluate(ROOT)
        self.assertFalse(fail)
        self.assertEqual(report["state"], "FULL_CAST_IDENTITY_LOCK_AUDITIONS_PENDING")
        self.assertEqual(report["takes_present"], 0)
        self.assertEqual(report["verified_exact_take_roles"], [])
        self.assertEqual(report["roles"]["GOLU"], "OWNER_CONFIRMED_LOCKED")
        self.assertEqual(report["roles"]["KHATTRI"], "OWNER_CONFIRMED_LOCKED")
        self.assertEqual(report["roles"]["ROCKY"], "OWNER_LOCKED_IDENTITY_CONFIRMED")
        self.assertEqual(report["roles"]["PROFESSOR"], "OWNER_CONFIRMED_LOCKED")
        self.assertIsNone(report["final_voice_score"])
        self.assertEqual(len(report["rejected_voice_ids"]), 6)
        registry = json.loads(
            (
                ROOT
                / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
            ).read_text()
        )
        self.assertIn("full cast identity is locked", registry["truth"])
        self.assertIn("Exact takes and rights remain pending", registry["truth"])

    def fixture(self, temp, voice="voice-12"):
        root = Path(temp)
        for rel in (
            "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json",
            "toonbaazi/production/episodes/tb-s01e01/active-selection.json",
            "toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json",
        ):
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, p)
        audio = root / "toonbaazi/output/tb-s01e01/voice-auditions/khattri-01.wav"
        audio.parent.mkdir(parents=True)
        audio.write_bytes(b"RIFF-safe-test-audio")
        reg_path = (
            root
            / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
        )
        reg = json.loads(reg_path.read_text())
        reg["takes"] = [
            {
                "take_id": "khattri-01",
                "role": "KHATTRI",
                "voice_id": voice,
                "audio_path": "toonbaazi/output/tb-s01e01/voice-auditions/khattri-01.wav",
                "audio_sha256": hashlib.sha256(audio.read_bytes()).hexdigest(),
                "audio_bytes": audio.stat().st_size,
                "audition_text_sha256": hashlib.sha256(b"canonical line").hexdigest(),
                "language": "hi-IN",
                "engine": "owner-selected-provider",
                "model_or_checkpoint": "registered-voice-id",
                "settings": {"pace": "default"},
                "consent_state": "PENDING",
                "commercial_rights_state": "PENDING",
                "owner_decision": "SHORTLISTED",
            }
        ]
        reg_path.write_text(json.dumps(reg))
        return root

    def test_shortlisted_take_is_hash_and_metadata_bound_without_auto_selection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.fixture(temp)
            report, fail = evaluate(root)
        self.assertFalse(fail)
        self.assertEqual(report["state"], "AUDITIONS_VERIFIED")
        self.assertEqual(report["takes_verified"], 1)
        self.assertIsNone(report["final_voice_score"])

    def test_rejected_auto_voice_cannot_enter_registry(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.fixture(temp, voice="voice-06")
            report, fail = evaluate(root)
        self.assertTrue(any("rejected voice invalid" in x for x in fail))
        self.assertEqual(report["state"], "BLOCKED")

    def test_exact_take_selection_requires_consent_and_rights(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.fixture(temp)
            p = (
                root
                / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
            )
            x = json.loads(p.read_text())
            x["takes"][0]["owner_decision"] = "EXACT_TAKE_SELECTED"
            p.write_text(json.dumps(x))
            report, fail = evaluate(root)
        self.assertTrue(any("lacks rights/consent" in x for x in fail))
        self.assertFalse(report["ok"])
        self.assertEqual(report["verified_exact_take_roles"], [])

    def test_verified_exact_take_roles_require_active_id_and_cleared_take(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.fixture(temp, voice="voice-25")
            registry_path = (
                root
                / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
            )
            registry = json.loads(registry_path.read_text())
            take = registry["takes"][0]
            take.update(
                owner_decision="EXACT_TAKE_SELECTED",
                consent_state="VERIFIED",
                commercial_rights_state="VERIFIED",
            )
            registry["roles"]["KHATTRI"]["exact_take_id"] = take["take_id"]
            registry_path.write_text(json.dumps(registry))
            report, fail = evaluate(root)
            self.assertFalse(fail)
            self.assertTrue(report["ok"])
            self.assertEqual(report["verified_exact_take_roles"], ["KHATTRI"])

            registry["roles"]["KHATTRI"]["exact_take_id"] = None
            registry_path.write_text(json.dumps(registry))
            report, fail = evaluate(root)
            self.assertTrue(any("not bound to the role's active exact_take_id" in x for x in fail))
            self.assertEqual(report["verified_exact_take_roles"], [])

    def test_registry_inputs_reject_ambiguous_nonfinite_and_linked_json(self):
        for filename in (
            "voice-audition-registry.json",
            "active-selection.json",
            "voice-casting-lock.json",
        ):
            for kind in ("duplicate", "nan", "deep", "symlink", "oversize"):
                with self.subTest(
                    filename=filename, kind=kind
                ), tempfile.TemporaryDirectory() as temp:
                    root = self.fixture(temp)
                    path = root / "toonbaazi/production/episodes/tb-s01e01" / filename
                    raw = path.read_bytes()
                    if kind == "duplicate":
                        path.write_bytes(b'{"extra":0,"extra":1,' + raw[1:])
                    elif kind == "nan":
                        path.write_bytes(b'{"extra":NaN,' + raw[1:])
                    elif kind == "deep":
                        path.write_bytes(
                            b'{"extra":'
                            + b"[" * 1500
                            + b"0"
                            + b"]" * 1500
                            + b","
                            + raw[1:]
                        )
                    elif kind == "oversize":
                        path.write_bytes(raw + b" " * 2000001)
                    else:
                        original = root / "fixture-original.json"
                        path.rename(original)
                        path.symlink_to(original)
                    report, fail = evaluate(root)
                    self.assertFalse(report["ok"])
                    self.assertEqual(report["state"], "BLOCKED")
                    self.assertEqual(report["takes_verified"], 0)
                    self.assertIsNone(report["final_voice_score"])
                    self.assertTrue(fail)

    def test_take_metadata_requires_nonblank_text_and_integer_byte_count(self):
        cases = [
            (field, value)
            for field in (
                "take_id",
                "language",
                "engine",
                "model_or_checkpoint",
                "consent_state",
                "commercial_rights_state",
            )
            for value in (" ", "\t")
        ]
        cases += [("audio_bytes", 20.0)]
        for field, value in cases:
            with self.subTest(
                field=field, value=value
            ), tempfile.TemporaryDirectory() as temp:
                root = self.fixture(temp)
                path = (
                    root
                    / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
                )
                reg = json.loads(path.read_text())
                reg["takes"][0][field] = (
                    float(reg["takes"][0]["audio_bytes"])
                    if field == "audio_bytes"
                    else value
                )
                path.write_text(json.dumps(reg))
                report, fail = evaluate(root)
                self.assertFalse(report["ok"])
                self.assertEqual(report["state"], "BLOCKED")
                self.assertEqual(report["takes_verified"], 0)
                self.assertTrue(fail)

    def test_malformed_take_types_block_without_traceback(self):
        for field in ("role", "voice_id", "audio_sha256", "audition_text_sha256"):
            for value in (None, [], {}, True):
                with self.subTest(
                    field=field, value=value
                ), tempfile.TemporaryDirectory() as temp:
                    root = self.fixture(temp)
                    path = (
                        root
                        / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
                    )
                    reg = json.loads(path.read_text())
                    reg["takes"][0][field] = value
                    path.write_text(json.dumps(reg))
                    report, fail = evaluate(root)
                    self.assertFalse(report["ok"])
                    self.assertEqual(report["state"], "BLOCKED")
                    self.assertEqual(report["takes_verified"], 0)
                    self.assertTrue(fail)

    def test_registry_container_shapes_block_without_traceback(self):
        cases = [
            (key, value)
            for key in (
                "roles",
                "takes",
                "boundaries",
                "required_take_fields",
                "audio_root",
                "rejected_voice_ids",
                "owner_decisions",
            )
            for value in (None, True, 7)
        ]
        cases += [("roles", {"KHATTRI": None}), ("roles", {"GOLU": []})]
        for key, value in cases:
            with self.subTest(
                key=key, value=value
            ), tempfile.TemporaryDirectory() as temp:
                root = self.fixture(temp)
                path = (
                    root
                    / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
                )
                reg = json.loads(path.read_text())
                reg[key] = value
                path.write_text(json.dumps(reg))
                report, fail = evaluate(root)
                self.assertFalse(report["ok"])
                self.assertEqual(report["state"], "BLOCKED")
                self.assertEqual(report["takes_verified"], 0)
                self.assertTrue(fail)

    def test_cast_container_and_revision_aliases_block_without_traceback(self):
        cases = [
            ("voice-casting-lock.json", "cast", v)
            for v in (None, True, [], {"GOLU": None})
        ]
        cases += [("active-selection.json", "production_revision", 4.0)]
        for filename, key, value in cases:
            with self.subTest(
                filename=filename, key=key, value=value
            ), tempfile.TemporaryDirectory() as temp:
                root = self.fixture(temp)
                path = root / "toonbaazi/production/episodes/tb-s01e01" / filename
                doc = json.loads(path.read_text())
                doc[key] = value
                path.write_text(json.dumps(doc))
                report, fail = evaluate(root)
                self.assertFalse(report["ok"])
                self.assertEqual(report["state"], "BLOCKED")
                self.assertEqual(report["takes_verified"], 0)
                self.assertTrue(fail)

    def test_audio_links_and_unsafe_paths_cannot_be_verified(self):
        import os

        for kind in ("symlink", "hardlink", "linked_parent", "null_byte"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp:
                root = self.fixture(temp)
                path = (
                    root
                    / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
                )
                reg = json.loads(path.read_text())
                audio = root / reg["takes"][0]["audio_path"]
                if kind == "null_byte":
                    reg["takes"][0]["audio_path"] += "\x00"
                elif kind == "linked_parent":
                    original = root / "fixture-audio-dir"
                    audio.parent.rename(original)
                    audio.parent.symlink_to(original, target_is_directory=True)
                else:
                    original = root / "fixture-audio.wav"
                    audio.rename(original)
                    if kind == "symlink":
                        audio.symlink_to(original)
                    else:
                        os.link(original, audio)
                path.write_text(json.dumps(reg))
                report, fail = evaluate(root)
                self.assertFalse(report["ok"])
                self.assertEqual(report["state"], "BLOCKED")
                self.assertEqual(report["takes_verified"], 0)
                self.assertTrue(fail)

    def test_audio_above_existing_evidence_budget_is_held_without_modification(self):
        from scripts.v1_release_evidence import MAX_BYTES

        with tempfile.TemporaryDirectory() as temp:
            root = self.fixture(temp)
            path = (
                root
                / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
            )
            reg = json.loads(path.read_text())
            audio = root / reg["takes"][0]["audio_path"]
            with audio.open("r+b") as stream:
                stream.truncate(MAX_BYTES + 1)
            reg["takes"][0].update(
                audio_bytes=audio.stat().st_size,
                audio_sha256=hashlib.sha256(audio.read_bytes()).hexdigest(),
            )
            path.write_text(json.dumps(reg))
            before = audio.stat().st_size
            report, fail = evaluate(root)
            self.assertFalse(report["ok"])
            self.assertEqual(report["state"], "BLOCKED")
            self.assertEqual(report["takes_verified"], 0)
            self.assertTrue(fail)
            self.assertEqual(audio.stat().st_size, before)

    def test_audio_larger_than_json_cap_remains_supported_within_audio_budget(self):
        from scripts.v1_release_evidence import MAX_FILE

        with tempfile.TemporaryDirectory() as temp:
            root = self.fixture(temp)
            path = (
                root
                / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
            )
            reg = json.loads(path.read_text())
            audio = root / reg["takes"][0]["audio_path"]
            with audio.open("r+b") as stream:
                stream.truncate(MAX_FILE + 1)
            reg["takes"][0].update(
                audio_bytes=audio.stat().st_size,
                audio_sha256=hashlib.sha256(audio.read_bytes()).hexdigest(),
            )
            path.write_text(json.dumps(reg))
            report, fail = evaluate(root)
            self.assertFalse(fail)
            self.assertEqual(report["state"], "AUDITIONS_VERIFIED")
            self.assertEqual(report["takes_verified"], 1)
            self.assertIsNone(report["final_voice_score"])

    def test_matching_invalid_candidate_hashes_never_prove_binding(self):
        for value in (None, "", " ", "not-a-sha256", True, [], {}, "f" * 63):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as temp:
                root = self.fixture(temp)
                folder = root / "toonbaazi/production/episodes/tb-s01e01"
                for filename, key in (
                    ("voice-audition-registry.json", "candidate_sha256"),
                    ("active-selection.json", "active_script_sha256"),
                ):
                    path = folder / filename
                    doc = json.loads(path.read_text())
                    doc[key] = value
                    path.write_text(json.dumps(doc))
                report, fail = evaluate(root)
                self.assertFalse(report["ok"])
                self.assertEqual(report["state"], "BLOCKED")
                self.assertEqual(report["takes_verified"], 0)
                self.assertTrue(fail)

    def test_matching_empty_identity_references_are_not_identity_locks(self):
        for role in ("GOLU", "KHATTRI", "ROCKY", "PROFESSOR"):
            for value in (None, "", " "):
                with self.subTest(
                    role=role, value=value
                ), tempfile.TemporaryDirectory() as temp:
                    root = self.fixture(temp)
                    folder = root / "toonbaazi/production/episodes/tb-s01e01"
                    path = folder / "voice-audition-registry.json"
                    reg = json.loads(path.read_text())
                    reg["roles"][role]["identity_voice_id"] = value
                    path.write_text(json.dumps(reg))
                    path = folder / "voice-casting-lock.json"
                    cast = json.loads(path.read_text())
                    cast["cast"][role]["voice_id"] = value
                    path.write_text(json.dumps(cast))
                    report, fail = evaluate(root)
                    self.assertFalse(report["ok"])
                    self.assertEqual(report["state"], "BLOCKED")
                    self.assertEqual(report["takes_verified"], 0)
                    self.assertTrue(fail)

    def test_exact_take_cannot_silently_swap_locked_speaker_identity(self):
        for role in ("GOLU", "KHATTRI", "ROCKY"):
            for matching in (False, True):
                with self.subTest(
                    role=role, matching=matching
                ), tempfile.TemporaryDirectory() as temp:
                    root = self.fixture(temp)
                    folder = root / "toonbaazi/production/episodes/tb-s01e01"
                    path = folder / "voice-audition-registry.json"
                    reg = json.loads(path.read_text())
                    identity = reg["roles"][role]["identity_voice_id"]
                    reg["takes"][0].update(
                        role=role,
                        voice_id=identity if matching else "voice-99",
                        owner_decision="EXACT_TAKE_SELECTED",
                        consent_state="VERIFIED",
                        commercial_rights_state="VERIFIED",
                    )
                    reg["roles"][role]["exact_take_id"] = reg["takes"][0]["take_id"]
                    path.write_text(json.dumps(reg))
                    report, fail = evaluate(root)
                    self.assertEqual(report["ok"], matching)
                    self.assertEqual(bool(fail), not matching)
                    self.assertIsNone(report["final_voice_score"])


if __name__ == "__main__":
    unittest.main()
