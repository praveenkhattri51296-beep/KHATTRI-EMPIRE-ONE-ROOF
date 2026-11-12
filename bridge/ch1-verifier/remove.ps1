$ErrorActionPreference='Continue'
$tasks=@('UnfortunatelyHumanReadOnlyVerifierV9','UnfortunatelyHumanReadOnlyVerifierV8','UnfortunatelyHumanReadOnlyVerifierV7','UnfortunatelyHumanReadOnlyVerifierV6','UnfortunatelyHumanReadOnlyVerifierV5','UnfortunatelyHumanReadOnlyVerifier')
foreach ($task in $tasks) {
  Disable-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue | Out-Null
  Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
}
$roots=@()
if ($env:LOCALAPPDATA) {
  foreach ($filter in @('UnfortunatelyHumanVerifierV9-*','UnfortunatelyHumanVerifierV8-*','UnfortunatelyHumanVerifierV7-*','UnfortunatelyHumanVerifierV6-*','UnfortunatelyHumanVerifierV5-*')) {
    $roots += Get-ChildItem -LiteralPath $env:LOCALAPPDATA -Directory -Filter $filter -ErrorAction SilentlyContinue
  }
  $legacy=Join-Path $env:LOCALAPPDATA 'UnfortunatelyHumanVerifier'
  if (Test-Path -LiteralPath $legacy) { $roots += Get-Item -LiteralPath $legacy -ErrorAction SilentlyContinue }
}
if ($env:USERPROFILE) {
  foreach ($filter in @('UnfortunatelyHumanVerifierV9-*','UnfortunatelyHumanVerifierV8-*','UnfortunatelyHumanVerifierV7-*','UnfortunatelyHumanVerifierV6-*','UnfortunatelyHumanVerifierV5-*')) {
    $roots += Get-ChildItem -LiteralPath $env:USERPROFILE -Directory -Filter $filter -ErrorAction SilentlyContinue
  }
}
$failed=@()
foreach ($root in ($roots | Sort-Object FullName -Unique)) {
  try { Remove-Item -LiteralPath $root.FullName -Recurse -Force -ErrorAction Stop }
  catch { $failed += $root.FullName }
}
if ($failed.Count) {
  Write-Host 'Some old Windows-locked folders could not be removed. V9 can still install into a fresh folder:' -ForegroundColor Yellow
  $failed | ForEach-Object { Write-Host (' - '+$_) }
} else {
  Write-Host 'Verifier tasks and local verifier folders removed.' -ForegroundColor Green
}
Write-Host 'For full server-side revocation, also remove its access at https://myaccount.google.com/permissions'
