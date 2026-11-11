$ErrorActionPreference='Stop'
$task='UnfortunatelyHumanReadOnlyVerifier'
Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
$verifierRoot=Join-Path $env:LOCALAPPDATA 'UnfortunatelyHumanVerifier'
if (Test-Path -LiteralPath $verifierRoot) { Remove-Item -LiteralPath $verifierRoot -Recurse -Force }
Write-Host 'Verifier removed. Local encrypted OAuth grants and configuration were deleted.'
Write-Host 'For full revocation, also remove its access at https://myaccount.google.com/permissions'
