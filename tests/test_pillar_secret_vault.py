from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from autopilot.pillar_secret_vault import MANAGED_PILLARS, PillarSecretVault, PillarVaultError


@unittest.skipUnless(os.name == "posix", "local vault filesystem protections require POSIX")
class PillarSecretVaultTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "pillar-vaults"
        self.root.mkdir(mode=0o700)
        os.chmod(self.root, 0o700)

    def tearDown(self):
        self.temp.cleanup()

    def test_only_non_ch1_managed_pillars_get_vaults(self):
        self.assertEqual(MANAGED_PILLARS, {"CH2", "FACEBOOK", "INSTAGRAM", "CH3"})
        for pillar in ("CH1", "TRADING", "UNKNOWN", "", None, []):
            with self.subTest(pillar=pillar):
                with self.assertRaises(PillarVaultError):
                    PillarSecretVault(self.root, pillar)

    def test_each_managed_pillar_has_a_distinct_namespaced_encrypted_file(self):
        vaults = {}
        passphrases = {}
        for pillar in sorted(MANAGED_PILLARS):
            vault = PillarSecretVault(self.root, pillar)
            passphrase = ("synthetic test passphrase for " + pillar + " only").encode("ascii")
            vault.initialize(passphrase)
            vaults[pillar] = vault
            passphrases[pillar] = passphrase

        self.assertEqual(len({vault.path for vault in vaults.values()}), len(MANAGED_PILLARS))
        for pillar, vault in vaults.items():
            self.assertEqual(vault.locked_status(), (True, True))
            self.assertEqual(vault.list_entries(passphrases[pillar]), [])

        ch2 = vaults["CH2"]
        ch2_name = "ch2.oauth_token"
        synthetic_token = b"synthetic-only-token-do-not-use"
        self.assertEqual(ch2.put(passphrases["CH2"], ch2_name, synthetic_token), [ch2_name])
        self.assertEqual(ch2.get(passphrases["CH2"], ch2_name), synthetic_token)
        self.assertNotIn(synthetic_token, ch2.path.read_bytes())
        for pillar, vault in vaults.items():
            if pillar != "CH2":
                self.assertEqual(vault.list_entries(passphrases[pillar]), [])

    def test_names_cannot_cross_pillar_and_failed_request_does_not_write(self):
        vault = PillarSecretVault(self.root, "FACEBOOK")
        passphrase = b"synthetic facebook-only test passphrase"
        vault.initialize(passphrase)
        before = vault.path.read_bytes()
        for name in ("ch2.oauth_token", "instagram.token", "", "../facebook.token", "facebook."):
            with self.subTest(name=name):
                with self.assertRaises(PillarVaultError):
                    vault.put(passphrase, name, b"synthetic value")
                self.assertEqual(vault.path.read_bytes(), before)
        self.assertEqual(vault.list_entries(passphrase), [])

    def test_root_must_be_existing_owner_private_directory(self):
        public_root = Path(self.temp.name) / "public"
        public_root.mkdir(mode=0o755)
        os.chmod(public_root, 0o755)
        vault = PillarSecretVault(public_root, "CH3")
        with self.assertRaises(PillarVaultError):
            vault.initialize(b"synthetic test passphrase for CH3")
        self.assertFalse(vault.path.exists())
        self.assertEqual(list(public_root.iterdir()), [])

    def test_symlinked_root_and_pillar_directory_fail_closed(self):
        passphrase = b"synthetic-only passphrase for symlink test"
        outside_root = Path(self.temp.name) / "outside-root"
        outside_root.mkdir(mode=0o700)
        os.chmod(outside_root, 0o700)
        root_link = Path(self.temp.name) / "root-link"
        root_link.symlink_to(outside_root, target_is_directory=True)

        with self.assertRaises(PillarVaultError):
            PillarSecretVault(root_link, "CH3").initialize(passphrase)
        self.assertEqual(list(outside_root.iterdir()), [])

        outside_pillar = Path(self.temp.name) / "outside-pillar"
        outside_pillar.mkdir(mode=0o700)
        os.chmod(outside_pillar, 0o700)
        (self.root / "ch3").symlink_to(outside_pillar, target_is_directory=True)
        with self.assertRaises(PillarVaultError):
            PillarSecretVault(self.root, "CH3").initialize(passphrase)
        self.assertEqual(list(outside_pillar.iterdir()), [])

    def test_symlinked_vault_file_never_mutates_external_target(self):
        vault = PillarSecretVault(self.root, "CH2")
        passphrase = b"synthetic-only passphrase for vault-link test"
        vault.initialize(passphrase)
        external_target = Path(self.temp.name) / "external-target"
        original = b"synthetic external bytes remain unchanged"
        external_target.write_bytes(original)
        vault.path.unlink()
        vault.path.symlink_to(external_target)

        with self.assertRaises(PillarVaultError):
            vault.put(passphrase, "ch2.oauth_token", b"synthetic-only token")
        self.assertEqual(external_target.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
