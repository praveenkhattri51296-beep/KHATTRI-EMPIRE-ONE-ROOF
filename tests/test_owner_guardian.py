import io
import re
import unittest
import zipfile
from pathlib import Path

from scripts import legacy_package_verifier

ROOT=Path(__file__).resolve().parents[1]
APP=ROOT/"owner-guardian"
GUARDIAN=APP/"guardian.ps1"
INSTALLER=APP/"install.ps1"

class OwnerGuardianTests(unittest.TestCase):
    def test_health_cycle_covers_security_backup_disk_and_tasks(self):
        source=GUARDIAN.read_text(encoding="utf-8")
        for item in ("Get-MpComputerStatus","Get-NetFirewallProfile","SmartScreenEnabled","EnableLUA","Get-HotFix","Win32_LogicalDisk","UnfortunatelyHumanReadOnlyVerifierV9","OwnerSecureVaultV2Backup"):
            self.assertIn(item,source)
        self.assertIn("Update-MpSignature",source)
        self.assertIn("Start-MpScan -ScanType QuickScan",source)
        self.assertIn("signatureAgeDays -gt 0",source)
        self.assertIn("$age -gt 7",source)

    def test_vault_and_cloud_locations_are_not_guessed(self):
        guardian=GUARDIAN.read_text(encoding="utf-8")
        vault=guardian[guardian.index("function Get-VaultStatus"):guardian.index("function Remove-GuardianOwnedJunk")]
        self.assertIn("checked=$false",vault)
        self.assertIn("present=$null",vault)
        self.assertIn("healthy=$false",vault)
        self.assertNotIn("Test-Path",vault)
        self.assertNotIn("Get-ChildItem",vault)
        installer=INSTALLER.read_text(encoding="utf-8")
        for source in (guardian, installer):
            self.assertNotIn("D:\\My Drive",source)
            self.assertNotIn("H:\\",source)
        self.assertIn("$cloud=''",installer)
        self.assertLess(installer.index("throw 'Owner Guardian installation source is on safety hold"),installer.index("$cloud=''"))

    def test_cleanup_is_narrow_and_excludes_dangerous_targets(self):
        source=GUARDIAN.read_text(encoding="utf-8")
        cleanup=source[source.index("function Remove-GuardianOwnedJunk"):source.index("function Write-Atomic")]
        self.assertIn("automatic cleanup is disabled",cleanup)
        self.assertIn("$script:CleanedBytes=[int64]0",cleanup)
        self.assertNotIn("Get-ChildItem",cleanup)
        for operation in ("Remove-Item", "Clear-RecycleBin", "cleanmgr", "WebCache"):
            self.assertNotIn(operation.lower(),source.lower())
        self.assertLess(source.index("throw 'Owner Guardian source is on safety hold"),source.index("New-Item"))
        self.assertIn("[IO.FileMode]::OpenOrCreate",source)
        self.assertNotIn("Remove-Item -LiteralPath $LockFile",source)

    def test_reports_are_minimal_token_free_and_atomic(self):
        source=GUARDIAN.read_text(encoding="utf-8")
        self.assertIn("OWNER-GUARDIAN-LATEST.json",source)
        self.assertIn("Guardian integrity baseline is missing",source)
        self.assertIn("Guardian code integrity verification failed",source)
        self.assertIn("Move-Item -LiteralPath $temp -Destination $Path -Force",source)
        self.assertIn("tokensIncluded=$false",source)
        self.assertIn("personalFilenamesIncluded=$false",source)
        summary=source[source.index("$summary=@("):source.index(") -join [Environment]::NewLine",source.index("$summary=@("))]
        for secret in ("access_token","refresh_token","client_secret","passphrase"):
            self.assertNotIn(secret,summary.lower())

    def test_installer_is_limited_acl_hardened_and_registers_after_first_cycle(self):
        source=INSTALLER.read_text(encoding="utf-8")
        self.assertIn("'/inheritance:r' '/grant:r'",source)
        self.assertIn("$identity.User.Value",source)
        self.assertIn("-RunLevel Limited",source)
        self.assertIn("-RepetitionInterval (New-TimeSpan -Hours 6)",source)
        self.assertIn("-MultipleInstances IgnoreNew",source)
        self.assertIn("Get-FileHash -LiteralPath $guardian -Algorithm SHA256",source)
        self.assertLess(source.index("$result=Invoke-Guardian"),source.index("Register-ScheduledTask"))
        self.assertIn("Scheduled task state: NOT VERIFIED",source)
        self.assertIn("Prior tasks and folders are never retired or removed automatically",source)
        self.assertIn("storage-inventory.sha256",source)
        self.assertLess(source.index("throw 'Owner Guardian installation source is on safety hold"),source.index("Add-Type"))
        self.assertNotIn("Remove-Item",source)
        self.assertNotIn("Unregister-ScheduledTask",source)
        self.assertNotIn("RunLevel Highest",source)

    def test_storage_inventory_is_read_only_non_recursive_and_protective(self):
        source=(APP/"storage-inventory.ps1").read_text(encoding="utf-8")
        self.assertIn("@('C','D','E','F','G')",source)
        self.assertIn("protectedPattern",source)
        self.assertIn("driveRolesGuessed=$false",source)
        self.assertIn("fileContentsRead=$false",source)
        self.assertIn("recursiveScan=$false",source)
        for dangerous in ("Remove-Item","Copy-Item","Set-Acl"):
            self.assertNotIn(dangerous,source)
        self.assertIn("Move-Item -LiteralPath $temp -Destination $OutputPath",source)
        guardian=GUARDIAN.read_text(encoding="utf-8")
        self.assertIn("storageInventory=$storage",guardian)
        self.assertIn("personalFilenamesIncluded=$false",guardian)

    def test_storage_plan_is_local_fail_closed_and_never_mutates(self):
        source=(APP/"storage-plan.ps1").read_text(encoding="utf-8")
        self.assertIn("mutationAuthorized=$false",source)
        self.assertIn("permanentDeletionAuthorized=$false",source)
        self.assertIn("driveRolesAssigned=$false",source)
        self.assertIn("review-retired-name-candidate",source)
        self.assertIn("filename alone is not deletion proof",source)
        self.assertIn("selected-file SHA256",source)
        self.assertIn("restore test",source)
        for dangerous in ("Remove-Item","Copy-Item","Set-Acl","Get-FileHash"):
            self.assertNotIn(dangerous,source)
        installer=INSTALLER.read_text(encoding="utf-8")
        self.assertIn("storage-plan.sha256",installer)
        self.assertIn("Prior tasks and folders are never retired",installer)

    def test_disable_remove_and_documented_honest_limits(self):
        disable=(APP/"Disable-Guardian.cmd").read_text(encoding="utf-8")
        remove=(APP/"remove.ps1").read_text(encoding="utf-8")
        guide=(APP/"README.md").read_text(encoding="utf-8")
        self.assertIn("OwnerSecurityGuardianV4",disable)
        self.assertIn("removal is on safety hold",remove)
        self.assertNotIn("Unregister-ScheduledTask",remove)
        self.assertNotIn("Remove-Item",remove)
        self.assertIn("not a replacement",guide)
        self.assertIn("never automatically deletes Downloads",guide)
        self.assertIn("chat cannot remotely execute",guide)

    def test_synthetic_package_reconstruction_is_deterministic(self):
        # The historical archive and manifest are intentionally not read.
        spec=legacy_package_verifier.SPECS['owner-guardian']
        payload={Path(name).name: ('synthetic fixture '+Path(name).name).encode() for name in spec['sources']}
        first=legacy_package_verifier.build(spec,payload)
        self.assertEqual(first,legacy_package_verifier.build(spec,payload))
        with zipfile.ZipFile(io.BytesIO(first[0])) as archive:
            names=archive.namelist()
            text='\n'.join(archive.read(name).decode('utf-8','ignore') for name in names)
        self.assertTrue(all(name.startswith('Owner-Guardian-v4/') for name in names))
        self.assertNotRegex(text,r'(?i)(AIza[0-9A-Za-z_-]{35}|ya29\.|-----BEGIN .*PRIVATE KEY-----)')

    def test_no_reserved_home_assignment(self):
        for path in APP.glob("*.ps1"):
            self.assertIsNone(re.search(r"(?im)^\s*\$home\s*=",path.read_text(encoding="utf-8")),path.name)

if __name__=="__main__":unittest.main()
