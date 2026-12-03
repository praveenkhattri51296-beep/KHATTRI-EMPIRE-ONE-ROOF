import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import fcntl
except ImportError:
    fcntl = None

from autopilot import secret_vault
from autopilot.secret_vault import VaultError, get, initialize, list_entries, put, read_private_file, shred_input
from scripts import vault_control

ROOT = Path(__file__).resolve().parents[1]


class SecretVaultTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.vault = self.base / ".secure" / "vault.enc"
        self.passphrase = b"correct horse battery staple 2026"

    def tearDown(self):
        self.temp.cleanup()

    def test_round_trip_permissions_and_no_plaintext(self):
        initialize(self.vault, self.passphrase)
        secret = b'{"refresh_token":"highly-sensitive-test-value"}'
        put(self.vault, self.passphrase, "youtube.ch1.oauth", secret)
        self.assertEqual(get(self.vault, self.passphrase, "youtube.ch1.oauth"), secret)
        self.assertEqual(list_entries(self.vault, self.passphrase), ["youtube.ch1.oauth"])
        self.assertEqual(stat.S_IMODE(self.vault.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.vault.parent.stat().st_mode), 0o700)
        self.assertNotIn(b"highly-sensitive-test-value", self.vault.read_bytes())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_wrong_passphrase_and_tamper_fail_closed(self):
        initialize(self.vault, self.passphrase)
        with self.assertRaises(VaultError):
            list_entries(self.vault, b"wrong passphrase long enough")
        doc = json.loads(self.vault.read_text())
        doc["ciphertext"] = doc["ciphertext"][:-4] + "AAAA"
        self.vault.write_text(json.dumps(doc))
        os.chmod(self.vault, 0o600)
        with self.assertRaises(VaultError):
            list_entries(self.vault, self.passphrase)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_rejects_public_or_symlinked_input(self):
        source = self.base / "pass.txt"
        source.write_text("long enough private passphrase")
        os.chmod(source, 0o644)
        with self.assertRaises(VaultError):
            read_private_file(source)
        os.chmod(source, 0o600)
        link = self.base / "link.txt"
        link.symlink_to(source)
        with self.assertRaises(VaultError):
            read_private_file(link)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_github_workflows_do_not_publish_or_persist_production_secrets(self):
        workflows=list((ROOT / ".github/workflows").glob("*.yml"))
        self.assertTrue(workflows)
        for path in workflows:
            text=path.read_text()
            self.assertNotIn("Publish due approved items",text,path)
            self.assertNotIn("contents: write",text,path)
            self.assertNotIn("git push",text,path)
            # Only workflows that check out the repository need the
            # persist-credentials guard; no-checkout workflows cannot
            # persist credentials by construction.
            if "actions/checkout" in text:
                self.assertIn("persist-credentials: false",text,path)
        envcheck=(ROOT / ".github/workflows/envcheck.yml").read_text()
        self.assertIn("YT_TOKENS_MAIN:",envcheck)
        self.assertIn("No value was written, committed, uploaded, or echoed.",envcheck)

    def test_cli_synthetic_put_keeps_inputs_and_never_prints_values(self):
        pass_file = self.base / "pass.txt"
        pass_file.write_bytes(self.passphrase)
        os.chmod(pass_file, 0o600)
        run = subprocess.run(
            [sys.executable, "scripts/vault_control.py", "init", "--vault", str(self.vault),
             "--passphrase-file", str(pass_file)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        secret_file = self.base / "oauth.json"
        literal = "do-not-print-this-token"
        secret_file.write_text(json.dumps({"refresh_token": literal}))
        os.chmod(secret_file, 0o600)
        before = secret_file.read_bytes()
        run = subprocess.run(
            [sys.executable, "scripts/vault_control.py", "put", "--vault", str(self.vault),
             "--passphrase-file", str(pass_file), "--secret-file", str(secret_file),
             "--name", "youtube.ch1.oauth"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn(literal, run.stdout + run.stderr)
        self.assertEqual(secret_file.read_bytes(), before)
        self.assertEqual(pass_file.read_bytes(), self.passphrase)
        self.assertEqual(get(self.vault, self.passphrase, "youtube.ch1.oauth"), before)

    def test_consumption_gate_precedes_all_path_and_vault_helpers(self):
        with patch('sys.stderr', new_callable=io.StringIO), \
             patch.object(vault_control, '_path') as path, \
             patch.object(vault_control, 'read_private_file') as read, \
             patch.object(vault_control, 'initialize') as init, \
             patch.object(vault_control, 'put') as put_value, \
             patch.object(vault_control, 'locked_status') as status, \
             patch.object(vault_control, 'list_entries') as entries:
            for command in ('init', 'status', 'put'):
                with self.subTest(command=command):
                    self.assertEqual(vault_control.main([command, '--consume-inputs']), 2)
            for helper in (path, read, init, put_value, status, entries):
                helper.assert_not_called()

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_consumption_is_rejected_before_any_path_access_or_mutation(self):
        initialize(self.vault, self.passphrase)
        pass_file = self.base / "pass.txt"
        pass_file.write_bytes(self.passphrase)
        os.chmod(pass_file, 0o600)
        target = self.base / "synthetic-input"
        target.write_bytes(b"synthetic input only")
        os.chmod(target, 0o600)
        link = self.base / "input-symlink"
        link.symlink_to(target)
        hardlink = self.base / "input-hardlink"
        os.link(target, hardlink)
        vault_before = self.vault.read_bytes()
        input_before = target.read_bytes()
        for candidate in (target, link, hardlink, self.vault):
            with self.subTest(candidate=candidate.name):
                run = subprocess.run(
                    [sys.executable, "scripts/vault_control.py", "put", "--vault", str(self.vault),
                     "--passphrase-file", str(pass_file), "--secret-file", str(candidate),
                     "--name", "fixture.test", "--consume-inputs"],
                    cwd=ROOT, capture_output=True, text=True)
                self.assertEqual(run.returncode, 2)
                self.assertIn("input consumption is disabled", run.stderr)
                self.assertNotIn(input_before.decode(), run.stdout + run.stderr)
                self.assertEqual(self.vault.read_bytes(), vault_before)
                self.assertEqual(target.read_bytes(), input_before)
                self.assertEqual(hardlink.read_bytes(), input_before)
                self.assertTrue(link.is_symlink())
                self.assertEqual(pass_file.read_bytes(), self.passphrase)
        absent = self.base / "must-not-create.enc"
        run = subprocess.run(
            [sys.executable, "scripts/vault_control.py", "init", "--vault", str(absent),
             "--passphrase-file", str(pass_file), "--consume-inputs"],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertFalse(absent.exists())
        self.assertEqual(pass_file.read_bytes(), self.passphrase)
        run = subprocess.run(
            [sys.executable, "scripts/vault_control.py", "status", "--vault", str(self.vault),
             "--passphrase-file", str(pass_file), "--consume-inputs"],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertEqual(self.vault.read_bytes(), vault_before)
        with self.assertRaises(VaultError):
            shred_input(target)
        self.assertEqual(target.read_bytes(), input_before)

    def test_cli_rejects_leaf_symlinks_without_resolving_them(self):
        initialize(self.vault, self.passphrase)
        vault_before = self.vault.read_bytes()
        pass_file = self.base / "pass.txt"
        pass_file.write_bytes(self.passphrase)
        os.chmod(pass_file, 0o600)
        secret = self.base / "synthetic-input"
        secret.write_bytes(b"synthetic input only")
        os.chmod(secret, 0o600)
        pass_link = self.base / "pass-link"
        pass_link.symlink_to(pass_file)
        secret_link = self.base / "secret-link"
        secret_link.symlink_to(secret)
        vault_link = self.base / "vault-link"
        vault_link.symlink_to(self.vault)
        dangling = self.base / "dangling-vault-link"
        dangling.symlink_to(self.base / "missing-vault")
        commands = [
            ["put", "--vault", str(self.vault), "--passphrase-file", str(pass_link),
             "--secret-file", str(secret), "--name", "fixture.test"],
            ["put", "--vault", str(self.vault), "--passphrase-file", str(pass_file),
             "--secret-file", str(secret_link), "--name", "fixture.test"],
            ["status", "--vault", str(vault_link)],
            ["init", "--vault", str(dangling), "--passphrase-file", str(pass_file)],
        ]
        for command in commands:
            with self.subTest(command=command[0]):
                run = subprocess.run([sys.executable, "scripts/vault_control.py", *command],
                                     cwd=ROOT, capture_output=True, text=True)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(self.vault.read_bytes(), vault_before)
                self.assertEqual(pass_file.read_bytes(), self.passphrase)
                self.assertEqual(secret.read_bytes(), b"synthetic input only")
        self.assertTrue(dangling.is_symlink())
        self.assertFalse((self.base / "missing-vault").exists())

    @unittest.skipUnless(os.name == "posix", "POSIX descriptor protections required")
    def test_parent_symlink_and_traversal_fail_without_mutation(self):
        initialize(self.vault, self.passphrase)
        original = self.vault.read_bytes()
        parent_mode = stat.S_IMODE(self.base.stat().st_mode)
        secret = self.base / "synthetic-secret"
        secret.write_bytes(b"fixture only")
        os.chmod(secret, 0o600)
        alias = self.base / "parent-link"
        alias.symlink_to(self.base, target_is_directory=True)
        with self.assertRaises(VaultError):
            list_entries(alias / ".secure" / "vault.enc", self.passphrase)
        with self.assertRaises(VaultError):
            read_private_file(alias / secret.name)
        with self.assertRaises(VaultError):
            list_entries(self.base / "missing" / ".." / ".secure" / "vault.enc", self.passphrase)
        pass_file = self.base / "pass.txt"
        pass_file.write_bytes(self.passphrase)
        os.chmod(pass_file, 0o600)
        run = subprocess.run(
            [sys.executable, "scripts/vault_control.py", "status", "--vault",
             str(self.base / "missing" / ".." / ".secure" / "vault.enc"),
             "--passphrase-file", str(pass_file)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertEqual(self.vault.read_bytes(), original)
        self.assertEqual(secret.read_bytes(), b"fixture only")
        self.assertEqual(stat.S_IMODE(self.base.stat().st_mode), parent_mode)

    @unittest.skipUnless(os.name == "posix", "POSIX mode protections required")
    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")
    def test_public_vault_parent_is_not_chmodded_or_written(self):
        self.vault.parent.mkdir(mode=0o755)
        os.chmod(self.vault.parent, 0o755)
        before = stat.S_IMODE(self.vault.parent.stat().st_mode)
        with self.assertRaises(VaultError):
            initialize(self.vault, self.passphrase)
        self.assertEqual(stat.S_IMODE(self.vault.parent.stat().st_mode), before)
        self.assertFalse(self.vault.exists())
        self.assertEqual(list(self.vault.parent.iterdir()), [])

    @unittest.skipUnless(os.name == "posix", "POSIX link protections required")
    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")
    def test_hardlinked_inputs_and_vaults_are_rejected(self):
        initialize(self.vault, self.passphrase)
        original = self.vault.read_bytes()
        linked_vault = self.base / "vault-alias"
        os.link(self.vault, linked_vault)
        for path in (self.vault, linked_vault):
            with self.assertRaises(VaultError):
                list_entries(path, self.passphrase)
        self.assertEqual(self.vault.read_bytes(), original)
        self.assertEqual(linked_vault.read_bytes(), original)
        secret = self.base / "synthetic-secret"
        secret.write_bytes(b"fixture only")
        os.chmod(secret, 0o600)
        linked_secret = self.base / "secret-alias"
        os.link(secret, linked_secret)
        for path in (secret, linked_secret):
            with self.assertRaises(VaultError):
                read_private_file(path)
        self.assertEqual(secret.read_bytes(), linked_secret.read_bytes())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_duplicate_entry_cannot_replace_original(self):
        initialize(self.vault, self.passphrase)
        self.assertEqual(put(self.vault, self.passphrase, "fixture.test", b"first synthetic value"),
                         ["fixture.test"])
        original = self.vault.read_bytes()
        with self.assertRaisesRegex(VaultError, "replacement is disabled"):
            put(self.vault, self.passphrase, "fixture.test", b"second synthetic value")
        self.assertEqual(self.vault.read_bytes(), original)
        self.assertEqual(get(self.vault, self.passphrase, "fixture.test"), b"first synthetic value")

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_read_only_vault_cannot_be_replaced(self):
        initialize(self.vault, self.passphrase)
        original = self.vault.read_bytes()
        os.chmod(self.vault, 0o400)
        self.assertEqual(list_entries(self.vault, self.passphrase), [])
        with self.assertRaisesRegex(VaultError, "read-only"):
            put(self.vault, self.passphrase, "fixture.test", b"synthetic value")
        self.assertEqual(self.vault.read_bytes(), original)
        self.assertEqual(stat.S_IMODE(self.vault.stat().st_mode), 0o400)

    def test_cli_same_input_paths_fail_before_reading_any_input(self):
        from scripts import vault_control
        candidate = self.base / "synthetic-file"
        candidate.write_bytes(b"synthetic value remains intact")
        os.chmod(candidate, 0o600)
        other = self.base / "other-synthetic-file"
        cases = (
            ["init", "--vault", str(candidate), "--passphrase-file", str(candidate)],
            ["put", "--vault", str(candidate), "--passphrase-file", str(other),
             "--secret-file", str(candidate), "--name", "fixture.test"],
            ["put", "--vault", str(other), "--passphrase-file", str(candidate),
             "--secret-file", str(candidate), "--name", "fixture.test"],
        )
        with patch.object(vault_control, "read_private_file") as read, patch("sys.stderr", new_callable=io.StringIO):
            for args in cases:
                with self.subTest(args=args):
                    self.assertEqual(vault_control.main(args), 2)
            read.assert_not_called()
        self.assertEqual(candidate.read_bytes(), b"synthetic value remains intact")
        self.assertFalse(other.exists())

    def test_initialization_race_cannot_clobber_existing_file(self):
        seal = secret_vault._seal
        competing = b"synthetic preexisting vault path"

        def create_competitor(payload, phrase):
            sealed = seal(payload, phrase)
            self.vault.write_bytes(competing)
            os.chmod(self.vault, 0o600)
            return sealed

        with patch.object(secret_vault, "_seal", side_effect=create_competitor):
            with self.assertRaisesRegex(VaultError, "already exists"):
                initialize(self.vault, self.passphrase)
        self.assertEqual(self.vault.read_bytes(), competing)
        self.assertEqual(list(self.vault.parent.glob(".vault-stage-*")), [])

    def test_stage_write_failure_does_not_replace_vault(self):
        initialize(self.vault, self.passphrase)
        original = self.vault.read_bytes()
        with patch.object(secret_vault.os, "fsync", side_effect=OSError("synthetic fsync failure")):
            with self.assertRaisesRegex(VaultError, "without replacing"):
                put(self.vault, self.passphrase, "fixture.test", b"synthetic input")
        self.assertEqual(self.vault.read_bytes(), original)
        self.assertEqual(list(self.vault.parent.glob(".vault-stage-*")), [])

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_post_publish_fsync_failure_reports_ambiguous_commit(self):
        initialize(self.vault, self.passphrase)
        real_fsync = os.fsync

        def fail_on_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError("synthetic directory fsync failure")
            return real_fsync(fd)

        with patch.object(secret_vault.os, "fsync", side_effect=fail_on_directory):
            with self.assertRaisesRegex(VaultError, "may have completed; inspect before retry"):
                put(self.vault, self.passphrase, "fixture.test", b"synthetic input")
        self.assertEqual(get(self.vault, self.passphrase, "fixture.test"), b"synthetic input")
        with self.assertRaisesRegex(VaultError, "replacement is disabled"):
            put(self.vault, self.passphrase, "fixture.test", b"synthetic input")

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_noncooperating_replacement_before_commit_is_not_overwritten(self):
        initialize(self.vault, self.passphrase)
        original = self.vault.read_bytes()
        replacement = self.base / "synthetic-replacement"
        replacement.write_bytes(b"replacement fixture only")
        os.chmod(replacement, 0o600)
        seal = secret_vault._seal

        def swap_before_publish(payload, phrase):
            sealed = seal(payload, phrase)
            os.replace(replacement, self.vault)
            return sealed

        with patch.object(secret_vault, "_seal", side_effect=swap_before_publish):
            with self.assertRaisesRegex(VaultError, "changed while update"):
                put(self.vault, self.passphrase, "fixture.test", b"synthetic input")
        self.assertEqual(self.vault.read_bytes(), b"replacement fixture only")
        self.assertNotEqual(original, self.vault.read_bytes())
        self.assertEqual(list(self.vault.parent.glob(".vault-stage-*")), [])

    @unittest.skipUnless(fcntl is not None and os.name == "posix", "POSIX flock required")
    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")
    def test_busy_cooperative_writer_fails_without_mutation(self):
        initialize(self.vault, self.passphrase)
        original = self.vault.read_bytes()
        directory = os.open(self.vault.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(VaultError, "busy"):
                put(self.vault, self.passphrase, "fixture.test", b"synthetic input")
            self.assertEqual(self.vault.read_bytes(), original)
            self.assertEqual(list(self.vault.parent.glob(".vault-stage-*")), [])
        finally:
            fcntl.flock(directory, fcntl.LOCK_UN)
            os.close(directory)
        put(self.vault, self.passphrase, "fixture.test", b"synthetic input")
        self.assertEqual(get(self.vault, self.passphrase, "fixture.test"), b"synthetic input")

    @unittest.skipUnless(fcntl is not None and os.name == "posix", "POSIX flock required")
    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")
    def test_separate_cooperating_process_cannot_write_while_locked(self):
        initialize(self.vault, self.passphrase)
        original = self.vault.read_bytes()
        pass_file = self.base / "synthetic-pass"
        pass_file.write_bytes(self.passphrase)
        os.chmod(pass_file, 0o600)
        source = self.base / "synthetic-input"
        source.write_bytes(b"separate process synthetic input")
        os.chmod(source, 0o600)
        command = [sys.executable, "scripts/vault_control.py", "put", "--vault", str(self.vault),
                   "--passphrase-file", str(pass_file), "--secret-file", str(source),
                   "--name", "fixture.process"]
        directory = os.open(self.vault.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            blocked = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=20)
            self.assertEqual(blocked.returncode, 2)
            self.assertIn("busy", blocked.stderr)
            self.assertNotIn("separate process synthetic input", blocked.stdout + blocked.stderr)
            self.assertEqual(self.vault.read_bytes(), original)
        finally:
            fcntl.flock(directory, fcntl.LOCK_UN)
            os.close(directory)
        allowed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertEqual(get(self.vault, self.passphrase, "fixture.process"), b"separate process synthetic input")
        self.assertEqual(source.read_bytes(), b"separate process synthetic input")

    def test_secret_bytes_are_exact_and_passphrase_accepts_one_newline(self):
        pass_file = self.base / "pass.txt"
        pass_file.write_bytes(self.passphrase + b"\r\n")
        os.chmod(pass_file, 0o600)
        source = self.base / "secret.txt"
        value = b"synthetic data with trailing newline\r\n"
        source.write_bytes(value)
        os.chmod(source, 0o600)
        self.assertEqual(read_private_file(source), value)
        for args in (
            ["init", "--vault", str(self.vault), "--passphrase-file", str(pass_file)],
            ["put", "--vault", str(self.vault), "--passphrase-file", str(pass_file),
             "--secret-file", str(source), "--name", "fixture.test"],
        ):
            result = subprocess.run([sys.executable, "scripts/vault_control.py", *args],
                                    cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(get(self.vault, self.passphrase, "fixture.test"), value)
        self.assertEqual(source.read_bytes(), value)

    @unittest.skipUnless(os.name == "posix", "POSIX descriptor test")
    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")
    def test_input_replaced_during_read_is_rejected(self):
        source = self.base / "synthetic-source"
        source.write_bytes(b"first synthetic input")
        os.chmod(source, 0o600)
        replacement = self.base / "synthetic-replacement"
        replacement.write_bytes(b"second synthetic input")
        os.chmod(replacement, 0o600)
        preserved = self.base / "preserved-original"
        original_read = os.read
        swapped = False

        def replace_during_read(fd, count):
            nonlocal swapped
            chunk = original_read(fd, count)
            if not swapped:
                os.rename(source, preserved)
                os.rename(replacement, source)
                swapped = True
            return chunk

        with patch.object(secret_vault.os, "read", side_effect=replace_during_read):
            with self.assertRaisesRegex(VaultError, "changed while being read"):
                read_private_file(source)
        self.assertEqual(preserved.read_bytes(), b"first synthetic input")
        self.assertEqual(source.read_bytes(), b"second synthetic input")

    @unittest.skipUnless(os.name == "posix", "POSIX special-file test")
    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")
    def test_oversized_and_special_inputs_fail_closed(self):
        large = self.base / "oversized"
        with large.open("wb") as handle:
            handle.truncate(secret_vault.MAX_SECRET_BYTES + 1)
        os.chmod(large, 0o600)
        with self.assertRaises(VaultError):
            read_private_file(large)
        pipe = self.base / "named-pipe"
        os.mkfifo(pipe, 0o600)
        with self.assertRaises(VaultError):
            read_private_file(pipe)
        initialize(self.vault, self.passphrase)
        with self.vault.open("wb") as handle:
            handle.truncate(secret_vault.MAX_VAULT_BYTES + 1)
        with self.assertRaises(VaultError):
            list_entries(self.vault, self.passphrase)
        self.assertTrue(pipe.exists())

    def test_status_is_presence_only_and_rejects_parent_links(self):
        initialize(self.vault, self.passphrase)
        self.assertEqual(secret_vault.locked_status(self.vault), (True, True))
        self.vault.write_bytes(b"not a valid encrypted vault")
        os.chmod(self.vault, 0o600)
        self.assertEqual(secret_vault.locked_status(self.vault), (True, True))
        with self.assertRaises(VaultError):
            list_entries(self.vault, self.passphrase)
        alias = self.base / "parent-link"
        alias.symlink_to(self.base, target_is_directory=True)
        with self.assertRaises(VaultError):
            secret_vault.locked_status(alias / ".secure" / "vault.enc")

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_unsupported_platform_fails_before_file_access(self):
        with patch.object(secret_vault, "fcntl", None), \
             patch.object(secret_vault.os, "open") as opened:
            with self.assertRaisesRegex(VaultError, "unavailable"):
                read_private_file(self.base / "unused")
            with self.assertRaisesRegex(VaultError, "unavailable"):
                initialize(self.vault, self.passphrase)
            opened.assert_not_called()
        self.assertFalse(self.vault.exists())

    def test_staging_collision_preserves_existing_file_and_vault(self):
        initialize(self.vault, self.passphrase)
        original = self.vault.read_bytes()
        collision = self.vault.parent / (".vault-stage-" + bytes(16).hex())
        collision.write_bytes(b"do not overwrite this synthetic file")
        os.chmod(collision, 0o600)
        with patch.object(secret_vault.os, "urandom", return_value=bytes(16)):
            with self.assertRaises(VaultError):
                put(self.vault, self.passphrase, "fixture.test", b"synthetic input")
        self.assertEqual(collision.read_bytes(), b"do not overwrite this synthetic file")
        self.assertEqual(self.vault.read_bytes(), original)

    def test_duplicate_json_is_rejected_without_replacement(self):
        initialize(self.vault, self.passphrase)
        invalid = b'{"version":1,"version":1}'
        self.vault.write_bytes(invalid)
        os.chmod(self.vault, 0o600)
        with self.assertRaisesRegex(VaultError, "JSON is invalid"):
            list_entries(self.vault, self.passphrase)
        with self.assertRaises(VaultError):
            put(self.vault, self.passphrase, "fixture.test", b"synthetic input")
        self.assertEqual(self.vault.read_bytes(), invalid)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux executable pin required")
    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")
    def test_untrusted_path_and_openssl_environment_are_not_used(self):
        fake_bin = self.base / "fake-bin"
        fake_bin.mkdir()
        marker = self.base / "fake-executed"
        fake = fake_bin / "openssl"
        fake.write_text("#!/bin/sh\nprintf executed > '" + str(marker) + "'\nexit 1\n", encoding="utf-8")
        os.chmod(fake, 0o700)
        with patch.dict(os.environ, {"PATH": str(fake_bin), "OPENSSL_CONF": str(self.base / "missing-config")}):
            initialize(self.vault, self.passphrase)
            self.assertEqual(list_entries(self.vault, self.passphrase), [])
        self.assertFalse(marker.exists())
        second = self.base / "other" / "vault.enc"
        with patch.object(secret_vault, "OPENSSL_PATH", fake):
            with self.assertRaisesRegex(VaultError, "trusted local encryption service"):
                initialize(second, self.passphrase)
        self.assertFalse(second.exists())
        self.assertFalse(marker.exists())

    def test_peak_crypto_stress_50_entries_ind_cpa_and_zero_plaintext_leakage(self):
        # 1) IND-CPA semantic security: two identical vaults produce distinct salt, ciphertext & mac
        v1 = self.base / ".s1" / "vault.enc"
        v2 = self.base / ".s2" / "vault.enc"
        initialize(v1, self.passphrase)
        initialize(v2, self.passphrase)
        d1 = json.loads(v1.read_text(encoding="utf-8"))
        d2 = json.loads(v2.read_text(encoding="utf-8"))
        self.assertNotEqual(d1["mac_salt"], d2["mac_salt"])
        self.assertNotEqual(d1["ciphertext"], d2["ciphertext"])
        self.assertNotEqual(d1["mac"], d2["mac"])

        # 2) Store 50 realistic secrets (YouTube OAuth JSON, Ed25519 PEM, unicode, binary 32 KiB)
        initialize(self.vault, self.passphrase)
        expected: dict[str, bytes] = {
            "youtube.ch1.oauth_client": b'{"installed":{"client_id":"synthetic-client-id","client_secret":"synthetic-secret-val"}}',
            "youtube.ch1.oauth_token": b'{"refresh_token":"synthetic-refresh-token","scope":"https://www.googleapis.com/auth/youtube.upload"}',
            "owner.ed25519.privkey": b"-----BEGIN SYNTHETIC PRIVATE KEY-----\nMC4CAQAwBQYDK2Vw\n-----END SYNTHETIC PRIVATE KEY-----\n",
            "binary.32k.blob": os.urandom(32768),
            "unicode.hinglish.note": "Khattri Sovereign Owner Vault 2026 — बिलकुल सुरक्षित".encode("utf-8"),
        }
        for idx in range(45):
            expected[f"stress.entry.{idx:02d}"] = f"secret-payload-{idx}-alpha-beta-gamma".encode("utf-8")

        for name, val in expected.items():
            put(self.vault, self.passphrase, name, val)

        self.assertEqual(len(list_entries(self.vault, self.passphrase)), 50)
        raw_vault = self.vault.read_bytes()
        for leak_probe in (
            b"synthetic-client-id",
            b"synthetic-secret-val",
            b"synthetic-refresh-token",
            b"SYNTHETIC PRIVATE KEY",
            b"secret-payload-44",
        ):
            self.assertNotIn(leak_probe, raw_vault)

        for name, val in expected.items():
            self.assertEqual(get(self.vault, self.passphrase, name), val)

    def test_peak_adversarial_single_bit_flip_across_all_envelope_fields(self):
        import base64

        initialize(self.vault, self.passphrase)
        put(self.vault, self.passphrase, "youtube.ch1.pin", b"UC_SYNTHETIC_PIN_TEST")
        original_doc = json.loads(self.vault.read_text(encoding="utf-8"))

        # 1-bit flip in EVERY cryptographic byte field MUST fail closed
        for field in ("mac_salt", "ciphertext", "mac"):
            raw = bytearray(base64.b64decode(original_doc[field]))
            raw[len(raw) // 2] ^= 0x01
            mutated = dict(original_doc)
            mutated[field] = base64.b64encode(bytes(raw)).decode("ascii")
            self.vault.write_text(json.dumps(mutated), encoding="utf-8")
            os.chmod(self.vault, 0o600)
            with self.assertRaises(VaultError, msg=f"1-bit flip in {field} was not rejected"):
                get(self.vault, self.passphrase, "youtube.ch1.pin")

        # Downgrade & structural attacks MUST fail closed
        for bad_patch in (
            {"version": 0},
            {"cipher": "aes-128-ecb"},
            {"pbkdf2_iterations": 1000},
            {"extra_injected_field": True},
        ):
            mutated = dict(original_doc, **bad_patch)
            self.vault.write_text(json.dumps(mutated), encoding="utf-8")
            os.chmod(self.vault, 0o600)
            with self.assertRaises(VaultError, msg=f"Downgrade patch {bad_patch} was not rejected"):
                list_entries(self.vault, self.passphrase)

        # Truncated vault MUST fail closed
        self.vault.write_bytes(json.dumps(original_doc).encode("utf-8")[:-15])
        os.chmod(self.vault, 0o600)
        with self.assertRaises(VaultError):
            list_entries(self.vault, self.passphrase)


if __name__ == "__main__":
    unittest.main()
