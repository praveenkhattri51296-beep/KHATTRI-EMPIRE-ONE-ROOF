# Installs a read-only verifier. It does not edit Studio, uploaders, videos, or channel settings.
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
$Host.UI.RawUI.WindowTitle='Unfortunately Human — Safe Read-Only Setup V4'
Write-Host '============================================================' -ForegroundColor Cyan
Write-Host ' Unfortunately Human V4 started successfully' -ForegroundColor Cyan
Write-Host ' Read-only verification only — no YouTube writes' -ForegroundColor Green
Write-Host '============================================================' -ForegroundColor Cyan

function Stop-Safely([string]$Reason) {
  $safeReason=($Reason -replace '[\r\n]+',' ').Trim()
  if (-not $safeReason) { $safeReason='Unknown local setup failure.' }
  if ($safeReason.Length -gt 500) { $safeReason=$safeReason.Substring(0,500) }
  $report=@(
    'Unfortunately Human verifier stopped safely.'
    ('Time: '+(Get-Date).ToUniversalTime().ToString('o'))
    ('Reason: '+$safeReason)
    'YouTube writes attempted: NO'
    'Scheduled task enabled: NO'
    'OAuth tokens included in this report: NO'
  ) -join [Environment]::NewLine
  try {
    $desktop=[Environment]::GetFolderPath('Desktop')
    $reportPath=Join-Path $desktop 'UnfortunatelyHumanVerifier-SAFE-ERROR.txt'
    [IO.File]::WriteAllText($reportPath,$report,[Text.UTF8Encoding]::new($false))
    Start-Process -FilePath 'notepad.exe' -ArgumentList @($reportPath)
  } catch {}
  [System.Windows.Forms.MessageBox]::Show($report,'Unfortunately Human — setup stopped safely','OK','Error') | Out-Null
  Write-Host $report -ForegroundColor Red
  exit 1
}

try { $node=(Get-Command node.exe -ErrorAction Stop).Source }
catch { Stop-Safely 'Node.js was not found. Install Node.js 18 or newer, then run this package again.' }
$verifierRoot=Join-Path $env:LOCALAPPDATA 'UnfortunatelyHumanVerifier'
$app=Join-Path $verifierRoot 'app'
try {
  New-Item -ItemType Directory -Path $app -Force | Out-Null
  foreach ($name in @('bridge.js','dpapi.ps1')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination (Join-Path $app $name) -Force
  }
  $identity=[Security.Principal.WindowsIdentity]::GetCurrent().Name
  & icacls.exe $verifierRoot '/inheritance:r' '/grant:r' "${identity}:(OI)(CI)F" '/T' '/Q' | Out-Null
  if ($LASTEXITCODE -ne 0) { Stop-Safely 'Windows could not restrict the local verifier folder to this account.' }
} catch { Stop-Safely ('Local protected-folder setup failed: '+$_.Exception.Message) }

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
$nodeOutput=@(& $node (Join-Path $app 'bridge.js') setup $oauthPath 2>&1)
$nodeExit=$LASTEXITCODE
$nodeOutput | ForEach-Object { Write-Host $_ }
if ($nodeExit -ne 0) {
  $safeNodeError=$nodeOutput | ForEach-Object { [string]$_ } | Where-Object { $_ -like 'ERROR:*' } | Select-Object -Last 1
  if (-not $safeNodeError) { $safeNodeError='Verifier startup failed before authorization. The package did not enable a task.' }
  Stop-Safely $safeNodeError
}

$task='UnfortunatelyHumanReadOnlyVerifier'
try {
  $principal=New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
  $arguments='"{0}" poll' -f (Join-Path $app 'bridge.js')
  $action=New-ScheduledTaskAction -Execute $node -Argument $arguments -WorkingDirectory $app
  $login=New-ScheduledTaskTrigger -AtLogOn -User $identity
  $periodic=New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(2)) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
  $settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 3) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
  Register-ScheduledTask -TaskName $task -Action $action -Trigger @($login,$periodic) -Principal $principal -Settings $settings -Description 'Read-only exact-channel verifier for @unfortunatelyhuman_; no YouTube write scope' -Force | Out-Null
  $pollOutput=@(& $node (Join-Path $app 'bridge.js') poll 2>&1)
  $pollExit=$LASTEXITCODE
  $pollOutput | ForEach-Object { Write-Host $_ }
  if ($pollExit -ne 0) {
    Disable-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue | Out-Null
    $safePollError=$pollOutput | ForEach-Object { [string]$_ } | Where-Object { $_ -like 'ERROR:*' } | Select-Object -Last 1
    if (-not $safePollError) { $safePollError='First read-only health check failed; the task was disabled.' }
    Stop-Safely $safePollError
  }
} catch {
  Disable-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue | Out-Null
  Stop-Safely ('Scheduled verifier setup failed and was disabled: '+$_.Exception.Message)
}
Write-Host ''
Write-Host 'SAFE READY: read-only verifier installed. Send ONLY the short bridge code printed above.'
