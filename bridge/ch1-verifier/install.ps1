# V5 installs a read-only verifier. It cannot edit Studio, videos, branding, or channel settings.
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
$Host.UI.RawUI.WindowTitle='Unfortunately Human — Safe Read-Only Setup V5'
Write-Host '============================================================' -ForegroundColor Cyan
Write-Host ' Unfortunately Human V5 started successfully' -ForegroundColor Cyan
Write-Host ' Read-only verification only — no YouTube writes' -ForegroundColor Green
Write-Host ' Fresh-folder recovery enabled — no stale V4 overwrite' -ForegroundColor Green
Write-Host '============================================================' -ForegroundColor Cyan

$task='UnfortunatelyHumanReadOnlyVerifierV5'
$legacyTask='UnfortunatelyHumanReadOnlyVerifier'
$verifierRoot=$null
$app=$null

function Stop-Safely([string]$Reason) {
  Disable-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue | Out-Null
  Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
  $cleanup='not needed'
  if ($script:verifierRoot -and (Test-Path -LiteralPath $script:verifierRoot)) {
    try {
      Remove-Item -LiteralPath $script:verifierRoot -Recurse -Force -ErrorAction Stop
      $cleanup='completed'
    } catch { $cleanup='held by Windows; the next V5 run will use a fresh folder automatically' }
  }
  $safeReason=($Reason -replace '[\r\n]+',' ').Trim()
  if (-not $safeReason) { $safeReason='Unknown local setup failure.' }
  if ($safeReason.Length -gt 500) { $safeReason=$safeReason.Substring(0,500) }
  $report=@(
    'Unfortunately Human V5 verifier stopped safely.'
    ('Time: '+(Get-Date).ToUniversalTime().ToString('o'))
    ('Reason: '+$safeReason)
    ('Failed-attempt cleanup: '+$cleanup)
    'YouTube writes attempted: NO'
    'Scheduled task enabled: NO'
    'OAuth tokens included in this report: NO'
  ) -join [Environment]::NewLine
  try {
    $desktop=[Environment]::GetFolderPath('Desktop')
    $reportPath=Join-Path $desktop 'UnfortunatelyHumanVerifier-V5-SAFE-ERROR.txt'
    [IO.File]::WriteAllText($reportPath,$report,[Text.UTF8Encoding]::new($false))
    Start-Process -FilePath 'notepad.exe' -ArgumentList @($reportPath)
  } catch {}
  [System.Windows.Forms.MessageBox]::Show($report,'Unfortunately Human V5 — setup stopped safely','OK','Error') | Out-Null
  Write-Host $report -ForegroundColor Red
  exit 1
}

try { $node=(Get-Command node.exe -ErrorAction Stop).Source }
catch { Stop-Safely 'Node.js was not found. Install Node.js 18 or newer, then run this package again.' }

# Every setup attempt gets a new state root. A stale/denied V4 or earlier V5
# folder is never overwritten. LOCALAPPDATA is preferred; USERPROFILE is an
# automatic fallback when endpoint protection blocks that location.
$attemptId=(Get-Date).ToUniversalTime().ToString('yyyyMMddHHmmss')+'-'+[Guid]::NewGuid().ToString('N').Substring(0,8)
$candidateParents=@($env:LOCALAPPDATA,$env:USERPROFILE) | Where-Object { $_ } | Select-Object -Unique
$provisionErrors=@()
foreach ($parent in $candidateParents) {
  $candidate=Join-Path $parent ('UnfortunatelyHumanVerifierV5-'+$attemptId)
  try {
    New-Item -ItemType Directory -Path $candidate -ErrorAction Stop | Out-Null
    $candidateApp=Join-Path $candidate 'app'
    New-Item -ItemType Directory -Path $candidateApp -ErrorAction Stop | Out-Null
    $probe=Join-Path $candidate '.write-test'
    [IO.File]::WriteAllText($probe,'v5',[Text.UTF8Encoding]::new($false))
    Remove-Item -LiteralPath $probe -Force
    foreach ($name in @('bridge.js','dpapi.ps1')) {
      Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination (Join-Path $candidateApp $name) -ErrorAction Stop
    }
    $script:verifierRoot=$candidate
    $script:app=$candidateApp
    break
  } catch {
    $provisionErrors += $_.Exception.Message
    try { Remove-Item -LiteralPath $candidate -Recurse -Force -ErrorAction SilentlyContinue } catch {}
  }
}
if (-not $verifierRoot -or -not $app) {
  Stop-Safely ('Windows blocked both private V5 locations: '+(($provisionErrors | Select-Object -First 2) -join ' | '))
}

try {
  $windowsIdentity=[Security.Principal.WindowsIdentity]::GetCurrent()
  $identityName=$windowsIdentity.Name
  $sid=$windowsIdentity.User.Value
  $aclGrant='*'+$sid+':(OI)(CI)F'
  & icacls.exe $verifierRoot '/inheritance:r' '/grant:r' $aclGrant '/T' '/C' '/Q' | Out-Null
  if ($LASTEXITCODE -ne 0) { Stop-Safely 'Windows could not restrict the fresh V5 folder to this account.' }
  # Confirm the hardened folder remains writable before any OAuth authorization.
  $postAclProbe=Join-Path $verifierRoot '.acl-write-test'
  [IO.File]::WriteAllText($postAclProbe,'v5',[Text.UTF8Encoding]::new($false))
  Remove-Item -LiteralPath $postAclProbe -Force
} catch { Stop-Safely ('Fresh V5 folder security check failed: '+$_.Exception.Message) }

function Test-DesktopOAuthJson([string]$Path) {
  try {
    $candidateDocument=Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json -ErrorAction Stop
    return [bool]($candidateDocument.installed.client_id)
  } catch { return $false }
}
$searchRoots=@(
  (Join-Path $env:USERPROFILE 'Downloads'),
  [Environment]::GetFolderPath('Desktop'),
  [Environment]::GetFolderPath('MyDocuments')
) | Select-Object -Unique
$validCandidates=@()
foreach ($root in $searchRoots) {
  if (Test-Path -LiteralPath $root) {
    $files=Get-ChildItem -LiteralPath $root -File -Filter 'client_secret*.json' -ErrorAction SilentlyContinue
    foreach ($file in $files) { if (Test-DesktopOAuthJson $file.FullName) { $validCandidates += $file } }
  }
}
$oauthPath=$null
if ($validCandidates.Count -eq 1) {
  $oauthPath=$validCandidates[0].FullName
  Write-Host ('Desktop OAuth JSON found automatically: '+$validCandidates[0].Name) -ForegroundColor Green
} else {
  $dialog=New-Object System.Windows.Forms.OpenFileDialog
  $dialog.Title='Select the Google Cloud Desktop OAuth client JSON (not a token)'
  $dialog.Filter='Google Desktop OAuth JSON (client_secret*.json)|client_secret*.json|JSON files (*.json)|*.json'
  $dialog.InitialDirectory=Join-Path $env:USERPROFILE 'Downloads'
  if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { Stop-Safely 'No Desktop OAuth JSON was selected.' }
  $oauthPath=$dialog.FileName
}
try { $oauthDocument=Get-Content -LiteralPath $oauthPath -Raw -Encoding UTF8 | ConvertFrom-Json -ErrorAction Stop }
catch { Stop-Safely 'The selected file is not valid JSON. Select the Google Cloud Desktop OAuth client JSON.' }
if (-not $oauthDocument.installed.client_id) { Stop-Safely 'The selected JSON is not a Desktop OAuth client. In Google Cloud, choose OAuth client type Desktop app.' }

Write-Host ''
Write-Host 'Two browser approvals will open: private Drive status, then READ-ONLY Unfortunately Human.'
Write-Host 'Choose @unfortunatelyhuman_ in the YouTube approval. A different channel is refused.'
$bridgePath=Join-Path $app 'bridge.js'
$nodeOutput=@(& $node $bridgePath '--home' $verifierRoot 'setup' $oauthPath 2>&1)
$nodeExit=$LASTEXITCODE
$nodeOutput | ForEach-Object { Write-Host $_ }
if ($nodeExit -ne 0) {
  $safeNodeError=$nodeOutput | ForEach-Object { [string]$_ } | Where-Object { $_ -like 'ERROR:*' } | Select-Object -Last 1
  if (-not $safeNodeError) { $safeNodeError='Verifier startup failed before authorization. The package did not enable a task.' }
  Stop-Safely $safeNodeError
}

try {
  $principal=New-ScheduledTaskPrincipal -UserId $identityName -LogonType Interactive -RunLevel Limited
  $arguments='"{0}" --home "{1}" poll' -f $bridgePath,$verifierRoot
  $action=New-ScheduledTaskAction -Execute $node -Argument $arguments -WorkingDirectory $app
  $login=New-ScheduledTaskTrigger -AtLogOn -User $identityName
  $periodic=New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(2)) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
  $settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 3) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
  Register-ScheduledTask -TaskName $task -Action $action -Trigger @($login,$periodic) -Principal $principal -Settings $settings -Description 'V5 read-only exact-channel verifier for @unfortunatelyhuman_; no YouTube write scope' -Force | Out-Null
  $pollOutput=@(& $node $bridgePath '--home' $verifierRoot 'poll' 2>&1)
  $pollExit=$LASTEXITCODE
  $pollOutput | ForEach-Object { Write-Host $_ }
  if ($pollExit -ne 0) {
    Disable-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue | Out-Null
    $safePollError=$pollOutput | ForEach-Object { [string]$_ } | Where-Object { $_ -like 'ERROR:*' } | Select-Object -Last 1
    if (-not $safePollError) { $safePollError='First read-only health check failed; the V5 task was disabled.' }
    Stop-Safely $safePollError
  }
  # Only after V5 is healthy, retire the old V4 task. Old local files are left
  # untouched for forensic/recovery review and contain no plaintext token.
  Disable-ScheduledTask -TaskName $legacyTask -ErrorAction SilentlyContinue | Out-Null
  Unregister-ScheduledTask -TaskName $legacyTask -Confirm:$false -ErrorAction SilentlyContinue
} catch {
  Disable-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue | Out-Null
  Stop-Safely ('Scheduled V5 verifier setup failed and was disabled: '+$_.Exception.Message)
}

Write-Host ''
Write-Host 'SAFE READY V5: exact channel verified read-only.' -ForegroundColor Green
Write-Host 'Return to Arena chat and type: OAuth done' -ForegroundColor Green
[System.Windows.Forms.MessageBox]::Show(
  "SAFE READY V5`r`n`r`nExact @unfortunatelyhuman_ identity verified read-only.`r`nNo YouTube write was possible.`r`n`r`nReturn to Arena chat and type: OAuth done",
  'Unfortunately Human V5 — READY','OK','Information'
) | Out-Null
