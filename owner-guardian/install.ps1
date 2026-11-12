$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
$Host.UI.RawUI.WindowTitle='Owner Guardian V4 - Safe Automation Setup'
$task='OwnerSecurityGuardianV4'
$root=$null
function Stop-Safely([string]$Reason){
  Disable-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue|Out-Null
  Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
  if($script:root){try{Remove-Item -LiteralPath $script:root -Recurse -Force -ErrorAction SilentlyContinue}catch{}}
  $safe=($Reason -replace '[\r\n]+',' ');if($safe.Length -gt 400){$safe=$safe.Substring(0,400)}
  $report=@('Owner Guardian V4 stopped safely.',('Reason: '+$safe),'Administrator mode requested: NO','Personal files deleted: NO','Browser data or Downloads touched: NO','Secrets or tokens in this report: NO','Scheduled task enabled: NO') -join [Environment]::NewLine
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
$script:root=Join-Path $env:LOCALAPPDATA ('OwnerGuardianV4-'+$id);$app=Join-Path $root 'app';New-Item -ItemType Directory -Path $app -Force|Out-Null
$guardian=Join-Path $app 'guardian.ps1';Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'guardian.ps1') -Destination $guardian -Force
$inventory=Join-Path $app 'storage-inventory.ps1';Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'storage-inventory.ps1') -Destination $inventory -Force
$plan=Join-Path $app 'storage-plan.ps1';Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'storage-plan.ps1') -Destination $plan -Force
$guardianHash=(Get-FileHash -LiteralPath $guardian -Algorithm SHA256).Hash.ToLowerInvariant();[IO.File]::WriteAllText((Join-Path $root 'guardian.sha256'),$guardianHash,[Text.UTF8Encoding]::new($false))
$inventoryHash=(Get-FileHash -LiteralPath $inventory -Algorithm SHA256).Hash.ToLowerInvariant();[IO.File]::WriteAllText((Join-Path $root 'storage-inventory.sha256'),$inventoryHash,[Text.UTF8Encoding]::new($false))
$planHash=(Get-FileHash -LiteralPath $plan -Algorithm SHA256).Hash.ToLowerInvariant();[IO.File]::WriteAllText((Join-Path $root 'storage-plan.sha256'),$planHash,[Text.UTF8Encoding]::new($false))
& icacls.exe $root '/inheritance:r' '/grant:r' $grant '/T' '/C' '/Q'|Out-Null;if($LASTEXITCODE -ne 0){Stop-Safely 'Owner SID-only ACL setup failed.'}
$probe=Join-Path $root '.write-test';[IO.File]::WriteAllText($probe,'guardian',[Text.UTF8Encoding]::new($false));Remove-Item -LiteralPath $probe -Force
$cloud='';if(Test-Path -LiteralPath 'D:\My Drive' -PathType Container){$cloud='D:\My Drive\OWNER_SECURITY_STATUS'}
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
  Register-ScheduledTask -TaskName $task -Action $action -Trigger @($login,$periodic) -Principal $principal -Settings $settings -Description 'Owner Guardian V4: conservative security health, Defender maintenance, vault freshness, and guardian-owned cleanup' -Force|Out-Null
  # Retire exact superseded tasks only after V4 is healthy and registered.
  foreach($oldTask in @('OwnerSecurityGuardianV1','OwnerSecurityGuardianV2','OwnerSecurityGuardianV3')){
    Disable-ScheduledTask -TaskName $oldTask -ErrorAction SilentlyContinue|Out-Null
    Unregister-ScheduledTask -TaskName $oldTask -Confirm:$false -ErrorAction SilentlyContinue
  }
  foreach($pattern in @('OwnerGuardianV4-*','OwnerGuardianV3-*','OwnerGuardianV2-*','OwnerGuardianV1-*')){
    foreach($old in (Get-ChildItem -LiteralPath $env:LOCALAPPDATA -Directory -Filter $pattern -ErrorAction SilentlyContinue|Where-Object{$_.FullName -ne $root -and $_.LastWriteTimeUtc -lt (Get-Date).ToUniversalTime().AddDays(-1)})){try{Remove-Item -LiteralPath $old.FullName -Recurse -Force -ErrorAction SilentlyContinue}catch{}}
  }
}catch{Stop-Safely ('Guardian scheduling failed: '+$_.Exception.Message)}
Write-Host 'OWNER GUARDIAN READY V4' -ForegroundColor Green
[Windows.Forms.MessageBox]::Show("OWNER GUARDIAN READY V4`r`n`r`nRuns at logon and every 6 hours as the current user.`r`nOnly Guardian-owned logs and stale Control Center staging are auto-cleaned.`r`nDefender maintenance is requested only through Windows built-in commands.`r`nNo personal files, Downloads, browser data, vaults, or Recycle Bin are deleted.",'Owner Guardian V4','OK','Information')|Out-Null
