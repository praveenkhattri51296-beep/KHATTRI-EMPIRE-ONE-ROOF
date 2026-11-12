$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()

$root=$PSScriptRoot
$uhZip=Join-Path $root 'UnfortunatelyHuman-ReadOnly-Verifier-v9.zip'
$vaultZip=Join-Path $root 'Owner-Secure-Vault-v2.zip'

function New-SecureRunRoot {
  $identity=[Security.Principal.WindowsIdentity]::GetCurrent()
  $grant='*'+$identity.User.Value+':(OI)(CI)F'
  $attempt=(Get-Date).ToUniversalTime().ToString('yyyyMMddHHmmss')+'-'+[Guid]::NewGuid().ToString('N').Substring(0,8)
  $parents=@($env:LOCALAPPDATA,$env:TEMP) | Where-Object { $_ } | Select-Object -Unique
  $errors=@()
  foreach ($parent in $parents) {
    $candidate=Join-Path $parent ('OwnerSecureControlCenterV14-'+$attempt)
    try {
      New-Item -ItemType Directory -Path $candidate -ErrorAction Stop|Out-Null
      & icacls.exe $candidate '/inheritance:r' '/grant:r' $grant '/Q'|Out-Null
      if ($LASTEXITCODE -ne 0) { throw 'Windows ACL restriction failed.' }
      $probe=Join-Path $candidate '.write-test'
      [IO.File]::WriteAllText($probe,'owner-only',[Text.UTF8Encoding]::new($false))
      Remove-Item -LiteralPath $probe -Force -ErrorAction Stop
      return $candidate
    } catch {
      $errors += $_.Exception.Message
      try { Remove-Item -LiteralPath $candidate -Recurse -Force -ErrorAction SilentlyContinue } catch {}
    }
  }
  throw ('Windows blocked both fresh owner-only staging locations: '+(($errors|Select-Object -First 2)-join ' | '))
}

function Prepare-Packages {
  if (-not (Test-Path -LiteralPath $uhZip) -or -not (Test-Path -LiteralPath $vaultZip)) { throw 'A required embedded package is missing. Extract the complete Owner Control Center V1.4 ZIP.' }
  $runRoot=$null
  try {
    # Every invocation uses a new path. A stale or endpoint-protection-locked
    # earlier attempt is never opened, overwritten, or deleted before setup.
    $runRoot=New-SecureRunRoot
    $packageRoot=Join-Path $runRoot 'packages'
    New-Item -ItemType Directory -Path $packageRoot -ErrorAction Stop|Out-Null
    Expand-Archive -LiteralPath $uhZip -DestinationPath $packageRoot -ErrorAction Stop
    Expand-Archive -LiteralPath $vaultZip -DestinationPath $packageRoot -ErrorAction Stop
    $uh=Join-Path $packageRoot 'UnfortunatelyHuman-ReadOnly-Verifier-v9'
    $vault=Join-Path $packageRoot 'Owner-Secure-Vault-v2'
    if (-not (Test-Path -LiteralPath (Join-Path $uh 'START-HERE.cmd')) -or -not (Test-Path -LiteralPath (Join-Path $vault 'START-HERE.cmd'))) { throw 'Embedded package validation failed after extraction.' }
    return [PSCustomObject]@{Root=$runRoot;UH=$uh;Vault=$vault}
  } catch {
    if ($runRoot) { try { Remove-Item -LiteralPath $runRoot -Recurse -Force -ErrorAction SilentlyContinue } catch {} }
    throw
  }
}

function Remove-Staging($Packages) {
  if ($Packages -and $Packages.Root) {
    try { Remove-Item -LiteralPath $Packages.Root -Recurse -Force -ErrorAction Stop } catch {}
  }
}

function Run-CmdPackage([string]$CmdPath) {
  if (-not (Test-Path -LiteralPath $CmdPath)) { throw 'Package launcher is missing after extraction.' }
  $start=New-Object Diagnostics.ProcessStartInfo
  $start.FileName='cmd.exe'
  $start.Arguments='/d /c ""'+$CmdPath+'""'
  $start.UseShellExecute=$true
  $process=[Diagnostics.Process]::Start($start)
  $process.WaitForExit()
  return $process.ExitCode
}

function Task-State([string]$Name) {
  try { return [string](Get-ScheduledTask -TaskName $Name -ErrorAction Stop).State }
  catch { return 'Not installed' }
}

$form=New-Object Windows.Forms.Form
$form.Text='Owner Secure Control Center V1.4'
$form.Size=New-Object Drawing.Size(820,610)
$form.StartPosition='CenterScreen'
$form.FormBorderStyle='FixedDialog'
$form.MaximizeBox=$false
$form.BackColor=[Drawing.Color]::FromArgb(15,19,27)
$form.ForeColor=[Drawing.Color]::White

$title=New-Object Windows.Forms.Label; $title.Text='OWNER SECURE CONTROL CENTER'; $title.Font=New-Object Drawing.Font('Segoe UI',19,[Drawing.FontStyle]::Bold); $title.ForeColor=[Drawing.Color]::FromArgb(75,220,170); $title.Location=New-Object Drawing.Point(28,20); $title.Size=New-Object Drawing.Size(740,44); $form.Controls.Add($title)
$sub=New-Object Windows.Forms.Label; $sub.Text='One launcher, isolated security boundaries: YouTube verifier and Personal Vault never share credentials.'; $sub.Location=New-Object Drawing.Point(30,68); $sub.Size=New-Object Drawing.Size(740,30); $form.Controls.Add($sub)

$truth=New-Object Windows.Forms.TextBox
$truth.Multiline=$true; $truth.ReadOnly=$true; $truth.ScrollBars='Vertical'; $truth.Location=New-Object Drawing.Point(30,108); $truth.Size=New-Object Drawing.Size(740,220); $truth.BackColor=[Drawing.Color]::FromArgb(26,32,43); $truth.ForeColor=[Drawing.Color]::White
$truth.Text=@"
CURRENT HONEST BOUNDARY

1. Unfortunately Human V9 proves exact @unfortunatelyhuman_ + UC identity with youtube.readonly. It cannot edit, upload or apply branding.
2. Owner Secure Vault V2 creates, fully verifies and test-restores an encrypted backup. Optional weekly snapshots use Windows DPAPI and a limited scheduled task.
3. Google-required consent cannot be bypassed. Branding write authorization is a later one-time phase only after exact identity proof and current-value backup.
4. Babloo/Toonbaazi channel identity is not yet authorized. No rename or new-channel claim is made here.
5. No module deletes original personal files, existing videos or verified vault snapshots.
"@
$form.Controls.Add($truth)

$status=New-Object Windows.Forms.Label; $status.Location=New-Object Drawing.Point(30,342); $status.Size=New-Object Drawing.Size(740,60); $status.ForeColor=[Drawing.Color]::LightSkyBlue; $form.Controls.Add($status)
function Refresh-Status { $status.Text='Unfortunately Human verifier task: '+(Task-State 'UnfortunatelyHumanReadOnlyVerifierV9')+"`r`nPersonal Vault weekly task: "+(Task-State 'OwnerSecureVaultV2Backup') }
Refresh-Status

$runAll=New-Object Windows.Forms.Button; $runAll.Text='RUN ONE-TIME SECURE SETUP'; $runAll.Location=New-Object Drawing.Point(30,418); $runAll.Size=New-Object Drawing.Size(350,48); $runAll.BackColor=[Drawing.Color]::FromArgb(35,125,95); $runAll.ForeColor=[Drawing.Color]::White; $runAll.Font=New-Object Drawing.Font('Segoe UI',10,[Drawing.FontStyle]::Bold); $form.Controls.Add($runAll)
$openUH=New-Object Windows.Forms.Button; $openUH.Text='Run YouTube verifier only'; $openUH.Location=New-Object Drawing.Point(400,418); $openUH.Size=New-Object Drawing.Size(180,48); $form.Controls.Add($openUH)
$openVault=New-Object Windows.Forms.Button; $openVault.Text='Run Vault V2 only'; $openVault.Location=New-Object Drawing.Point(590,418); $openVault.Size=New-Object Drawing.Size(180,48); $form.Controls.Add($openVault)
$refresh=New-Object Windows.Forms.Button; $refresh.Text='Refresh status'; $refresh.Location=New-Object Drawing.Point(30,490); $refresh.Size=New-Object Drawing.Size(180,40); $refresh.Add_Click({Refresh-Status}); $form.Controls.Add($refresh)
$readme=New-Object Windows.Forms.Button; $readme.Text='Open security guide'; $readme.Location=New-Object Drawing.Point(220,490); $readme.Size=New-Object Drawing.Size(180,40); $readme.Add_Click({Start-Process notepad.exe (Join-Path $root 'README.md')}); $form.Controls.Add($readme)
$close=New-Object Windows.Forms.Button; $close.Text='Close'; $close.Location=New-Object Drawing.Point(590,490); $close.Size=New-Object Drawing.Size(180,40); $close.Add_Click({$form.Close()}); $form.Controls.Add($close)

$openUH.Add_Click({
  $p=$null
  try { $p=Prepare-Packages; $code=Run-CmdPackage (Join-Path $p.UH 'START-HERE.cmd'); Refresh-Status; if($code -ne 0){throw 'YouTube verifier stopped safely. Read its visible V9 report.'} }
  catch {[Windows.Forms.MessageBox]::Show($_.Exception.Message,'Control Center','OK','Error')|Out-Null}
  finally { Remove-Staging $p }
})
$openVault.Add_Click({
  $p=$null
  try { $p=Prepare-Packages; $code=Run-CmdPackage (Join-Path $p.Vault 'START-HERE.cmd'); Refresh-Status; if($code -ne 0){throw 'Vault setup was not completed. No original was deleted.'} }
  catch {[Windows.Forms.MessageBox]::Show($_.Exception.Message,'Control Center','OK','Error')|Out-Null}
  finally { Remove-Staging $p }
})
$runAll.Add_Click({
  $runAll.Enabled=$false
  $p=$null
  try {
    $p=Prepare-Packages
    [Windows.Forms.MessageBox]::Show('Phase 1 opens the exact-channel READ-ONLY verifier. Follow only its file picker and Google approvals.','One-Time Setup - Phase 1 of 2','OK','Information')|Out-Null
    $code=Run-CmdPackage (Join-Path $p.UH 'START-HERE.cmd')
    if ($code -ne 0) { throw 'Phase 1 stopped safely. Vault setup was not started; read the visible V9 report.' }
    [Windows.Forms.MessageBox]::Show('Phase 1 completed. Phase 2 now opens Owner Secure Vault V2. Choose the important source folder and encrypted backup destination.','One-Time Setup - Phase 2 of 2','OK','Information')|Out-Null
    $code=Run-CmdPackage (Join-Path $p.Vault 'START-HERE.cmd')
    if ($code -ne 0) { throw 'Phase 2 was not completed. No personal original was deleted.' }
    Refresh-Status
    [Windows.Forms.MessageBox]::Show("FOUNDATION READY`r`n`r`nExact read-only channel verifier and verified-restorable Personal Vault V2 completed.`r`nReturn to Arena and type: One-time setup done",'Owner Secure Control Center','OK','Information')|Out-Null
  } catch {
    Refresh-Status
    [Windows.Forms.MessageBox]::Show($_.Exception.Message,'Owner Secure Control Center - stopped safely','OK','Error')|Out-Null
  } finally { Remove-Staging $p; $runAll.Enabled=$true }
})

[void]$form.ShowDialog()
