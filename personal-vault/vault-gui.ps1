# SAFETY HOLD: legacy setup can overwrite settings and automatically delete paths.
# This source-only guard does not affect historical ZIPs or installed copies.
Write-Host 'Personal Vault V2 setup is on safety hold. No files or tasks were changed.'
exit 2

$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Security
[System.Windows.Forms.Application]::EnableVisualStyles()

$scriptRoot=$PSScriptRoot
$script:completed=$false
$vaultScript=Join-Path $scriptRoot 'vault.js'
$autoScript=Join-Path $scriptRoot 'auto-backup.ps1'
$node=$null
try { $node=(Get-Command node.exe -ErrorAction Stop).Source }
catch {
  [Windows.Forms.MessageBox]::Show('Node.js LTS was not found. Install official Node.js LTS, then reopen this package.','Owner Vault V2','OK','Error')|Out-Null
  exit 2
}

function Quote-Arg([string]$Value) {
  if ($Value.Contains('"')) { throw 'A selected path contains an unsupported quote character.' }
  return '"'+$Value+'"'
}

function Invoke-Vault([string[]]$Arguments,[string]$Passphrase,[string]$Confirmation) {
  $start=New-Object Diagnostics.ProcessStartInfo
  $start.FileName=$node
  $allArguments=@($vaultScript)+@($Arguments)
  $start.Arguments=(($allArguments|ForEach-Object { Quote-Arg $_ }) -join ' ')
  $start.UseShellExecute=$false
  $start.CreateNoWindow=$true
  $start.RedirectStandardInput=$true
  $start.RedirectStandardOutput=$true
  $start.RedirectStandardError=$true
  $process=New-Object Diagnostics.Process
  $process.StartInfo=$start
  if (-not $process.Start()) { throw 'Windows refused to start the local vault engine.' }
  $payload=@{passphrase=$Passphrase;confirmation=$Confirmation}|ConvertTo-Json -Compress
  $process.StandardInput.Write($payload)
  $process.StandardInput.Close()
  $payload=$null
  $stdoutTask=$process.StandardOutput.ReadToEndAsync()
  $stderrTask=$process.StandardError.ReadToEndAsync()
  $process.WaitForExit()
  return [PSCustomObject]@{ExitCode=$process.ExitCode;StdOut=$stdoutTask.Result;StdErr=$stderrTask.Result}
}

function Safe-ProcessError($Result,[string]$Fallback) {
  if ($Result -and $Result.StdErr) {
    try {
      $parsed=$Result.StdErr|ConvertFrom-Json
      if ($parsed.error) { return [string]$parsed.error }
    } catch {}
  }
  return $Fallback
}

function Install-Automation([string]$Source,[string]$Output,[string]$Passphrase) {
  $stateRoot=Join-Path $env:LOCALAPPDATA 'OwnerSecureVaultV2'
  New-Item -ItemType Directory -Path $stateRoot -Force|Out-Null
  Copy-Item -LiteralPath $vaultScript -Destination (Join-Path $stateRoot 'vault.js') -Force
  Copy-Item -LiteralPath $autoScript -Destination (Join-Path $stateRoot 'auto-backup.ps1') -Force
  $settings=@{version=2;source=$Source;output=$Output;passphrase=$Passphrase}|ConvertTo-Json -Compress
  $bytes=[Text.Encoding]::UTF8.GetBytes($settings)
  $protected=[Security.Cryptography.ProtectedData]::Protect($bytes,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
  [Array]::Clear($bytes,0,$bytes.Length)
  $settings=$null
  [IO.File]::WriteAllText((Join-Path $stateRoot 'settings.dpapi'),[Convert]::ToBase64String($protected),[Text.UTF8Encoding]::new($false))
  [Array]::Clear($protected,0,$protected.Length)
  $identity=[Security.Principal.WindowsIdentity]::GetCurrent()
  $sid=$identity.User.Value
  $grant='*'+$sid+':(OI)(CI)F'
  & icacls.exe $stateRoot '/inheritance:r' '/grant:r' $grant '/T' '/C' '/Q'|Out-Null
  if ($LASTEXITCODE -ne 0) { throw 'Windows could not restrict automatic-backup settings to this account.' }
  $task='OwnerSecureVaultV2Backup'
  $principal=New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Limited
  $autoPath=Join-Path $stateRoot 'auto-backup.ps1'
  $actionArgs='-NoProfile -ExecutionPolicy Bypass -File "'+$autoPath+'"'
  $action=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $actionArgs -WorkingDirectory $stateRoot
  $trigger=New-ScheduledTaskTrigger -Weekly -WeeksInterval 1 -DaysOfWeek Sunday -At '8:00 PM'
  $settingsTask=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 6) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
  Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Principal $principal -Settings $settingsTask -Description 'Owner-only weekly encrypted Personal Vault V2 snapshot; no cloud credential or plaintext upload' -Force|Out-Null
  return $stateRoot
}

$form=New-Object Windows.Forms.Form
$form.Text='Owner Secure Vault V2 - One-Time Setup'
$form.Size=New-Object Drawing.Size(760,590)
$form.StartPosition='CenterScreen'
$form.MaximizeBox=$false
$form.FormBorderStyle='FixedDialog'
$form.BackColor=[Drawing.Color]::FromArgb(18,22,30)
$form.ForeColor=[Drawing.Color]::White

$title=New-Object Windows.Forms.Label
$title.Text='OWNER SECURE VAULT V2'
$title.Font=New-Object Drawing.Font('Segoe UI',18,[Drawing.FontStyle]::Bold)
$title.ForeColor=[Drawing.Color]::FromArgb(65,220,170)
$title.Location=New-Object Drawing.Point(28,20)
$title.Size=New-Object Drawing.Size(680,42)
$form.Controls.Add($title)

$intro=New-Object Windows.Forms.Label
$intro.Text='Local AES-256-GCM vault | visible progress | automatic verify + test restore | optional weekly DPAPI-protected snapshots'
$intro.Location=New-Object Drawing.Point(30,66)
$intro.Size=New-Object Drawing.Size(690,38)
$form.Controls.Add($intro)

function Add-PathRow([string]$label,[int]$top) {
  $l=New-Object Windows.Forms.Label; $l.Text=$label; $l.Location=New-Object Drawing.Point(30,$top); $l.Size=New-Object Drawing.Size(690,22); $form.Controls.Add($l)
  $t=New-Object Windows.Forms.TextBox; $t.Location=New-Object Drawing.Point(30,($top+24)); $t.Size=New-Object Drawing.Size(590,26); $t.ReadOnly=$true; $form.Controls.Add($t)
  $b=New-Object Windows.Forms.Button; $b.Text='Browse...'; $b.Location=New-Object Drawing.Point(630,($top+22)); $b.Size=New-Object Drawing.Size(90,30); $form.Controls.Add($b)
  return @($t,$b)
}
$sourceRow=Add-PathRow '1. Folder containing the important personal files to protect:' 112
$outputRow=Add-PathRow '2. Destination for encrypted .pvault snapshots (choose a local Drive/Dropbox sync folder for automatic cloud backup):' 184
$sourceText=$sourceRow[0]; $sourceButton=$sourceRow[1]
$outputText=$outputRow[0]; $outputButton=$outputRow[1]

$sourceButton.Add_Click({
  $d=New-Object Windows.Forms.FolderBrowserDialog; $d.Description='Choose the important personal source folder'; $d.ShowNewFolderButton=$false
  if ($d.ShowDialog() -eq 'OK') { $sourceText.Text=$d.SelectedPath }
})
$outputButton.Add_Click({
  $d=New-Object Windows.Forms.FolderBrowserDialog; $d.Description='Choose the encrypted backup destination'; $d.ShowNewFolderButton=$true
  if ($d.ShowDialog() -eq 'OK') { $outputText.Text=$d.SelectedPath }
})

$p1Label=New-Object Windows.Forms.Label; $p1Label.Text='3. NEW recovery passphrase (never send it in chat; keep an offline copy):'; $p1Label.Location=New-Object Drawing.Point(30,260); $p1Label.Size=New-Object Drawing.Size(690,22); $form.Controls.Add($p1Label)
$pass1=New-Object Windows.Forms.TextBox; $pass1.Location=New-Object Drawing.Point(30,284); $pass1.Size=New-Object Drawing.Size(335,27); $pass1.UseSystemPasswordChar=$true; $form.Controls.Add($pass1)
$pass2=New-Object Windows.Forms.TextBox; $pass2.Location=New-Object Drawing.Point(385,284); $pass2.Size=New-Object Drawing.Size(335,27); $pass2.UseSystemPasswordChar=$true; $form.Controls.Add($pass2)
$confirmLabel=New-Object Windows.Forms.Label; $confirmLabel.Text='Passphrase'; $confirmLabel.Location=New-Object Drawing.Point(30,313); $confirmLabel.Size=New-Object Drawing.Size(335,20); $form.Controls.Add($confirmLabel)
$confirmLabel2=New-Object Windows.Forms.Label; $confirmLabel2.Text='Confirm passphrase'; $confirmLabel2.Location=New-Object Drawing.Point(385,313); $confirmLabel2.Size=New-Object Drawing.Size(335,20); $form.Controls.Add($confirmLabel2)

$autoCheck=New-Object Windows.Forms.CheckBox
$autoCheck.Text='Enable owner-only weekly automatic snapshots (Sunday 8 PM; passphrase protected by Windows DPAPI)'
$autoCheck.Checked=$true; $autoCheck.Location=New-Object Drawing.Point(30,350); $autoCheck.Size=New-Object Drawing.Size(690,28); $form.Controls.Add($autoCheck)

$warning=New-Object Windows.Forms.Label
$warning.Text='This tool never deletes originals or old verified snapshots. A compromised/unlocked Windows account can access DPAPI-protected automation. Keep the recovery passphrase offline.'
$warning.ForeColor=[Drawing.Color]::FromArgb(255,190,90); $warning.Location=New-Object Drawing.Point(30,386); $warning.Size=New-Object Drawing.Size(690,42); $form.Controls.Add($warning)

$status=New-Object Windows.Forms.Label; $status.Text='READY - choose both folders and enter a new passphrase.'; $status.Location=New-Object Drawing.Point(30,438); $status.Size=New-Object Drawing.Size(690,44); $status.ForeColor=[Drawing.Color]::LightSkyBlue; $form.Controls.Add($status)
$run=New-Object Windows.Forms.Button; $run.Text='CREATE + VERIFY + TEST RESTORE'; $run.Location=New-Object Drawing.Point(30,492); $run.Size=New-Object Drawing.Size(420,42); $run.BackColor=[Drawing.Color]::FromArgb(35,125,95); $run.ForeColor=[Drawing.Color]::White; $run.Font=New-Object Drawing.Font('Segoe UI',10,[Drawing.FontStyle]::Bold); $form.Controls.Add($run)
$close=New-Object Windows.Forms.Button; $close.Text='Close'; $close.Location=New-Object Drawing.Point(570,492); $close.Size=New-Object Drawing.Size(150,42); $close.Add_Click({$form.Close()}); $form.Controls.Add($close)

$run.Add_Click({
  $run.Enabled=$false
  try {
    $source=$sourceText.Text.Trim(); $output=$outputText.Text.Trim(); $p1=$pass1.Text; $p2=$pass2.Text
    if (-not $source -or -not (Test-Path -LiteralPath $source -PathType Container)) { throw 'Choose an existing source folder.' }
    if (-not $output -or -not (Test-Path -LiteralPath $output -PathType Container)) { throw 'Choose an existing encrypted-backup destination.' }
    $sourceFull=[IO.Path]::GetFullPath($source).TrimEnd('\')
    $outputFull=[IO.Path]::GetFullPath($output).TrimEnd('\')
    if ($outputFull -eq $sourceFull -or $outputFull.StartsWith($sourceFull+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Backup destination must be outside the source folder.' }
    if ([Text.Encoding]::UTF8.GetByteCount($p1) -lt 16) { throw 'Passphrase must be at least 16 bytes; use a long unique phrase.' }
    if ($p1 -cne $p2) { throw 'Passphrases do not match.' }
    $stamp=(Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss')
    $vault=Join-Path $outputFull ('Personal-Initial-'+$stamp+'-'+[Guid]::NewGuid().ToString('N').Substring(0,6)+'.pvault')
    $status.Text='STEP 1/3 - Encrypting locally. Originals will not be deleted...'; $form.Refresh()
    $created=Invoke-Vault -Arguments @('create','--source',$sourceFull,'--output',$vault,'--passphrase-stdin') -Passphrase $p1 -Confirmation $p2
    if ($created.ExitCode -ne 0) { throw (Safe-ProcessError $created 'Encrypted vault creation failed safely.') }
    $status.Text='STEP 2/3 - Authenticating and hashing every encrypted file...'; $form.Refresh()
    $verified=Invoke-Vault -Arguments @('verify','--vault',$vault,'--passphrase-stdin') -Passphrase $p1 -Confirmation $p1
    if ($verified.ExitCode -ne 0) { throw (Safe-ProcessError $verified 'Verification failed; vault retained for investigation and is not trusted.') }
    $status.Text='STEP 3/3 - Performing a real temporary restore test...'; $form.Refresh()
    $testDestination=Join-Path $env:TEMP ('OwnerVaultRestoreTest-'+[Guid]::NewGuid().ToString('N'))
    $restored=Invoke-Vault -Arguments @('extract','--vault',$vault,'--destination',$testDestination,'--passphrase-stdin') -Passphrase $p1 -Confirmation $p1
    if ($restored.ExitCode -ne 0) { throw (Safe-ProcessError $restored 'Test restore failed; destination and vault retained for investigation.') }
    # Do not auto-delete a path merely because a name was generated here.
    # A successful test restore is plaintext and requires a safe cleanup design.
    throw 'Restore test retained for review; automatic plaintext cleanup is not approved.'
    $automation='disabled by owner'
    if ($autoCheck.Checked) {
      $status.Text='Installing owner-only weekly automatic snapshots...'; $form.Refresh()
      $state=Install-Automation $sourceFull $outputFull $p1
      $automation='enabled; encrypted settings at '+$state
    }
    $hash=(Get-FileHash -LiteralPath $vault -Algorithm SHA256).Hash.ToLowerInvariant()
    $pass1.Clear(); $pass2.Clear(); $p1=$null; $p2=$null
    $status.Text='VERIFIED READY - create, full verify, and real restore test all passed.'; $status.ForeColor=[Drawing.Color]::FromArgb(65,220,170)
    $script:completed=$true
    [Windows.Forms.MessageBox]::Show("VERIFIED READY V2`r`n`r`nEncrypted backup:`r`n$vault`r`n`r`nSHA-256: $hash`r`nAutomation: $automation`r`n`r`nOriginal files were NOT deleted. Keep the recovery passphrase offline.",'Owner Secure Vault V2','OK','Information')|Out-Null
  } catch {
    $pass1.Clear(); $pass2.Clear()
    $status.Text='STOPPED SAFELY - '+$_.Exception.Message; $status.ForeColor=[Drawing.Color]::Salmon
    [Windows.Forms.MessageBox]::Show($_.Exception.Message+"`r`n`r`nNo originals were deleted. No secret was uploaded or logged.",'Owner Secure Vault V2 - stopped safely','OK','Error')|Out-Null
  } finally { $run.Enabled=$true }
})

[void]$form.ShowDialog()
if (-not $script:completed) { exit 3 }
exit 0
