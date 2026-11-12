# V9 is a PowerShell-only, read-only verifier. Node.js is not used or required.
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
$Host.UI.RawUI.WindowTitle='Unfortunately Human - PowerShell-Only Read-Only Setup V9'
Write-Host '============================================================' -ForegroundColor Cyan
Write-Host ' Unfortunately Human V9 started successfully' -ForegroundColor Cyan
Write-Host ' PowerShell-only verification - Node.js is not used' -ForegroundColor Green
Write-Host ' Read-only YouTube scope - no YouTube writes' -ForegroundColor Green
Write-Host '============================================================' -ForegroundColor Cyan

$task='UnfortunatelyHumanReadOnlyVerifierV9'
$priorTasks=@('UnfortunatelyHumanReadOnlyVerifierV8','UnfortunatelyHumanReadOnlyVerifierV7','UnfortunatelyHumanReadOnlyVerifierV6','UnfortunatelyHumanReadOnlyVerifierV5','UnfortunatelyHumanReadOnlyVerifier')
$verifierRoot=$null
$oauthStarted=$false

function Stop-Safely([string]$Reason) {
  Disable-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue|Out-Null
  Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
  $cleanup='not needed'
  if ($script:verifierRoot -and (Test-Path -LiteralPath $script:verifierRoot)) {
    try { Remove-Item -LiteralPath $script:verifierRoot -Recurse -Force -ErrorAction Stop;$cleanup='completed' }
    catch { $cleanup='held by Windows; no task was enabled' }
  }
  $safeReason=($Reason -replace '[\r\n]+',' ').Trim()
  if (-not $safeReason) {$safeReason='Unknown local setup failure.'}
  if ($safeReason.Length -gt 500) {$safeReason=$safeReason.Substring(0,500)}
  $report=@(
    'Unfortunately Human V9 verifier stopped safely.'
    ('Time: '+(Get-Date).ToUniversalTime().ToString('o'))
    ('Reason: '+$safeReason)
    ('Failed-attempt cleanup: '+$cleanup)
    'Runtime: Windows PowerShell only; Node.js used: NO'
    'YouTube writes attempted: NO'
    'Scheduled task enabled: NO'
    'OAuth tokens included in this report: NO'
  ) -join [Environment]::NewLine
  try {
    $reportPath=Join-Path ([Environment]::GetFolderPath('Desktop')) 'UnfortunatelyHumanVerifier-V9-SAFE-ERROR.txt'
    [IO.File]::WriteAllText($reportPath,$report,[Text.UTF8Encoding]::new($false))
    Start-Process -FilePath 'notepad.exe' -ArgumentList @($reportPath)
  } catch {}
  [System.Windows.Forms.MessageBox]::Show($report,'Unfortunately Human V9 - stopped safely','OK','Error')|Out-Null
  Write-Host $report -ForegroundColor Red
  exit 1
}
function Invoke-PowerShellCapture([string]$Script,[string[]]$Arguments) {
  foreach($value in @($Script)+$Arguments){if($value.Contains('"')){throw 'Unsafe quote in local verifier path.'}}
  $all=@('-NoProfile','-ExecutionPolicy','Bypass','-File',$Script)+$Arguments
  $quoted=($all|ForEach-Object{'"'+$_+'"'}) -join ' '
  $start=New-Object Diagnostics.ProcessStartInfo
  $start.FileName=(Get-Command powershell.exe -ErrorAction Stop).Source
  $start.Arguments=$quoted;$start.UseShellExecute=$false;$start.CreateNoWindow=$true
  $start.RedirectStandardOutput=$true;$start.RedirectStandardError=$true
  $process=New-Object Diagnostics.Process;$process.StartInfo=$start
  if(-not $process.Start()){throw 'Windows refused to start the PowerShell verifier.'}
  $stdoutTask=$process.StandardOutput.ReadToEndAsync();$stderrTask=$process.StandardError.ReadToEndAsync()
  $process.WaitForExit()
  return [PSCustomObject]@{ExitCode=$process.ExitCode;StdOut=$stdoutTask.Result;StdErr=$stderrTask.Result}
}
function Get-SafeFailure([string]$Text,[string]$Fallback) {
  $line=($Text -split '[\r\n]+'|Where-Object{$_ -like 'ERROR:*'}|Select-Object -Last 1)
  if($line){return ($line -replace '[\r\n]+',' ')}
  if($Text -match '(?i)unauthorizedaccess|access.+denied|cannot be loaded'){return 'Windows blocked the copied PowerShell verifier before OAuth.'}
  return $Fallback
}
function Test-DesktopOAuthJson([string]$Path) {
  try {$doc=Get-Content -LiteralPath $Path -Raw -Encoding UTF8|ConvertFrom-Json -ErrorAction Stop;return [bool]$doc.installed.client_id}
  catch{return $false}
}
trap {Stop-Safely ('Unexpected V9 setup failure: '+$_.Exception.Message)}

$attempt=(Get-Date).ToUniversalTime().ToString('yyyyMMddHHmmss')+'-'+[Guid]::NewGuid().ToString('N').Substring(0,8)
$identity=[Security.Principal.WindowsIdentity]::GetCurrent();$identityName=$identity.Name
$grant='*'+$identity.User.Value+':(OI)(CI)F'
$errors=@()
Write-Host 'Checking owner-only PowerShell and Windows credential protection...' -ForegroundColor Cyan
foreach($parent in (@($env:LOCALAPPDATA,$env:USERPROFILE)|Where-Object{$_}|Select-Object -Unique)) {
  $candidate=Join-Path $parent ('UnfortunatelyHumanVerifierV9-'+$attempt)
  try {
    New-Item -ItemType Directory -Path $candidate -ErrorAction Stop|Out-Null
    $app=Join-Path $candidate 'app';New-Item -ItemType Directory -Path $app -ErrorAction Stop|Out-Null
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'verifier.ps1') -Destination (Join-Path $app 'verifier.ps1') -ErrorAction Stop
    & icacls.exe $candidate '/inheritance:r' '/grant:r' $grant '/T' '/C' '/Q'|Out-Null
    if($LASTEXITCODE -ne 0){throw 'Owner SID-only ACL setup failed.'}
    $probe=Join-Path $candidate '.acl-write-test';[IO.File]::WriteAllText($probe,'v9',[Text.UTF8Encoding]::new($false));Remove-Item -LiteralPath $probe -Force
    $candidateVerifier=Join-Path $app 'verifier.ps1'
    $result=Invoke-PowerShellCapture $candidateVerifier @('-Mode','probe','-StatePath',$candidate)
    if($result.ExitCode -ne 0){throw (Get-SafeFailure ($result.StdOut+$result.StdErr) 'PowerShell/DPAPI preflight failed before OAuth.')}
    $script:verifierRoot=$candidate;$script:verifierPath=$candidateVerifier;$script:appPath=$app
    break
  } catch {
    $errors+=Get-SafeFailure $_.Exception.Message 'Windows blocked this owner-only verifier location.'
    try{Remove-Item -LiteralPath $candidate -Recurse -Force -ErrorAction SilentlyContinue}catch{}
  }
}
if(-not $verifierRoot -or -not $verifierPath){Stop-Safely ('Windows denied the PowerShell-only preflight in all private locations before OAuth: '+(($errors|Select-Object -First 2)-join ' | '))}
Write-Host 'PowerShell-only DPAPI preflight passed.' -ForegroundColor Green

$roots=@((Join-Path $env:USERPROFILE 'Downloads'),[Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('MyDocuments'))|Select-Object -Unique
$candidates=@()
foreach($root in $roots){if(Test-Path -LiteralPath $root){foreach($file in (Get-ChildItem -LiteralPath $root -File -Filter 'client_secret*.json' -ErrorAction SilentlyContinue)){if(Test-DesktopOAuthJson $file.FullName){$candidates+=$file}}}}
$oauthPath=$null
if($candidates.Count -eq 1){$oauthPath=$candidates[0].FullName;Write-Host ('Desktop OAuth JSON found automatically: '+$candidates[0].Name) -ForegroundColor Green}
else {
  $dialog=New-Object Windows.Forms.OpenFileDialog;$dialog.Title='Select the Google Desktop OAuth client JSON';$dialog.Filter='Google Desktop OAuth JSON (client_secret*.json)|client_secret*.json|JSON files (*.json)|*.json';$dialog.InitialDirectory=Join-Path $env:USERPROFILE 'Downloads'
  if($dialog.ShowDialog() -ne [Windows.Forms.DialogResult]::OK){Stop-Safely 'No Desktop OAuth JSON was selected.'};$oauthPath=$dialog.FileName
}
if(-not (Test-DesktopOAuthJson $oauthPath)){Stop-Safely 'The selected JSON is not a valid Desktop OAuth client.'}
$privateOAuth=Join-Path $verifierRoot 'oauth-client-input.json'
try {[IO.File]::WriteAllText($privateOAuth,(Get-Content -LiteralPath $oauthPath -Raw -Encoding UTF8),[Text.UTF8Encoding]::new($false))}
catch{Stop-Safely 'Could not stage the OAuth client in the owner-only folder.'}

Write-Host ''
Write-Host 'Google will open two required owner approvals: private Drive status, then READ-ONLY YouTube.'
Write-Host 'Choose @unfortunatelyhuman_. Any other channel is refused.'
$oauthStarted=$true
$setup=Invoke-PowerShellCapture $verifierPath @('-Mode','setup','-StatePath',$verifierRoot,'-OAuthPath',$privateOAuth)
Remove-Item -LiteralPath $privateOAuth -Force -ErrorAction SilentlyContinue
if($setup.StdOut){Write-Host $setup.StdOut.Trim()}
if($setup.ExitCode -ne 0){Stop-Safely (Get-SafeFailure ($setup.StdOut+$setup.StdErr) 'PowerShell-only verifier setup failed safely; no task was activated.')}

try {
  $principal=New-ScheduledTaskPrincipal -UserId $identityName -LogonType Interactive -RunLevel Limited
  $arguments='-NoProfile -ExecutionPolicy Bypass -File "{0}" -Mode poll -StatePath "{1}"' -f $verifierPath,$verifierRoot
  $action=New-ScheduledTaskAction -Execute (Get-Command powershell.exe).Source -Argument $arguments -WorkingDirectory $appPath
  $login=New-ScheduledTaskTrigger -AtLogOn -User $identityName
  $periodic=New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(2)) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
  $settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 3) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
  Register-ScheduledTask -TaskName $task -Action $action -Trigger @($login,$periodic) -Principal $principal -Settings $settings -Description 'V9 PowerShell-only read-only exact-channel verifier for @unfortunatelyhuman_' -Force|Out-Null
  $poll=Invoke-PowerShellCapture $verifierPath @('-Mode','poll','-StatePath',$verifierRoot)
  if($poll.StdOut){Write-Host $poll.StdOut.Trim()}
  if($poll.ExitCode -ne 0){Disable-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue|Out-Null;Stop-Safely (Get-SafeFailure ($poll.StdOut+$poll.StdErr) 'First read-only poll failed; V9 task was disabled.')}
  foreach($old in $priorTasks){Disable-ScheduledTask -TaskName $old -ErrorAction SilentlyContinue|Out-Null;Unregister-ScheduledTask -TaskName $old -Confirm:$false -ErrorAction SilentlyContinue}
} catch {Disable-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue|Out-Null;Stop-Safely ('V9 scheduled verifier failed and was disabled: '+$_.Exception.Message)}

Write-Host 'SAFE READY V9: exact channel verified read-only.' -ForegroundColor Green
[Windows.Forms.MessageBox]::Show("SAFE READY V9`r`n`r`nExact @unfortunatelyhuman_ identity verified read-only.`r`nNode.js used: NO`r`nYouTube writes possible: NO`r`n`r`nReturn to Arena chat and type: OAuth done",'Unfortunately Human V9 - READY','OK','Information')|Out-Null
