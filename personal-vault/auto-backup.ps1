# SAFETY HOLD: legacy automation may delete a path after verification failure.
# This source-only guard does not affect historical ZIPs or installed copies.
Write-Host 'Personal Vault V2 automation is on safety hold. No files were changed.'
exit 2

$ErrorActionPreference='Stop'
$stateRoot=$PSScriptRoot
$statusPath=Join-Path $stateRoot 'last-status.json'

function Write-Status([bool]$Ok,[string]$Message,[string]$VaultName='') {
  $safe=($Message -replace '[\r\n]+',' ').Trim()
  if ($safe.Length -gt 240) { $safe=$safe.Substring(0,240) }
  $value=[ordered]@{version=2;at=(Get-Date).ToUniversalTime().ToString('o');ok=$Ok;message=$safe;vault_name=$VaultName;secret_values_exposed=$false}
  [IO.File]::WriteAllText($statusPath,($value|ConvertTo-Json -Compress),[Text.UTF8Encoding]::new($false))
}

function Quote-Arg([string]$Value) {
  if ($Value.Contains('"')) { throw 'Unsafe quote in local process argument.' }
  return '"'+$Value+'"'
}

function Invoke-Vault([string]$Node,[string]$Script,[string[]]$Arguments,[string]$Passphrase) {
  $start=New-Object Diagnostics.ProcessStartInfo
  $start.FileName=$Node
  $allArguments=@($Script)+@($Arguments)
  $start.Arguments=(($allArguments | ForEach-Object { Quote-Arg $_ }) -join ' ')
  $start.UseShellExecute=$false
  $start.CreateNoWindow=$true
  $start.RedirectStandardInput=$true
  $start.RedirectStandardOutput=$true
  $start.RedirectStandardError=$true
  $process=New-Object Diagnostics.Process
  $process.StartInfo=$start
  if (-not $process.Start()) { throw 'Windows refused to start the local vault engine.' }
  $payload=@{passphrase=$Passphrase;confirmation=$Passphrase}|ConvertTo-Json -Compress
  $process.StandardInput.Write($payload)
  $process.StandardInput.Close()
  $stdoutTask=$process.StandardOutput.ReadToEndAsync()
  $stderrTask=$process.StandardError.ReadToEndAsync()
  $process.WaitForExit()
  return [PSCustomObject]@{ExitCode=$process.ExitCode;StdOut=$stdoutTask.Result;StdErr=$stderrTask.Result}
}

try {
  Add-Type -AssemblyName System.Security
  $settingsPath=Join-Path $stateRoot 'settings.dpapi'
  if (-not (Test-Path -LiteralPath $settingsPath)) { throw 'Encrypted automatic-backup settings are missing.' }
  $protected=[Convert]::FromBase64String(([IO.File]::ReadAllText($settingsPath)).Trim())
  $plain=[Security.Cryptography.ProtectedData]::Unprotect($protected,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
  $settingsText=[Text.Encoding]::UTF8.GetString($plain)
  [Array]::Clear($plain,0,$plain.Length)
  $settings=$settingsText|ConvertFrom-Json
  $settingsText=$null
  if (-not $settings.source -or -not $settings.output -or -not $settings.passphrase) { throw 'Encrypted automatic-backup settings are invalid.' }
  if (-not (Test-Path -LiteralPath $settings.source -PathType Container)) { throw 'Selected source folder is unavailable.' }
  if (-not (Test-Path -LiteralPath $settings.output -PathType Container)) { throw 'Selected encrypted-backup destination is unavailable.' }
  $node=(Get-Command node.exe -ErrorAction Stop).Source
  $script=Join-Path $stateRoot 'vault.js'
  $stamp=(Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss')
  $name='Personal-Auto-'+$stamp+'-'+[Guid]::NewGuid().ToString('N').Substring(0,6)+'.pvault'
  $vault=Join-Path $settings.output $name
  $created=Invoke-Vault $node $script @('create','--source',[string]$settings.source,'--output',$vault,'--passphrase-stdin') ([string]$settings.passphrase)
  if ($created.ExitCode -ne 0) { throw 'Encrypted snapshot creation failed safely.' }
  $verified=Invoke-Vault $node $script @('verify','--vault',$vault,'--passphrase-stdin') ([string]$settings.passphrase)
  if ($verified.ExitCode -ne 0) {
    # Preserve the path for review; its identity may have changed since creation.
    throw 'New snapshot failed authentication verification; it was retained for review.'
  }
  $hash=(Get-FileHash -LiteralPath $vault -Algorithm SHA256).Hash.ToLowerInvariant()
  Write-Status $true ('Verified encrypted snapshot created; SHA-256 '+$hash) $name
  $settings.passphrase=$null
  exit 0
} catch {
  Write-Status $false $_.Exception.Message
  exit 1
}
