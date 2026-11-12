# V7 installs a read-only verifier. It cannot edit Studio, videos, branding, or channel settings.
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
$Host.UI.RawUI.WindowTitle='Unfortunately Human - Safe Read-Only Setup V7'
Write-Host '============================================================' -ForegroundColor Cyan
Write-Host ' Unfortunately Human V7 started successfully' -ForegroundColor Cyan
Write-Host ' Read-only verification only - no YouTube writes' -ForegroundColor Green
Write-Host ' Native-error capture and fresh-folder recovery enabled' -ForegroundColor Green
Write-Host '============================================================' -ForegroundColor Cyan

$task='UnfortunatelyHumanReadOnlyVerifierV7'
$priorTasks=@('UnfortunatelyHumanReadOnlyVerifierV6','UnfortunatelyHumanReadOnlyVerifierV5','UnfortunatelyHumanReadOnlyVerifier')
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
    } catch { $cleanup='held by Windows; the next V7 run will use a fresh folder automatically' }
  }
  $safeReason=($Reason -replace '[\r\n]+',' ').Trim()
  if (-not $safeReason) { $safeReason='Unknown local setup failure.' }
  if ($safeReason.Length -gt 500) { $safeReason=$safeReason.Substring(0,500) }
  $report=@(
    'Unfortunately Human V7 verifier stopped safely.'
    ('Time: '+(Get-Date).ToUniversalTime().ToString('o'))
    ('Reason: '+$safeReason)
    ('Failed-attempt cleanup: '+$cleanup)
    'YouTube writes attempted: NO'
    'Scheduled task enabled: NO'
    'OAuth tokens included in this report: NO'
  ) -join [Environment]::NewLine
  try {
    $desktop=[Environment]::GetFolderPath('Desktop')
    $reportPath=Join-Path $desktop 'UnfortunatelyHumanVerifier-V7-SAFE-ERROR.txt'
    [IO.File]::WriteAllText($reportPath,$report,[Text.UTF8Encoding]::new($false))
    Start-Process -FilePath 'notepad.exe' -ArgumentList @($reportPath)
  } catch {}
  [System.Windows.Forms.MessageBox]::Show($report,'Unfortunately Human V7 - setup stopped safely','OK','Error') | Out-Null
  Write-Host $report -ForegroundColor Red
  exit 1
}

# Invoke Node through .NET instead of PowerShell's native-command pipeline.
# PowerShell 5 can otherwise turn a harmless stderr line into a terminating
# NativeCommandError before the installer can capture and explain it.
function Invoke-NativeCapture([string]$FilePath,[string[]]$Arguments) {
  foreach ($argument in $Arguments) {
    if ($argument.Contains('"')) { throw 'Unsafe quote in native-process argument.' }
  }
  $quoted=($Arguments | ForEach-Object { '"'+$_+'"' }) -join ' '
  $start=New-Object System.Diagnostics.ProcessStartInfo
  $start.FileName=$FilePath
  $start.Arguments=$quoted
  $start.UseShellExecute=$false
  $start.CreateNoWindow=$true
  $start.RedirectStandardOutput=$true
  $start.RedirectStandardError=$true
  $process=New-Object System.Diagnostics.Process
  $process.StartInfo=$start
  if (-not $process.Start()) { throw 'Windows refused to start the verifier process.' }
  $stdoutTask=$process.StandardOutput.ReadToEndAsync()
  $stderrTask=$process.StandardError.ReadToEndAsync()
  $process.WaitForExit()
  $stdout=$stdoutTask.Result
  $stderr=$stderrTask.Result
  return [PSCustomObject]@{ ExitCode=$process.ExitCode; StdOut=$stdout; StdErr=$stderr }
}

function Get-SafeNativeFailure([string]$Text,[string]$Fallback) {
  $safeLine=($Text -split '[\r\n]+' | Where-Object { $_ -like 'ERROR:*' } | Select-Object -Last 1)
  if ($safeLine) { return ($safeLine -replace '[\r\n]+',' ') }
  if ($Text -match '(?i)\b(EACCES|EPERM)\b') { return 'Node.js was denied local file access. V7 stopped before OAuth and cleaned the attempt.' }
  if ($Text -match '(?i)\bENOENT\b') { return 'Node.js could not locate a required local package file. Extract the complete V7 ZIP before running it.' }
  if ($Text -match '(?i)Windows credential protection failed') { return 'Windows DPAPI credential protection failed before OAuth.' }
  return $Fallback
}

trap { Stop-Safely ('Unexpected V7 setup failure: '+$_.Exception.Message) }

try { $node=(Get-Command node.exe -ErrorAction Stop).Source }
catch { Stop-Safely 'Node.js was not found. Install Node.js 18 or newer, then run this package again.' }

# Every setup attempt gets a new state root. Earlier failed folders are never
# reused. Critically, V7 runs the real Node+DPAPI probe AFTER applying the SID
# ACL in each candidate. An EPERM/EACCES candidate is abandoned before OAuth,
# then USERPROFILE is tried automatically instead of stopping at LOCALAPPDATA.
$attemptId=(Get-Date).ToUniversalTime().ToString('yyyyMMddHHmmss')+'-'+[Guid]::NewGuid().ToString('N').Substring(0,8)
$candidateParents=@($env:LOCALAPPDATA,$env:USERPROFILE) | Where-Object { $_ } | Select-Object -Unique
$provisionErrors=@()
$windowsIdentity=[Security.Principal.WindowsIdentity]::GetCurrent()
$identityName=$windowsIdentity.Name
$sid=$windowsIdentity.User.Value
$aclGrant='*'+$sid+':(OI)(CI)F'
Write-Host 'Checking private locations with Node.js, local storage, and Windows credential protection...' -ForegroundColor Cyan
foreach ($parent in $candidateParents) {
  $candidate=Join-Path $parent ('UnfortunatelyHumanVerifierV7-'+$attemptId)
  $candidateApp=Join-Path $candidate 'app'
  try {
    New-Item -ItemType Directory -Path $candidate -ErrorAction Stop | Out-Null
    New-Item -ItemType Directory -Path $candidateApp -ErrorAction Stop | Out-Null
    $probe=Join-Path $candidate '.powershell-write-test'
    [IO.File]::WriteAllText($probe,'v7',[Text.UTF8Encoding]::new($false))
    Remove-Item -LiteralPath $probe -Force -ErrorAction Stop
    foreach ($name in @('bridge.js','dpapi.ps1')) {
      Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination (Join-Path $candidateApp $name) -ErrorAction Stop
    }
    & icacls.exe $candidate '/inheritance:r' '/grant:r' $aclGrant '/T' '/C' '/Q' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Windows ACL restriction failed for this candidate.' }
    $postAclProbe=Join-Path $candidate '.acl-write-test'
    [IO.File]::WriteAllText($postAclProbe,'v7',[Text.UTF8Encoding]::new($false))
    Remove-Item -LiteralPath $postAclProbe -Force -ErrorAction Stop
    $candidateBridge=Join-Path $candidateApp 'bridge.js'
    $candidatePreflight=Invoke-NativeCapture $node @($candidateBridge,'--home',$candidate,'probe')
    if ($candidatePreflight.ExitCode -ne 0) {
      throw (Get-SafeNativeFailure ($candidatePreflight.StdOut+$candidatePreflight.StdErr) 'Node/DPAPI preflight failed in this candidate.')
    }
    $script:verifierRoot=$candidate
    $script:app=$candidateApp
    $script:bridgePath=$candidateBridge
    $preflight=$candidatePreflight
    break
  } catch {
    $safeCandidateError=Get-SafeNativeFailure $_.Exception.Message 'Windows blocked this private verifier location.'
    $provisionErrors += $safeCandidateError
    try { Remove-Item -LiteralPath $candidate -Recurse -Force -ErrorAction SilentlyContinue } catch {}
  }
}
if (-not $verifierRoot -or -not $app -or -not $bridgePath) {
  Stop-Safely ('Windows denied verified Node execution in all private locations before OAuth: '+(($provisionErrors | Select-Object -First 2) -join ' | '))
}
Write-Host 'Node and encrypted local storage preflight passed in an owner-only location.' -ForegroundColor Green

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

# Normalize the validated client into the already-probed private V7 folder.
# Node never needs to reopen a Downloads/OneDrive file that endpoint protection
# may allow PowerShell, but deny to node.exe.
$privateOAuthPath=Join-Path $verifierRoot 'oauth-client-input.json'
try {
  $normalizedOAuth=$oauthDocument | ConvertTo-Json -Depth 10
  [IO.File]::WriteAllText($privateOAuthPath,$normalizedOAuth,[Text.UTF8Encoding]::new($false))
  if (-not (Test-DesktopOAuthJson $privateOAuthPath)) { throw 'Private OAuth copy failed read-back validation.' }
} catch { Stop-Safely ('Could not stage the validated OAuth client inside the private V7 folder: '+$_.Exception.Message) }

Write-Host ''
Write-Host 'Two browser approvals will open: private Drive status, then READ-ONLY Unfortunately Human.'
Write-Host 'Choose @unfortunatelyhuman_ in the YouTube approval. A different channel is refused.'
try { $setupResult=Invoke-NativeCapture $node @($bridgePath,'--home',$verifierRoot,'setup',$privateOAuthPath) }
catch {
  Remove-Item -LiteralPath $privateOAuthPath -Force -ErrorAction SilentlyContinue
  Stop-Safely ('Verifier process could not start: '+$_.Exception.Message)
}
Remove-Item -LiteralPath $privateOAuthPath -Force -ErrorAction SilentlyContinue
if ($setupResult.StdOut) { Write-Host $setupResult.StdOut.Trim() }
if ($setupResult.ExitCode -ne 0) {
  Stop-Safely (Get-SafeNativeFailure ($setupResult.StdOut+$setupResult.StdErr) 'Verifier setup failed safely before task activation. No YouTube write was possible.')
}

try {
  $principal=New-ScheduledTaskPrincipal -UserId $identityName -LogonType Interactive -RunLevel Limited
  $arguments='"{0}" --home "{1}" poll' -f $bridgePath,$verifierRoot
  $action=New-ScheduledTaskAction -Execute $node -Argument $arguments -WorkingDirectory $app
  $login=New-ScheduledTaskTrigger -AtLogOn -User $identityName
  $periodic=New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(2)) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
  $settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 3) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
  Register-ScheduledTask -TaskName $task -Action $action -Trigger @($login,$periodic) -Principal $principal -Settings $settings -Description 'V7 read-only exact-channel verifier for @unfortunatelyhuman_; no YouTube write scope' -Force | Out-Null
  $pollResult=Invoke-NativeCapture $node @($bridgePath,'--home',$verifierRoot,'poll')
  if ($pollResult.StdOut) { Write-Host $pollResult.StdOut.Trim() }
  if ($pollResult.ExitCode -ne 0) {
    Disable-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue | Out-Null
    Stop-Safely (Get-SafeNativeFailure ($pollResult.StdOut+$pollResult.StdErr) 'First read-only health check failed; the V7 task was disabled.')
  }
  foreach ($priorTask in $priorTasks) {
    Disable-ScheduledTask -TaskName $priorTask -ErrorAction SilentlyContinue | Out-Null
    Unregister-ScheduledTask -TaskName $priorTask -Confirm:$false -ErrorAction SilentlyContinue
  }
} catch {
  Disable-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue | Out-Null
  Stop-Safely ('Scheduled V7 verifier setup failed and was disabled: '+$_.Exception.Message)
}

Write-Host ''
Write-Host 'SAFE READY V7: exact channel verified read-only.' -ForegroundColor Green
Write-Host 'Return to Arena chat and type: OAuth done' -ForegroundColor Green
[System.Windows.Forms.MessageBox]::Show(
  "SAFE READY V7`r`n`r`nExact @unfortunatelyhuman_ identity verified read-only.`r`nNo YouTube write was possible.`r`n`r`nReturn to Arena chat and type: OAuth done",
  'Unfortunately Human V7 - READY','OK','Information'
) | Out-Null
