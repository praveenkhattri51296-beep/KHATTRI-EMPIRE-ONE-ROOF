# Installs a read-only verifier. It does not edit Studio, uploaders, videos, or channel settings.
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
$node=(Get-Command node.exe -ErrorAction Stop).Source
$verifierRoot=Join-Path $env:LOCALAPPDATA 'UnfortunatelyHumanVerifier'
$app=Join-Path $verifierRoot 'app'
New-Item -ItemType Directory -Path $app -Force | Out-Null
foreach ($name in @('bridge.js','dpapi.ps1')) {
  Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination (Join-Path $app $name) -Force
}
# Restrict the verifier directory to this Windows account before creating encrypted grants.
$identity=[Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls.exe $verifierRoot '/inheritance:r' '/grant:r' "${identity}:(OI)(CI)F" '/T' '/Q' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not restrict verifier directory permissions. Setup stopped.' }
$dialog=New-Object System.Windows.Forms.OpenFileDialog
$dialog.Title='Select a Desktop OAuth client JSON from Google Cloud (not a token)'
$dialog.Filter='JSON files (*.json)|*.json'
$dialog.InitialDirectory=Join-Path $env:USERPROFILE 'Downloads'
if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { throw 'No OAuth client selected. Nothing scheduled.' }
Write-Host ''
Write-Host 'Two browser approvals will open: private Drive status, then READ-ONLY Unfortunately Human.'
Write-Host 'Choose @unfortunatelyhuman_ in the YouTube approval. A different channel is refused.'
& $node (Join-Path $app 'bridge.js') setup $dialog.FileName
if ($LASTEXITCODE -ne 0) { throw 'Read-only verification failed. No scheduled task registered.' }
$task='UnfortunatelyHumanReadOnlyVerifier'
$principal=New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$arguments='"{0}" poll' -f (Join-Path $app 'bridge.js')
$action=New-ScheduledTaskAction -Execute $node -Argument $arguments -WorkingDirectory $app
$login=New-ScheduledTaskTrigger -AtLogOn -User $identity
$periodic=New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(2)) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 3) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName $task -Action $action -Trigger @($login,$periodic) -Principal $principal -Settings $settings -Description 'Read-only exact-channel verifier for @unfortunatelyhuman_; no YouTube write scope' -Force | Out-Null
& $node (Join-Path $app 'bridge.js') poll
if ($LASTEXITCODE -ne 0) { Disable-ScheduledTask -TaskName $task | Out-Null; throw 'First verification failed; task disabled.' }
Write-Host ''
Write-Host 'SAFE READY: read-only verifier installed. Send ONLY the short bridge code printed above.'
