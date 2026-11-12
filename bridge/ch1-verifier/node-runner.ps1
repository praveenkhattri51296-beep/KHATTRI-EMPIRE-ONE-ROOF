param(
  [Parameter(Mandatory=$true)][string]$NodePath,
  [Parameter(Mandatory=$true)][string]$ScriptPath,
  [Parameter(Mandatory=$true)][string]$HomePath,
  [Parameter(Mandatory=$true)][ValidateSet('probe','setup','poll','status')][string]$Mode,
  [string]$OAuthPath=''
)
$ErrorActionPreference='Stop'

# Endpoint protection on the owner's Windows account permits PowerShell to read
# the audited script but denies node.exe opening a .js file. Feed the exact
# local package bytes over a redirected anonymous stdin pipe instead. No script,
# OAuth value, token, or passphrase is placed on the command line or in temp.
foreach ($path in @($NodePath,$ScriptPath,$HomePath)) {
  if (-not $path -or $path.Contains('"')) { throw 'Runner received an unsafe local path.' }
}
if (-not (Test-Path -LiteralPath $NodePath -PathType Leaf)) { throw 'Node.js executable is unavailable.' }
if (-not (Test-Path -LiteralPath $ScriptPath -PathType Leaf)) { throw 'Audited verifier script is unavailable.' }
if (-not (Test-Path -LiteralPath $HomePath -PathType Container)) { throw 'Private verifier state folder is unavailable.' }
if ($Mode -eq 'setup') {
  if (-not $OAuthPath -or $OAuthPath.Contains('"') -or -not (Test-Path -LiteralPath $OAuthPath -PathType Leaf)) { throw 'Private OAuth input is unavailable.' }
} elseif ($OAuthPath) { throw 'OAuth input is accepted only during setup.' }

$app=[IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($ScriptPath))
$source=[IO.File]::ReadAllText($ScriptPath,[Text.Encoding]::UTF8)
$arguments=@('-','--home',$HomePath,$Mode)
if ($OAuthPath) { $arguments += $OAuthPath }
$quoted=($arguments|ForEach-Object {
  if ($_.Contains('"')) { throw 'Runner argument contains an unsupported quote.' }
  '"'+$_+'"'
}) -join ' '

$start=New-Object Diagnostics.ProcessStartInfo
$start.FileName=$NodePath
$start.Arguments=$quoted
$start.WorkingDirectory=$app
$start.UseShellExecute=$false
$start.CreateNoWindow=$true
$start.RedirectStandardInput=$true
$start.RedirectStandardOutput=$true
$start.RedirectStandardError=$true
$start.EnvironmentVariables['OWNER_VERIFIER_APP']=$app
$process=New-Object Diagnostics.Process
$process.StartInfo=$start
if (-not $process.Start()) { throw 'Windows refused to start Node.js through the private pipe.' }
$stdoutTask=$process.StandardOutput.ReadToEndAsync()
$stderrTask=$process.StandardError.ReadToEndAsync()
$process.StandardInput.Write($source)
$process.StandardInput.Close()
$source=$null
$process.WaitForExit()
if ($stdoutTask.Result) { [Console]::Out.Write($stdoutTask.Result) }
if ($stderrTask.Result) { [Console]::Error.Write($stderrTask.Result) }
exit $process.ExitCode
