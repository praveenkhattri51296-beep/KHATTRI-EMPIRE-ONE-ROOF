import hashlib
import re
import subprocess
import unittest
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
APP=ROOT/"owner-guardian"
GUARDIAN=APP/"guardian.ps1"
INSTALLER=APP/"install.ps1"

class OwnerGuardianTests(unittest.TestCase):
    def test_health_cycle_covers_security_backup_disk_and_tasks(self):
        source=GUARDIAN.read_text(encoding="utf-8")
        for item in ("Get-MpComputerStatus","Get-NetFirewallProfile","SmartScreenEnabled","EnableLUA","Get-HotFix","Win32_LogicalDisk","PERSONAL_ENCRYPTED_VAULT","UnfortunatelyHumanReadOnlyVerifierV9","OwnerSecureVaultV2Backup"):
            self.assertIn(item,source)
        self.assertIn("Update-MpSignature",source)
        self.assertIn("Start-MpScan -ScanType QuickScan",source)
        self.assertIn("signatureAgeDays -gt 0",source)
        self.assertIn("$age -gt 7",source)

    def test_cleanup_is_narrow_and_excludes_dangerous_targets(self):
        source=GUARDIAN.read_text(encoding="utf-8")
        cleanup=source[source.index("function Remove-GuardianOwnedJunk"):source.index("function Write-Atomic")]
        self.assertIn("$History",cleanup)
        self.assertIn("OwnerSecureControlCenterV*-*",cleanup)
        self.assertNotIn("Downloads",cleanup.replace("# Never touch Downloads", ""))
        self.assertNotIn("Recycle",cleanup.replace("# Never touch Downloads, browser data, Recycle Bin", ""))
        self.assertNotIn("Clear-RecycleBin",source)
        self.assertNotIn("cleanmgr",source.lower())
        self.assertNotIn("WebCache",source)
        self.assertNotIn("Remove-Item -LiteralPath $root",source)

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
        self.assertIn("Scheduled task enabled: NO",source)
        self.assertLess(source.index("Register-ScheduledTask"),source.index("OwnerSecurityGuardianV1"))
        self.assertIn("OwnerSecurityGuardianV2",source)
        self.assertIn("OwnerGuardianV1-*",source)
        self.assertIn("OwnerGuardianV2-*",source)
        self.assertIn("storage-inventory.sha256",source)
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
        self.assertIn("OwnerSecurityGuardianV3",installer)

    def test_disable_remove_and_documented_honest_limits(self):
        disable=(APP/"Disable-Guardian.cmd").read_text(encoding="utf-8")
        remove=(APP/"remove.ps1").read_text(encoding="utf-8")
        guide=(APP/"README.md").read_text(encoding="utf-8")
        self.assertIn("OwnerSecurityGuardianV4",disable+remove)
        self.assertIn("Unregister-ScheduledTask",remove)
        self.assertIn("not a replacement",guide)
        self.assertIn("never automatically deletes Downloads",guide)
        self.assertIn("chat cannot remotely execute",guide)

    def test_deterministic_secret_free_package(self):
        subprocess.run(["python3",str(APP/"build_package.py")],cwd=ROOT,check=True)
        package=APP/"Owner-Guardian-v4.zip";first=package.read_bytes()
        subprocess.run(["python3",str(APP/"build_package.py")],cwd=ROOT,check=True)
        self.assertEqual(first,package.read_bytes())
        self.assertEqual((APP/"PACKAGE-SHA256.txt").read_text().split()[0],hashlib.sha256(first).hexdigest())
        with zipfile.ZipFile(package) as z:
            names=z.namelist();text="\n".join(z.read(n).decode("utf-8","ignore") for n in names)
        self.assertTrue(all(n.startswith("Owner-Guardian-v4/") for n in names))
        self.assertNotRegex(text,r'(?i)(AIza[0-9A-Za-z_-]{35}|ya29\.|-----BEGIN .*PRIVATE KEY-----)')

    def test_no_reserved_home_assignment(self):
        for path in APP.glob("*.ps1"):
            self.assertIsNone(re.search(r"(?im)^\s*\$home\s*=",path.read_text(encoding="utf-8")),path.name)

if __name__=="__main__":unittest.main()
