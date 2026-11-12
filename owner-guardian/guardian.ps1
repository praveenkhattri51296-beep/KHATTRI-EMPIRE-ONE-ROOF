param(
  [Parameter(Mandatory=$true)][ValidateSet('run','status')][string]$Mode,
  [Parameter(Mandatory=$true)][string]$StatePath,
  [string]$CloudStatusPath=''
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version 2
$Version=4
$ReportJson=Join-Path $StatePath 'latest-status.json'
$ReportText=Join-Path $StatePath 'latest-status.txt'
$History=Join-Path $StatePath 'history'
$LockFile=Join-Path $StatePath 'guardian.lock'
$ExpectedHashFile=Join-Path $StatePath 'guardian.sha256'
$InventoryScript=Join-Path $PSScriptRoot 'storage-inventory.ps1'
$InventoryHashFile=Join-Path $StatePath 'storage-inventory.sha256'
$InventoryReport=Join-Path $StatePath 'storage-inventory.json'
$PlanScript=Join-Path $PSScriptRoot 'storage-plan.ps1'
$PlanHashFile=Join-Path $StatePath 'storage-plan.sha256'
$PlanReport=Join-Path $StatePath 'storage-plan.json'
$DefenderAction='not-available'
$ScanAction='not-available'
$CleanedBytes=[int64]0

function Get-TaskState([string]$Name) {
  try { return [string](Get-ScheduledTask -TaskName $Name -ErrorAction Stop).State } catch { return 'NotInstalled' }
}
function Get-RegValue([string]$Path,[string]$Name) {
  try { return (Get-ItemProperty -LiteralPath $Path -Name $Name -ErrorAction Stop).$Name } catch { return $null }
}
function Get-FreeDiskStatus {
  try {
    $drive=Get-CimInstance Win32_LogicalDisk -Filter ("DeviceID='"+$env:SystemDrive+"'") -ErrorAction Stop
    $percent=if([double]$drive.Size -gt 0){[math]::Round(([double]$drive.FreeSpace/[double]$drive.Size)*100,1)}else{0}
    return [ordered]@{checked=$true;freePercent=$percent;healthy=($percent -ge 15)}
  } catch { return [ordered]@{checked=$false;freePercent=$null;healthy=$false} }
}
function Get-FirewallStatus {
  try {
    $profiles=@(Get-NetFirewallProfile -ErrorAction Stop)
    return [ordered]@{checked=$true;allEnabled=([bool]($profiles.Count -ge 3 -and -not ($profiles|Where-Object{-not $_.Enabled})))}
  } catch { return [ordered]@{checked=$false;allEnabled=$false} }
}
function Get-DefenderStatus {
  $result=[ordered]@{checked=$false;antivirusDetected=$false;antivirusEnabled=$false;realTimeProtection=$false;behaviorMonitor=$false;downloadScan=$false;networkInspection=$false;signatureAgeDays=$null;quickScanAgeDays=$null;healthy=$false}
  try {
    $status=Get-MpComputerStatus -ErrorAction Stop
    $result.checked=$true;$result.antivirusDetected=$true
    $result.antivirusEnabled=[bool]$status.AntivirusEnabled
    $result.realTimeProtection=[bool]$status.RealTimeProtectionEnabled
    $result.behaviorMonitor=[bool]$status.BehaviorMonitorEnabled
    $result.downloadScan=[bool]$status.IoavProtectionEnabled
    $result.networkInspection=[bool]$status.NISEnabled
    $result.signatureAgeDays=[int]$status.AntivirusSignatureAge
    $result.quickScanAgeDays=[int64]$status.QuickScanAge
    $result.healthy=[bool]($result.antivirusEnabled -and $result.realTimeProtection -and $result.behaviorMonitor -and $result.downloadScan -and $result.networkInspection -and $result.signatureAgeDays -le 2)
  } catch {
    try { $products=@(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction Stop);$result.checked=$true;$result.antivirusDetected=($products.Count -gt 0) } catch {}
  }
  return $result
}
function Invoke-SafeDefenderMaintenance($Before) {
  if(-not $Before.checked -or -not (Get-Command Update-MpSignature -ErrorAction SilentlyContinue)){return}
  if($null -ne $Before.signatureAgeDays -and [int]$Before.signatureAgeDays -gt 0){
    try { Update-MpSignature -ErrorAction Stop|Out-Null;$script:DefenderAction='signature-update-requested' } catch { $script:DefenderAction='signature-update-denied' }
  } else {$script:DefenderAction='current'}
  $age=if($null -eq $Before.quickScanAgeDays){999}else{[int64]$Before.quickScanAgeDays}
  if($age -gt 7 -and (Get-Command Start-MpScan -ErrorAction SilentlyContinue)){
    try { Start-MpScan -ScanType QuickScan -ErrorAction Stop;$script:ScanAction='quick-scan-completed' } catch { $script:ScanAction='quick-scan-denied' }
  } else {$script:ScanAction='recent'}
}
function Get-SmartScreenStatus {
  $explorer=Get-RegValue 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer' 'SmartScreenEnabled'
  $edge=Get-RegValue 'HKLM:\SOFTWARE\Policies\Microsoft\Edge' 'SmartScreenEnabled'
  $enabled=($explorer -in @('Warn','RequireAdmin')) -and ($null -eq $edge -or [int]$edge -ne 0)
  return [ordered]@{checked=($null -ne $explorer);enabled=[bool]$enabled}
}
function Get-UacStatus {
  $value=Get-RegValue 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' 'EnableLUA'
  return [ordered]@{checked=($null -ne $value);enabled=([int]$value -eq 1)}
}
function Get-PatchStatus {
  try {
    $latest=Get-HotFix -ErrorAction Stop|Where-Object{$_.InstalledOn}|Sort-Object InstalledOn -Descending|Select-Object -First 1
    if(-not $latest){throw 'No dated update found'}
    $age=[math]::Floor(((Get-Date)-[datetime]$latest.InstalledOn).TotalDays)
    return [ordered]@{checked=$true;latestUpdateAgeDays=[int]$age;healthy=($age -le 45)}
  } catch { return [ordered]@{checked=$false;latestUpdateAgeDays=$null;healthy=$false} }
}
function Get-VaultStatus {
  $root='D:\My Drive\PERSONAL_ENCRYPTED_VAULT'
  try {
    if(-not (Test-Path -LiteralPath $root -PathType Container)){return [ordered]@{checked=$true;present=$false;latestAgeDays=$null;healthy=$false}}
    $latest=Get-ChildItem -LiteralPath $root -File -Filter '*.pvault' -ErrorAction Stop|Sort-Object LastWriteTimeUtc -Descending|Select-Object -First 1
    if(-not $latest){return [ordered]@{checked=$true;present=$false;latestAgeDays=$null;healthy=$false}}
    $age=[math]::Round(((Get-Date).ToUniversalTime()-$latest.LastWriteTimeUtc).TotalDays,1)
    return [ordered]@{checked=$true;present=$true;latestAgeDays=$age;healthy=($age -le 8)}
  } catch { return [ordered]@{checked=$false;present=$false;latestAgeDays=$null;healthy=$false} }
}
function Remove-GuardianOwnedJunk {
  # Never touch Downloads, browser data, Recycle Bin, arbitrary TEMP content,
  # vaults, personal files, or unknown application caches.
  foreach($file in (Get-ChildItem -LiteralPath $History -File -ErrorAction SilentlyContinue)){
    if($file.LastWriteTimeUtc -lt (Get-Date).ToUniversalTime().AddDays(-30)){
      $size=[int64]$file.Length;try{Remove-Item -LiteralPath $file.FullName -Force -ErrorAction Stop;$script:CleanedBytes+=$size}catch{}
    }
  }
  foreach($parent in @($env:LOCALAPPDATA,$env:TEMP)|Where-Object{$_}|Select-Object -Unique){
    foreach($folder in (Get-ChildItem -LiteralPath $parent -Directory -Filter 'OwnerSecureControlCenterV*-*' -ErrorAction SilentlyContinue)){
      if($folder.LastWriteTimeUtc -lt (Get-Date).ToUniversalTime().AddDays(-3)){
        $size=[int64](($folder|Get-ChildItem -File -Recurse -ErrorAction SilentlyContinue|Measure-Object Length -Sum).Sum)
        try{Remove-Item -LiteralPath $folder.FullName -Recurse -Force -ErrorAction Stop;$script:CleanedBytes+=$size}catch{}
      }
    }
  }
}
function Write-Atomic([string]$Path,[string]$Value) {
  $parent=Split-Path -Parent $Path;if($parent){New-Item -ItemType Directory -Path $parent -Force|Out-Null}
  $temp=$Path+'.tmp';[IO.File]::WriteAllText($temp,$Value,[Text.UTF8Encoding]::new($false));Move-Item -LiteralPath $temp -Destination $Path -Force
}
function Publish-Report($Report) {
  $json=$Report|ConvertTo-Json -Depth 12
  Write-Atomic $ReportJson $json
  $summary=@(
    'OWNER GUARDIAN V3 - TOKEN-FREE STATUS'
    ('Time UTC: '+$Report.at)
    ('Overall: '+$Report.overall)
    ('Guardian code integrity healthy: '+$Report.integrity.healthy)
    ('Antivirus healthy: '+$Report.antivirus.healthy)
    ('Firewall enabled: '+$Report.firewall.allEnabled)
    ('SmartScreen enabled: '+$Report.smartScreen.enabled)
    ('UAC enabled: '+$Report.uac.enabled)
    ('System disk healthy: '+$Report.disk.healthy)
    ('Windows updates recent: '+$Report.patches.healthy)
    ('Verified vault snapshot fresh: '+$Report.vault.healthy)
    ('Read-only storage inventory drives: '+$Report.storageInventory.drives)
    ('Protected-name groups flagged, never moved: '+$Report.storageInventory.protectedMatches)
    ('Retired-name candidates held for evidence: '+$Report.storageInventory.retiredNameCandidates)
    ('Storage mutations authorized: '+$Report.storageInventory.mutationAuthorized)
    ('YouTube verifier task: '+$Report.youtubeVerifierTask)
    ('Vault backup task: '+$Report.vaultTask)
    ('Safe guardian-owned junk removed bytes: '+$Report.maintenance.cleanedBytes)
    'Secrets, tokens, personal filenames, browsing history, and file contents included: NO'
  ) -join [Environment]::NewLine
  Write-Atomic $ReportText $summary
  $historyFile=Join-Path $History ((Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss')+'.json');Write-Atomic $historyFile $json
  if($CloudStatusPath){
    try { New-Item -ItemType Directory -Path $CloudStatusPath -Force|Out-Null;Write-Atomic (Join-Path $CloudStatusPath 'OWNER-GUARDIAN-LATEST.json') $json;Write-Atomic (Join-Path $CloudStatusPath 'OWNER-GUARDIAN-LATEST.txt') $summary } catch {}
  }
}

New-Item -ItemType Directory -Path $StatePath -Force|Out-Null;New-Item -ItemType Directory -Path $History -Force|Out-Null
$integrity=[ordered]@{checked=$true;healthy=$false}
if(-not (Test-Path -LiteralPath $ExpectedHashFile -PathType Leaf)){throw 'Guardian integrity baseline is missing; maintenance was refused.'}
$expected=[IO.File]::ReadAllText($ExpectedHashFile).Trim().ToLowerInvariant();$actual=(Get-FileHash -LiteralPath $PSCommandPath -Algorithm SHA256).Hash.ToLowerInvariant();$integrity.healthy=[bool]($expected -match '^[a-f0-9]{64}$' -and $actual -eq $expected)
if(-not $integrity.healthy){throw 'Guardian code integrity verification failed; maintenance was refused.'}
if($Mode -eq 'status'){if(Test-Path -LiteralPath $ReportText){Get-Content -LiteralPath $ReportText -Raw}else{Write-Host 'No Owner Guardian report exists yet.'};exit 0}
$lock=$null
try {
  try{$lock=[IO.File]::Open($LockFile,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)}catch{exit 0}
  $before=Get-DefenderStatus
  Invoke-SafeDefenderMaintenance $before
  $antivirus=Get-DefenderStatus
  $firewall=Get-FirewallStatus;$smart=Get-SmartScreenStatus;$uac=Get-UacStatus;$disk=Get-FreeDiskStatus;$patches=Get-PatchStatus;$vault=Get-VaultStatus
  $storage=[ordered]@{checked=$false;drives=0;protectedMatches=0;retiredNameCandidates=0;mutationAuthorized=$false;errors=1;mode='read-only-top-level-inventory-and-plan'}
  try{
    $expectedInventory=[IO.File]::ReadAllText($InventoryHashFile).Trim().ToLowerInvariant();$actualInventory=(Get-FileHash -LiteralPath $InventoryScript -Algorithm SHA256).Hash.ToLowerInvariant()
    $expectedPlan=[IO.File]::ReadAllText($PlanHashFile).Trim().ToLowerInvariant();$actualPlan=(Get-FileHash -LiteralPath $PlanScript -Algorithm SHA256).Hash.ToLowerInvariant()
    if($expectedInventory -notmatch '^[a-f0-9]{64}$' -or $actualInventory -ne $expectedInventory){throw 'Storage inventory integrity check failed.'}
    if($expectedPlan -notmatch '^[a-f0-9]{64}$' -or $actualPlan -ne $expectedPlan){throw 'Storage plan integrity check failed.'}
    $inventory=& $InventoryScript -OutputPath $InventoryReport
    $plan=& $PlanScript -InventoryPath $InventoryReport -OutputPath $PlanReport
    if([bool]$plan.mutationAuthorized -or [bool]$plan.permanentDeletionAuthorized -or [bool]$plan.driveRolesAssigned){throw 'Storage plan violated fail-closed boundaries.'}
    $driveRows=@($inventory.drives);$storage=[ordered]@{checked=$true;drives=$driveRows.Count;protectedMatches=[int](($driveRows|Measure-Object -Property protectedMatches -Sum).Sum);retiredNameCandidates=[int]$plan.counts.retiredNameCandidates;mutationAuthorized=$false;errors=[int](($driveRows|ForEach-Object{@($_.errors).Count}|Measure-Object -Sum).Sum);mode='read-only-top-level-inventory-and-plan'}
  }catch{$storage=[ordered]@{checked=$false;drives=0;protectedMatches=0;retiredNameCandidates=0;mutationAuthorized=$false;errors=1;mode='read-only-top-level-inventory-and-plan'}}
  Remove-GuardianOwnedJunk
  $critical=@();$attention=@()
  if(-not $antivirus.healthy){$critical+='antivirus'}
  if(-not $firewall.allEnabled){$critical+='firewall'}
  if(-not $smart.enabled){$attention+='smartScreen'}
  if(-not $uac.enabled){$critical+='uac'}
  if(-not $disk.healthy){$attention+='disk'}
  if(-not $patches.healthy){$attention+='windowsUpdates'}
  if(-not $vault.healthy){$attention+='vaultFreshness'}
  $overall=if($critical.Count){'ACTION_REQUIRED'}elseif($attention.Count){'ATTENTION'}else{'HEALTHY'}
  $report=[ordered]@{schema=1;guardianVersion=$Version;at=(Get-Date).ToUniversalTime().ToString('o');overall=$overall;critical=$critical;attention=$attention;integrity=$integrity;antivirus=$antivirus;firewall=$firewall;smartScreen=$smart;uac=$uac;disk=$disk;patches=$patches;vault=$vault;storageInventory=$storage;youtubeVerifierTask=(Get-TaskState 'UnfortunatelyHumanReadOnlyVerifierV9');guardianTask=(Get-TaskState 'OwnerSecurityGuardianV4');vaultTask=(Get-TaskState 'OwnerSecureVaultV2Backup');maintenance=[ordered]@{defenderSignatureAction=$DefenderAction;quickScanAction=$ScanAction;cleanedBytes=$CleanedBytes;scope='guardian-owned reports and stale control-center staging only'};privacy=[ordered]@{tokensIncluded=$false;secretsIncluded=$false;personalFilenamesIncluded=$false;browsingHistoryIncluded=$false;fileContentsIncluded=$false}}
  Publish-Report $report
  Write-Host ('OWNER GUARDIAN '+$overall)
} catch {
  $safe=('Owner Guardian failed safely: '+($_.Exception.Message -replace '[\r\n]+',' '));if($safe.Length -gt 180){$safe=$safe.Substring(0,180)}
  try{Write-Atomic $ReportText ($safe+[Environment]::NewLine+'No cleanup outside guardian-owned paths was attempted.')}catch{}
  Write-Error $safe;exit 1
} finally {if($lock){$lock.Dispose()};Remove-Item -LiteralPath $LockFile -Force -ErrorAction SilentlyContinue}
