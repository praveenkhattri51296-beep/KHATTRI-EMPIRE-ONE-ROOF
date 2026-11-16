# SAFETY HOLD: no installation, task change or filesystem operation is allowed
# until this source has been reviewed and tested on Windows. Older copies differ.
throw 'Owner Guardian installation source is on safety hold; no changes were made.'
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
$Host.UI.RawUI.WindowTitle='Owner Guardian V4 - Safe Automation Setup'
$task='OwnerSecurityGuardianV4'
$root=$null
function Stop-Safely([string]$Reason){
  # An existing task or similarly named directory may predate this invocation.
  # Preserve both; task state must be checked separately rather than guessed.
  $safe=($Reason -replace '[\r\n]+',' ');if($safe.Length -gt 400){$safe=$safe.Substring(0,400)}
  $report=@('Owner Guardian V4 stopped.',('Reason: '+$safe),'Administrator mode requested: NO','Automatic cleanup attempted: NO','Scheduled task state: NOT VERIFIED','Secrets or tokens in this report: NO') -join [Environment]::NewLine
  try{$path=Join-Path ([Environment]::GetFolderPath('Desktop')) 'Owner-Guardian-V4-SAFE-ERROR.txt';[IO.File]::WriteAllText($path,$report,[Text.UTF8Encoding]::new($false));Start-Process notepad.exe $path}catch{}
  [Windows.Forms.MessageBox]::Show($report,'Owner Guardian V4 - stopped safely','OK','Error')|Out-Null;exit 1
}
function Invoke-Guardian([string]$Script,[string]$State,[string]$Cloud){
  foreach($value in @($Script,$State,$Cloud)){if($value -and $value.Contains('"')){throw 'Unsafe quote in Guardian path.'}}
  $arguments=@('-NoProfile','-ExecutionPolicy','Bypass','-File',$Script,'-Mode','run','-StatePath',$State)
  if($Cloud){$arguments+=@('-CloudStatusPath',$Cloud)}
  $quoted=($arguments|ForEach-Object{'"'+$_+'"'}) -join ' '
  $start=New-Object Diagnostics.ProcessStartInfo;$start.FileName=(Get-Command powershell.exe -ErrorAction Stop).Source;$start.Arguments=$quoted;$start.UseShellExecute=$false;$start.CreateNoWindow=$true;$start.RedirectStandardOutput=$true;$start.RedirectStandardError=$true
  $process=New-Object Diagnostics.Process;$process.StartInfo=$start;if(-not $process.Start()){throw 'Windows refused to start Owner Guardian.'}
  $outTask=$process.StandardOutput.ReadToEndAsync();$errTask=$process.StandardError.ReadToEndAsync();$process.WaitForExit()
  return [PSCustomObject]@{ExitCode=$process.ExitCode;StdOut=$outTask.Result;StdErr=$errTask.Result}
}
trap{Stop-Safely ('Unexpected setup failure: '+$_.Exception.Message)}
Write-Host 'Installing conservative owner security automation...' -ForegroundColor Cyan
$identity=[Security.Principal.WindowsIdentity]::GetCurrent();$grant='*'+$identity.User.Value+':(OI)(CI)F'
$id=(Get-Date).ToUniversalTime().ToString('yyyyMMddHHmmss')+'-'+[Guid]::NewGuid().ToString('N').Substring(0,8)
$candidate=Join-Path $env:LOCALAPPDATA ('OwnerGuardianV4-'+$id)
New-Item -ItemType Directory -Path $candidate -ErrorAction Stop|Out-Null
$script:root=$candidate;$app=Join-Path $root 'app';New-Item -ItemType Directory -Path $app -ErrorAction Stop|Out-Null
$guardian=Join-Path $app 'guardian.ps1';Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'guardian.ps1') -Destination $guardian -ErrorAction Stop
$inventory=Join-Path $app 'storage-inventory.ps1';Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'storage-inventory.ps1') -Destination $inventory -ErrorAction Stop
$plan=Join-Path $app 'storage-plan.ps1';Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'storage-plan.ps1') -Destination $plan -ErrorAction Stop
$guardianHash=(Get-FileHash -LiteralPath $guardian -Algorithm SHA256).Hash.ToLowerInvariant();[IO.File]::WriteAllText((Join-Path $root 'guardian.sha256'),$guardianHash,[Text.UTF8Encoding]::new($false))
$inventoryHash=(Get-FileHash -LiteralPath $inventory -Algorithm SHA256).Hash.ToLowerInvariant();[IO.File]::WriteAllText((Join-Path $root 'storage-inventory.sha256'),$inventoryHash,[Text.UTF8Encoding]::new($false))
$planHash=(Get-FileHash -LiteralPath $plan -Algorithm SHA256).Hash.ToLowerInvariant();[IO.File]::WriteAllText((Join-Path $root 'storage-plan.sha256'),$planHash,[Text.UTF8Encoding]::new($false))
& icacls.exe $root '/inheritance:r' '/grant:r' $grant '/T' '/C' '/Q'|Out-Null;if($LASTEXITCODE -ne 0){Stop-Safely 'Owner SID-only ACL setup failed.'}
$probe=Join-Path $root '.write-test'
$probeHandle=[IO.File]::Open($probe,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
try{$probeBytes=[Text.Encoding]::UTF8.GetBytes('guardian');$probeHandle.Write($probeBytes,0,$probeBytes.Length)}finally{$probeHandle.Dispose()}
# Retain the probe; automatic deletion is disabled.
# No drive is assumed to be a cloud mount. Cloud status publishing stays off;
# any future destination requires separate review and explicit configuration.
$cloud=''
$result=Invoke-Guardian $guardian $root $cloud
if($result.StdOut){Write-Host $result.StdOut.Trim()}
if($result.ExitCode -ne 0){Stop-Safely 'Initial Guardian health cycle failed; no scheduled task was enabled.'}
try{
  $principal=New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Limited
  $arguments='-NoProfile -ExecutionPolicy Bypass -File "{0}" -Mode run -StatePath "{1}"' -f $guardian,$root;if($cloud){$arguments+=' -CloudStatusPath "'+$cloud+'"'}
  $action=New-ScheduledTaskAction -Execute (Get-Command powershell.exe).Source -Argument $arguments -WorkingDirectory $app
  $login=New-ScheduledTaskTrigger -AtLogOn -User $identity.Name
  $periodic=New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(5)) -RepetitionInterval (New-TimeSpan -Hours 6) -RepetitionDuration (New-TimeSpan -Days 3650)
  $settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 45) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
  if(Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue){throw 'An existing Guardian task was retained; setup will not replace it.'}
  Register-ScheduledTask -TaskName $task -Action $action -Trigger @($login,$periodic) -Principal $principal -Settings $settings -Description 'Owner Guardian V4: security status; automatic cleanup disabled' -ErrorAction Stop|Out-Null
  # Prior tasks and folders are never retired or removed automatically.
}catch{Stop-Safely ('Guardian scheduling failed: '+$_.Exception.Message)}
Write-Host 'OWNER GUARDIAN READY V4' -ForegroundColor Green
[Windows.Forms.MessageBox]::Show("OWNER GUARDIAN READY V4`r`n`r`nRuns at logon and every 6 hours as the current user.`r`nAutomatic cleanup is disabled; history and staging are retained.`r`nDefender maintenance is requested only through Windows built-in commands.`r`nExisting installations are not changed by this source.",'Owner Guardian V4','OK','Information')|Out-Null
