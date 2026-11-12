$ErrorActionPreference='Continue'
Disable-ScheduledTask -TaskName 'OwnerSecurityGuardianV1' -ErrorAction SilentlyContinue|Out-Null
Unregister-ScheduledTask -TaskName 'OwnerSecurityGuardianV1' -Confirm:$false -ErrorAction SilentlyContinue
$failed=@()
if($env:LOCALAPPDATA){foreach($root in (Get-ChildItem -LiteralPath $env:LOCALAPPDATA -Directory -Filter 'OwnerGuardianV1-*' -ErrorAction SilentlyContinue)){try{Remove-Item -LiteralPath $root.FullName -Recurse -Force -ErrorAction Stop}catch{$failed+=$root.FullName}}}
if($failed.Count){Write-Host 'Task removed, but Windows retained these local report folders:' -ForegroundColor Yellow;$failed|ForEach-Object{Write-Host (' - '+$_)}}else{Write-Host 'Owner Guardian task and local reports removed.' -ForegroundColor Green}
Write-Host 'Private cloud status reports, vaults, personal files, browser data, and Defender settings were not deleted.'
